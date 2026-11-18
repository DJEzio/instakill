# Evaluation protocol: offline replay of the feed (Week 7)

Reproduce: seed the MovieLens database, then run the script. From a fresh clone this rebuilds `reports/baseline_table.md` and `reports/eval_results.csv` byte for byte.

```bash
pip install -e ".[dev]"                                       # or ".[eval]" for the charts only
python -m scripts.seed_movielens --zip path/to/ml-latest-small.zip
python scripts/evaluate.py                                    # --db instakill.db --seed 42 --out reports/
```

**Question.** On our own data, which feed strategy puts the posts a user is going to like into their top 10, by how much, for which users, and how sure are we? We compare `chronological`, `popularity`, `for_you` and `learned`. We measure the product as it is: nothing in `rank_feed`, the `for_you` weights, the model or the signals was changed for this evaluation.

**Data.** The database is filled by `scripts/seed_movielens.py` from MovieLens `latest-small`: each movie is a post (created when it was first rated, authored by its first rater), a rating of 4 or more is a like (likes of one's own post are dropped, 4,099 of 48,580), and A follows B from the moment A likes a 3rd post authored by B. The data itself is not committed.

**Cut-off and snapshot.** The cut-off `T` is the moment by which 80 % of the likes had happened (`2016-02-09 20:36:25 UTC`: 35,584 of 44,481 likes are before it). The script copies the database to a temporary file and deletes every like, follow and post created at or after `T` (and users created after `T` with no posts). The follow rule only looks at likes that already happened, so the follows left in the snapshot are exactly the follows the app had at `T`; no rule in the snapshot can see the future. A test checks that the snapshot has nothing at or after `T`.

**Users.** Every user with at least 3 likes before `T` and at least 1 like after `T` on a post that exists in the snapshot: **25 users**. MovieLens users mostly rate in one burst, so few of the 610 users are active on both sides of the cut-off.

**Candidates.** Exactly the service's candidates: every snapshot post that is not the user's own and that the user has not liked before `T`. For `chronological`, `for_you` and `learned` the script calls `app.services.get_feed(user_id, 10, strategy, now=T)`, the function `GET /feed` calls (a test counts the calls). `popularity` is not an API strategy: it is an evaluation-only scorer over the same candidates (likes in the 365 days before `T`, ties by `post_id`).

**Relevance.** The relevant posts of a user are the snapshot posts they liked at or after `T` (633 likes in total, on average 25 per user). Several relevant posts per user are normal.

**Metric.** NDCG@10 per user: `DCG = Σ rel_i / log2(i + 2)` over the 10 returned positions, divided by the DCG of a perfect top 10 (all relevant posts first). Between 0 and 1. These numbers are **not comparable to the labs'**: there one liked movie is hidden among 99 random ones; here a strategy ranks the whole candidate set (about 7,800 posts at `T`) and every later like counts.

**Intervals.** A 95 % paired bootstrap over users (2,000 resamples, seed 42): the same resampled users for every strategy. We report an interval for each strategy's mean and for `learned` minus the best baseline. A verdict is `wins` or `loses` only when the interval excludes 0; otherwise `unclear`. A slice with one user always reads `unclear`.

**Slices.** The lab's user activity groups, counted before `T` (`new (<10 likes)`, `casual (10-49)`, `regular (50-199)`, `power (200+)`), plus two of our own: whether the user follows anybody at `T` (does the follow-based affinity of `for_you` help?) and whether most of the user's relevant posts are fresh (created less than a year before `T`). In each slice `learned` is compared with the best baseline **in that slice**.

**Result.** Overall `learned` (0.160 [0.068, 0.271]) and `popularity` (0.169 [0.082, 0.272]) are indistinguishable: `learned − popularity = −0.008 [−0.038, +0.021]`, **unclear**. Both beat `for_you` (0.082) and `chronological` (0.000: the newest posts at `T` are movies that almost nobody liked later). The only slice with a verdict is power users (`+0.040 [+0.002, +0.094]`, **wins**), on 7 users, so a weak finding. With 25 users the intervals are wide; we do not claim that `learned` is better.

## Known limitations

1. **The model may have seen the future.** `like_model.npz` was trained in Lab 05 on MovieLens likes before 2013-03-19 and its hyper-parameters were chosen on likes between 2013-03-19 and 2016-07-10. Of our 633 relevant likes, **0** fall in the training period, but **210 (33 %)** fall in the period used to choose the hyper-parameters; the other 423 were never seen before the lab's single test run. So `learned` has no direct leakage of its training data, but its tuning favoured exactly part of the period we evaluate on, which can only flatter it; even so it does not beat `popularity` here.
2. **The population is not InstaKill's.** MovieLens is mostly old movies rated years later: 24 of our 25 users like mostly posts older than a year, and only one user mostly fresh posts, too few to measure. A social network is mostly posts from the last few days. The Lab 07 Failure Atlas answers what our slice cannot: on movies less than a year old `for_you` beat the trained model by a wide margin (`−0.467 [−0.527, −0.404]` on validation, confirmed on test), while `learned` won on older movies. On a feed of fresh posts we would therefore expect `for_you` (freshness + follows) to win, and the model would need retraining on InstaKill's own likes.
3. **Small sample.** 25 users; one user in the `new` group and in the `mostly fresh` slice. Every per-slice verdict except the overall one rests on fewer than 25 users.
4. **Dataset artefacts.** Posts are "authored" by their first rater and follows are derived from likes; `for_you`'s 24-hour freshness half-life and 7-day popularity window are built for a live feed, so on years-old posts its freshness is ~0 and its popularity is mostly 0: we measure it as it is, by design.
