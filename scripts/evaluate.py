"""Offline evaluation of the feed strategies: a time-split replay of the database (Week 7).

    python scripts/evaluate.py [--db instakill.db] [--cutoff 2016-02-04T21:34:50] [--seed 42] [--out reports/]

Protocol (details in docs/evaluation-protocol.md):
1. cut-off T: by default the moment by which 80 % of the likes had happened;
2. snapshot: a copy of the database without any like, post, follow or user created at or after T;
3. users: at least 3 likes before T and at least 1 like after T on a post of the snapshot;
4. each strategy answers through app.services.get_feed (the function GET /feed calls) with now = T and limit 10;
   `popularity` is not an API strategy: it is scored here only, over the same candidates the service uses;
5. relevance: the snapshot posts the user liked at or after T; metric: NDCG@10;
6. 95 % paired bootstrap intervals over users (fixed seed); slices by user activity and two more.

Writes reports/eval_results.csv, reports/baseline_table.md (both byte-identical for the same database and
arguments) and reports/dashboard.html (static, self-contained). Needs `pip install -e ".[eval]"` for the charts.
"""
import argparse
import base64
import contextlib
import csv
import hashlib
import heapq
import io
import math
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import repositories as repo  # noqa: E402
from app import services  # noqa: E402
from app.db.database import DEFAULT_DB_PATH  # noqa: E402

K = 10
STRATEGIES = ["chronological", "popularity", "for_you", "learned"]
API_STRATEGIES = ("chronological", "for_you", "learned")
BASELINES = ["chronological", "popularity", "for_you"]
POPULARITY_WINDOW_DAYS = 365          # popularity scorer: likes of the last year before T (as in Labs 04-07)
MIN_LIKES_BEFORE, MIN_RELEVANT = 3, 1
N_BOOT = 2000
USER_GROUPS = ["new (<10 likes)", "casual (10-49)", "regular (50-199)", "power (200+)"]
COLORS = {"chronological": "#9AA6BD", "popularity": "#F7A30F", "for_you": "#10ADB6", "learned": "#0B2F63"}

# Lab 05 trained the model on MovieLens likes before LAB_TRAIN_END and chose its hyper-parameters on
# [LAB_TRAIN_END, LAB_TEST_START) (the 70 % and 85 % quantiles of the like timestamps in the lab).
LAB_TRAIN_END = datetime(2013, 3, 19, 9, 55, 48)
LAB_TEST_START = datetime(2016, 7, 10, 2, 36, 29)

FMT = "%Y-%m-%d %H:%M:%S"


# ----------------------------------------------------------------------------- metric and statistics (pure)
def ndcg_at_k(ranked: list[int], relevant: set[int], k: int = K) -> float:
    """DCG = sum rel_i / log2(i + 2) over the first k positions, divided by the DCG of a perfect top k."""
    dcg = sum(1.0 / math.log2(i + 2) for i, post_id in enumerate(ranked[:k]) if post_id in relevant)
    ideal = sum(1.0 / math.log2(i + 2) for i in range(min(k, len(relevant))))
    return dcg / ideal if ideal > 0 else 0.0


def bootstrap(values: np.ndarray, seed: int, n_boot: int = N_BOOT) -> dict:
    """95 % bootstrap interval of the mean, resampling users. Pass a - b for a paired difference."""
    values = np.asarray(values, dtype=float)
    rng = np.random.default_rng(seed)
    means = values[rng.integers(0, len(values), size=(n_boot, len(values)))].mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return {"mean": float(values.mean()), "low": float(low), "high": float(high)}


def verdict(r: dict) -> str:
    return "wins" if r["low"] > 0 else "loses" if r["high"] < 0 else "unclear"


def user_group(likes_before: int) -> str:
    return USER_GROUPS[0] if likes_before < 10 else USER_GROUPS[1] if likes_before < 50 else \
        USER_GROUPS[2] if likes_before < 200 else USER_GROUPS[3]


# ----------------------------------------------------------------------------- database helpers
def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "")).replace(tzinfo=None)


def default_cutoff(conn: sqlite3.Connection) -> datetime:
    """The moment by which 80 % of the likes had happened: likes strictly before it are 80 % of all likes."""
    times = [r[0] for r in conn.execute('SELECT created_at FROM "like" ORDER BY created_at')]
    if not times:
        raise SystemExit("the database has no likes: seed it first")
    return datetime.strptime(times[int(0.8 * len(times))], FMT)


def db_fingerprint(path: Path) -> str:
    """sha256 of the four tables' rows in primary-key order: same content -> same fingerprint (not the file bytes)."""
    digest = hashlib.sha256()
    with contextlib.closing(sqlite3.connect(path)) as conn:
        # explicit columns (the Week 7 ones): a later column such as post.spam_status does not change the fingerprint
        for table, columns, order in (("user", "id, username, created_at", "id"),
                                      ("post", "id, user_id, content, created_at", "id"),
                                      ('"like"', "user_id, post_id, created_at", "user_id, post_id"),
                                      ("follow", "follower_id, followee_id, created_at", "follower_id, followee_id")):
            for row in conn.execute(f"SELECT {columns} FROM {table} ORDER BY {order}"):
                digest.update(("|".join(map(str, row)) + "\n").encode())
    return digest.hexdigest()


def code_commit() -> str:
    """The last commit that changed the evaluated code (not the reports), so a fresh clone reproduces the table."""
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%h", "--", "app", "scripts", "models", "pyproject.toml"],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        return out or "unknown"
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def make_snapshot(source: Path, target: Path, cutoff: datetime) -> None:
    """Copy the database and delete everything created at or after the cut-off."""
    shutil.copyfile(source, target)
    t = cutoff.strftime(FMT)
    with contextlib.closing(sqlite3.connect(target)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute('DELETE FROM "like" WHERE created_at >= ?', (t,))
        conn.execute("DELETE FROM follow WHERE created_at >= ?", (t,))
        conn.execute('DELETE FROM "like" WHERE post_id IN (SELECT id FROM post WHERE created_at >= ?)', (t,))
        conn.execute("DELETE FROM post WHERE created_at >= ?", (t,))
        conn.execute("DELETE FROM user WHERE created_at >= ? AND id NOT IN (SELECT user_id FROM post)", (t,))
        conn.commit()
        conn.execute("VACUUM")


@contextlib.contextmanager
def using_database(path: Path):
    """Point the app's repositories at `path` for the duration of the block."""
    previous = os.environ.get("INSTAKILL_DB")
    os.environ["INSTAKILL_DB"] = str(path)
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("INSTAKILL_DB", None)
        else:
            os.environ["INSTAKILL_DB"] = previous


# ----------------------------------------------------------------------------- the protocol
def evaluation_users(source: Path, snapshot: Path, cutoff: datetime) -> list[dict]:
    """Users with >= 3 likes before T and >= 1 later like on a snapshot post, with their relevant posts."""
    t = cutoff.strftime(FMT)
    with contextlib.closing(sqlite3.connect(snapshot)) as snap:
        snapshot_posts = {r[0] for r in snap.execute("SELECT id FROM post")}
        likes_before = dict(snap.execute('SELECT user_id, COUNT(*) FROM "like" GROUP BY user_id').fetchall())
        follows = dict(snap.execute("SELECT follower_id, COUNT(*) FROM follow GROUP BY follower_id").fetchall())
        post_time = {r[0]: datetime.strptime(r[1], FMT) for r in snap.execute("SELECT id, created_at FROM post")}
    later = defaultdict(set)
    lab_period = defaultdict(lambda: [0, 0, 0])                     # per user: relevant likes in train / tuning / unseen period
    with contextlib.closing(sqlite3.connect(source)) as src:
        for user_id, post_id, created_at in src.execute('SELECT user_id, post_id, created_at FROM "like" WHERE created_at >= ?', (t,)):
            if post_id in snapshot_posts:
                later[user_id].add(post_id)
                moment = datetime.strptime(created_at, FMT)
                lab_period[user_id][0 if moment < LAB_TRAIN_END else 1 if moment < LAB_TEST_START else 2] += 1
    users = []
    for user_id in sorted(later):
        n_before = likes_before.get(user_id, 0)
        if n_before < MIN_LIKES_BEFORE or len(later[user_id]) < MIN_RELEVANT:
            continue
        fresh = sum(1 for p in later[user_id] if cutoff - post_time[p] < timedelta(days=365))
        users.append({"user_id": user_id, "relevant": later[user_id], "likes_before": n_before,
                      "user_group": user_group(n_before),
                      "follows": "follows someone" if follows.get(user_id, 0) else "follows nobody",
                      "taste": "mostly fresh posts" if fresh * 2 > len(later[user_id]) else "mostly older posts",
                      "lab_period": tuple(lab_period[user_id])})
    return users


def popularity_top_k(user_id: int, cutoff: datetime, k: int = K) -> list[int]:
    """Evaluation-only scorer: likes of the last 365 days before T, over the same candidates the service uses."""
    with contextlib.closing(services.get_connection()) as conn:
        candidates = repo.feed_candidates(conn, user_id, cutoff)
        counts = repo.like_counts(conn, cutoff - timedelta(days=POPULARITY_WINDOW_DAYS), cutoff)
    return [p.id for p in heapq.nsmallest(k, candidates, key=lambda p: (-counts.get(p.id, 0), p.id))]


def top_k(strategy: str, user_id: int, cutoff: datetime) -> list[int]:
    if strategy == "popularity":
        return popularity_top_k(user_id, cutoff)
    return [post.id for post, _ in services.get_feed(user_id, K, strategy, now=cutoff)]   # the product, not a copy


def run(db: Path, cutoff: datetime | None, seed: int, out: Path, dashboard: bool = True, n_boot: int = N_BOOT) -> dict:
    db = Path(db)
    if not db.exists():
        raise SystemExit(f"{db} not found: seed it first (python -m scripts.seed_movielens --zip ...)")
    with contextlib.closing(sqlite3.connect(db)) as conn:
        cutoff = cutoff or default_cutoff(conn)
        total_likes = conn.execute('SELECT COUNT(*) FROM "like"').fetchone()[0]
        likes_before_t = conn.execute('SELECT COUNT(*) FROM "like" WHERE created_at < ?', (cutoff.strftime(FMT),)).fetchone()[0]
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "snapshot.db"
        make_snapshot(db, snapshot, cutoff)
        users = evaluation_users(db, snapshot, cutoff)
        if not users:
            raise SystemExit("no user has >= 3 likes before the cut-off and >= 1 after it")
        rows = []
        with using_database(snapshot):
            for u in users:
                for strategy in STRATEGIES:
                    ranked = top_k(strategy, u["user_id"], cutoff)
                    rows.append({"user_id": u["user_id"], "strategy": strategy,
                                 "ndcg_at_10": ndcg_at_k(ranked, u["relevant"]), "n_relevant": len(u["relevant"]),
                                 "user_group": u["user_group"], "follows": u["follows"], "taste": u["taste"]})
    meta = {"database": db.name, "database fingerprint (sha256 of the rows)": db_fingerprint(db),
            "code commit": code_commit(), "cut-off T": cutoff.strftime(FMT) + " UTC",
            "likes before T": f"{likes_before_t:,} of {total_likes:,} ({likes_before_t / total_likes:.1%})",
            "users evaluated": f"{len(users):,}", "relevant likes (after T)": f"{sum(len(u['relevant']) for u in users):,}",
            "seed": str(seed), "bootstrap resamples": f"{n_boot:,}", "k": str(K)}
    leakage = [sum(u["lab_period"][i] for u in users) for i in range(3)]
    summary = summarise(rows, users, seed, n_boot)
    out.mkdir(parents=True, exist_ok=True)
    write_results_csv(rows, out / "eval_results.csv")
    (out / "baseline_table.md").write_text(baseline_markdown(summary, meta, leakage), encoding="utf-8")
    if dashboard:
        (out / "dashboard.html").write_text(dashboard_html(summary, meta, leakage, seed, n_boot), encoding="utf-8")
    return {"summary": summary, "meta": meta, "rows": rows, "leakage": leakage}


# ----------------------------------------------------------------------------- summaries
def summarise(rows: list[dict], users: list[dict], seed: int, n_boot: int) -> dict:
    by_user = defaultdict(dict)
    for r in rows:
        by_user[r["user_id"]][r["strategy"]] = r["ndcg_at_10"]
    order = [u["user_id"] for u in users]
    matrix = {s: np.array([by_user[uid][s] for uid in order]) for s in STRATEGIES}
    attrs = {key: np.array([u[key] for u in users]) for key in ("user_group", "follows", "taste")}

    overall = {s: {**bootstrap(matrix[s], seed, n_boot), "n": len(order)} for s in STRATEGIES}

    def lift(mask) -> dict | None:
        n = int(mask.sum())
        if n == 0:
            return None
        best = max(BASELINES, key=lambda s: (matrix[s][mask].mean(), -BASELINES.index(s)))
        r = bootstrap(matrix["learned"][mask] - matrix[best][mask], seed, n_boot)
        return {"n": n, "best_baseline": best, "learned": float(matrix["learned"][mask].mean()),
                "baseline": float(matrix[best][mask].mean()), **r, "verdict": verdict(r) if n >= 2 else "unclear"}

    slices = [("all users", "", lift(np.ones(len(order), dtype=bool)))]
    for key, values in (("user_group", USER_GROUPS), ("follows", ["follows nobody", "follows someone"]),
                        ("taste", ["mostly fresh posts", "mostly older posts"])):
        for value in values:
            result = lift(attrs[key] == value)
            if result:
                slices.append((key, value, result))
    per_group = {}
    for g in USER_GROUPS:
        mask = attrs["user_group"] == g
        if mask.any():
            per_group[g] = {s: {**bootstrap(matrix[s][mask], seed, n_boot), "n": int(mask.sum())} for s in STRATEGIES}
    return {"overall": overall, "slices": slices, "per_group": per_group}


def write_results_csv(rows: list[dict], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["user_id", "strategy", "ndcg_at_10", "n_relevant", "user_group"])
        for r in sorted(rows, key=lambda r: (r["user_id"], STRATEGIES.index(r["strategy"]))):
            writer.writerow([r["user_id"], r["strategy"], f"{r['ndcg_at_10']:.6f}", r["n_relevant"], r["user_group"]])


def _interval(r: dict, sign: bool = False) -> str:
    f = "{:+.3f}" if sign else "{:.3f}"
    return f"{f.format(r['mean'])} [{f.format(r['low'])}, {f.format(r['high'])}]"


def baseline_markdown(summary: dict, meta: dict, leakage: list[int]) -> str:
    lines = ["# Baseline table: offline evaluation of the feed", "",
             "Generated by `python scripts/evaluate.py`. Protocol: `docs/evaluation-protocol.md`. "
             "NDCG@10 per user, mean over users, 95 % paired bootstrap interval over users.", "",
             "## Run", "", "| | |", "|---|---|"]
    lines += [f"| {k} | `{v}` |" for k, v in meta.items()]
    lines += ["", "## The four strategies", "", "| strategy | mean NDCG@10 [95 % interval] | users |", "|---|---|---:|"]
    for s in STRATEGIES:
        r = summary["overall"][s]
        lines.append(f"| {s}{' (evaluation-only scorer)' if s == 'popularity' else ''} | {_interval(r)} | {r['n']:,} |")
    lines += ["", "## `learned` minus the best baseline", "",
              "The best baseline is chosen inside each slice (highest mean NDCG@10 there). "
              "`wins` / `loses` only when the interval excludes 0.", "",
              "| slice | users | best baseline | learned | baseline | learned − baseline [95 % interval] | verdict |",
              "|---|---:|---|---:|---:|---|---|"]
    for key, value, r in summary["slices"]:
        name = "**all users**" if key == "all users" else f"{key}: {value}"
        lines.append(f"| {name} | {r['n']:,} | {r['best_baseline']} | {r['learned']:.3f} | {r['baseline']:.3f} | "
                     f"{_interval(r, sign=True)} | **{r['verdict']}** |")
    lines += ["", "## Per user group (all strategies)", "",
              "| user group | users | " + " | ".join(STRATEGIES) + " |", "|---|---:|" + "---|" * len(STRATEGIES)]
    for g, results in summary["per_group"].items():
        lines.append(f"| {g} | {results['learned']['n']:,} | " + " | ".join(_interval(results[s]) for s in STRATEGIES) + " |")
    total = sum(leakage)
    lines += ["", "## Overlap with the period the model was trained on", "",
              f"Of the {total:,} relevant likes (after T): {leakage[0]:,} fall before {LAB_TRAIN_END:%Y-%m-%d} "
              f"(Lab 05 training period), {leakage[1]:,} in [{LAB_TRAIN_END:%Y-%m-%d}, {LAB_TEST_START:%Y-%m-%d}) "
              f"(the Lab 05 validation period, used to choose the hyper-parameters), {leakage[2]:,} after "
              f"{LAB_TEST_START:%Y-%m-%d} (never seen in the lab before its single test run).", ""]
    return "\n".join(lines)


# ----------------------------------------------------------------------------- dashboard
def _png(fig) -> str:
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=110, bbox_inches="tight", metadata={"Software": None})
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def charts(summary: dict) -> list[tuple[str, str]]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import TwoSlopeNorm

    out = []
    # 1. the four strategies with intervals
    fig, ax = plt.subplots(figsize=(8, 3.6))
    for i, s in enumerate(STRATEGIES):
        r = summary["overall"][s]
        ax.errorbar(r["mean"], i, xerr=[[r["mean"] - r["low"]], [r["high"] - r["mean"]]], fmt="o",
                    color=COLORS[s], capsize=5, ms=9)
    ax.set_yticks(range(len(STRATEGIES)), STRATEGIES)
    ax.set_xlim(0, max(0.05, max(summary["overall"][s]["high"] for s in STRATEGIES) * 1.15))
    ax.set_xlabel("mean NDCG@10 over users (95 % bootstrap interval)")
    ax.set_title("Which strategy puts the posts users will like into their top 10?")
    ax.grid(axis="x", alpha=0.3)
    out.append(("Which strategy puts the posts users will like into their top 10?", _png(fig)))
    plt.close(fig)

    # 2. learned minus the best baseline per slice, coloured on a diverging scale centred on 0
    slices = summary["slices"]
    diffs = [r["mean"] for _, _, r in slices]
    m = max(0.05, max(abs(r["low"]) for _, _, r in slices), max(abs(r["high"]) for _, _, r in slices))
    norm, cmap = TwoSlopeNorm(vmin=-m, vcenter=0, vmax=m), plt.get_cmap("RdBu")
    fig, ax = plt.subplots(figsize=(9, 0.55 * len(slices) + 1.6))
    for y, (key, value, r) in enumerate(slices):
        ax.errorbar(r["mean"], y, xerr=[[r["mean"] - r["low"]], [r["high"] - r["mean"]]], fmt="o",
                    color=cmap(norm(r["mean"])), ecolor="#555555", capsize=4, ms=9, mec="#333333")
    ax.set_yticks(range(len(slices)),
                  [f"{'all users' if k == 'all users' else v}  vs {r['best_baseline']}  (n={r['n']})" for k, v, r in slices])
    ax.invert_yaxis()
    ax.axvline(0, color="black", lw=1)
    ax.set_xlim(-m * 1.1, m * 1.1)
    ax.set_xlabel("NDCG@10: learned minus the best baseline in the slice (left of 0 = learned loses)")
    ax.set_title("Where does the trained model beat or lose to the best simple feed?")
    fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), ax=ax, label="difference (centred on 0)")
    out.append(("Where does the trained model beat or lose to the best simple feed?", _png(fig)))
    plt.close(fig)

    # 3. per user group, all strategies, bars from 0 with intervals
    groups = list(summary["per_group"])
    fig, ax = plt.subplots(figsize=(9, 4))
    width = 0.8 / len(STRATEGIES)
    for j, s in enumerate(STRATEGIES):
        means = [summary["per_group"][g][s]["mean"] for g in groups]
        err = [[summary["per_group"][g][s]["mean"] - summary["per_group"][g][s]["low"] for g in groups],
               [summary["per_group"][g][s]["high"] - summary["per_group"][g][s]["mean"] for g in groups]]
        ax.bar(np.arange(len(groups)) + (j - 1.5) * width, means, width, yerr=err, capsize=3, color=COLORS[s], label=s)
    ax.set_xticks(range(len(groups)), [f"{g}\n(n={summary['per_group'][g]['learned']['n']})" for g in groups])
    ax.set_ylim(0, None)
    ax.set_ylabel("mean NDCG@10 (95 % interval)")
    ax.set_xlabel("user group (likes before the cut-off)")
    ax.legend(fontsize=8, loc="upper left", bbox_to_anchor=(1.01, 1), title="strategy")
    ax.set_title("Does the ranking of strategies change with how much we know about the user?")
    out.append(("Does the ranking of strategies change with how much we know about the user?", _png(fig)))
    plt.close(fig)
    return out


def dashboard_html(summary: dict, meta: dict, leakage: list[int], seed: int, n_boot: int) -> str:
    def esc(text) -> str:
        return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    meta_rows = "".join(f"<tr><th>{esc(k)}</th><td><code>{esc(v)}</code></td></tr>" for k, v in meta.items())
    strat_rows = "".join(
        f"<tr><td><span class='dot' style='background:{COLORS[s]}'></span>{s}</td><td>{_interval(summary['overall'][s])}</td>"
        f"<td>{summary['overall'][s]['n']:,}</td></tr>" for s in STRATEGIES)
    lift_rows = "".join(
        f"<tr class='{r['verdict']}'><td>{'all users' if k == 'all users' else esc(k + ': ' + v)}</td><td>{r['n']:,}</td>"
        f"<td>{r['best_baseline']}</td><td>{_interval(r, sign=True)}</td><td><b>{r['verdict']}</b></td></tr>"
        for k, v, r in summary["slices"])
    figures = "".join(f"<figure><img alt='{esc(t)}' src='data:image/png;base64,{data}'><figcaption>{esc(t)}</figcaption></figure>"
                      for t, data in charts(summary))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>InstaKill offline evaluation</title>
<style>
body {{ font: 15px/1.5 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; margin: 0 auto; max-width: 980px; padding: 24px 16px; color: #1a1a1a; background: #fff; }}
h1 {{ font-size: 24px; margin-bottom: 4px; }} h2 {{ font-size: 18px; margin-top: 32px; border-bottom: 1px solid #ddd; padding-bottom: 4px; }}
table {{ border-collapse: collapse; width: 100%; font-size: 14px; }} th, td {{ text-align: left; padding: 6px 8px; border-bottom: 1px solid #eee; vertical-align: top; }}
th {{ color: #555; font-weight: 600; }} code {{ font-size: 13px; word-break: break-all; }}
tr.wins td:last-child {{ color: #1a6fb0; }} tr.loses td:last-child {{ color: #c4121e; }} tr.unclear td:last-child {{ color: #8a6d00; }}
.dot {{ display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; }}
figure {{ margin: 24px 0; }} img {{ max-width: 100%; height: auto; }} figcaption {{ color: #555; font-size: 13px; }}
.note {{ color: #555; font-size: 14px; }}
</style></head><body>
<h1>InstaKill: offline evaluation of the feed</h1>
<p class="note">Time-split replay of the database at the cut-off T. NDCG@10 per user; 95 % paired bootstrap intervals over users
({n_boot:,} resamples, seed {seed}). A verdict is <b>wins</b> or <b>loses</b> only when the interval excludes 0.
Protocol and limitations: <code>docs/evaluation-protocol.md</code>.</p>
<h2>Run</h2><table>{meta_rows}</table>
<h2>Baseline table</h2>
<table><tr><th>strategy</th><th>mean NDCG@10 [95 % interval]</th><th>users</th></tr>{strat_rows}</table>
<h2>learned minus the best baseline, per slice</h2>
<table><tr><th>slice</th><th>users</th><th>best baseline</th><th>difference [95 % interval]</th><th>verdict</th></tr>{lift_rows}</table>
<p class="note">Relevant likes by Lab 05 period: {leakage[0]:,} in the training period, {leakage[1]:,} in the validation period
(hyper-parameters were chosen there), {leakage[2]:,} later.</p>
<h2>Charts</h2>{figures}
</body></html>
"""


# ----------------------------------------------------------------------------- command line
def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Offline evaluation of the feed strategies (time-split replay).")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="database to evaluate (default: instakill.db)")
    parser.add_argument("--cutoff", help="cut-off time T, ISO format (default: when 80 %% of the likes had happened)")
    parser.add_argument("--seed", type=int, default=42, help="bootstrap seed (default 42)")
    parser.add_argument("--out", default=str(ROOT / "reports"), help="output folder (default reports/)")
    args = parser.parse_args(argv)
    result = run(Path(args.db), parse_time(args.cutoff) if args.cutoff else None, args.seed, Path(args.out))
    s = result["summary"]
    print(f"cut-off {result['meta']['cut-off T']}, {result['meta']['users evaluated']} users")
    for name in STRATEGIES:
        print(f"  {name:14s} NDCG@10 {_interval(s['overall'][name])}")
    _, _, overall = s["slices"][0]
    print(f"  learned - {overall['best_baseline']}: {_interval(overall, sign=True)} -> {overall['verdict']}")
    print(f"wrote {args.out}/eval_results.csv, baseline_table.md, dashboard.html")


if __name__ == "__main__":
    main()
