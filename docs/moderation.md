# Moderation: which spam filter, and why (Week 9)

Numbers from my Lab 09 run (`week09.ipynb`, Colab **without GPU**: the notebook's fast mode scores **19 of the 76 lab posts** (every 4th) and 20 SMS, so one post is 5 points of recall; latency measured on Colab CPU).

## Default: `SPAM_FILTER=classifier`

| | classifier (`mshenoda/roberta-spam`) | llm (`gemma4:e2b-it-qat`, structured output) | dummy (always "not spam") |
|---|---|---|---|
| lab posts (19): precision / recall / F1 | **1.00 / 0.89 / 0.94** | 0.88 / 0.78 / 0.82 | 0.00 / 0.00 / 0.00 (accuracy 0.53) |
| lab posts: accuracy, unknown | 0.95, 0 | 0.84, 0 | 0.53, 0 |
| SMS (20, 1 spam): accuracy | 1.00 | 1.00 | 0.95 |
| median latency per post | **174 ms** | 16,561 ms (~95x slower) | 0 |
| size | 125 M parameters (~0.5 GB in float32) | ~2 B-parameter model, several GB | none |
| explanation | none (a probability) | category + one-sentence reason | none |
| changing the definition of spam | needs new training data | edit one sentence of the prompt | — |

Why the classifier is the default: it was better on every quality number of my run **and** about 95 times faster. Every post goes through the filter on `POST /posts`, on a laptop without a GPU, so 16 s per post would make posting feel broken. The classifier is deterministic and follows no instructions. The LLM stays behind the same interface (`SPAM_FILTER=llm`) and runs on demand in `POST /moderation/check`, where its reason helps a human moderator. Caveat: 19 posts are too few to call the quality gap certain; the latency gap is not in doubt.

Where they failed (all 3 disagreements with the truth):

| kind | post | classifier | llm |
|---|---|---|---|
| scam | "Hello dear, I am a widow with an inheritance of 4 million dollars..." | spam ✓ | **ok** ✗ |
| soft_spam | "My friend and I started a little page about plants... link in our profile." | **ok** ✗ | **ok** ✗ |
| tricky_ham | "I won the department chess tournament!! Free pizza on me tonight..." | ok ✓ | **spam** ✗ |

By kind: both filters were perfect on engagement bait, injection, normal posts and promotions in this sample; both caught half of the soft spam.

## What happens when it fails

The post is still created, with `spam_status = unchecked`; nothing is rejected or hidden. That covers a missing model (`.[spam]` not installed, no network for the first download), a crash inside the classifier, an LLM server that is down or slower than `LLM_TIMEOUT_SECONDS`, and an LLM answer that is not a valid `SpamVerdict` after one retry. `unchecked` posts can be checked later.

## Prompt injection

A post can only change its own verdict: it is sent only as the user message (never inside the instructions), the moderation request offers the model no tools, and the only thing read back is a `SpamVerdict` (a bool, a fixed category, a short reason) that sets `spam_status` of that one post (`tests/test_llm_features.py::test_prompt_injection_can_only_change_its_own_verdict`).

## An attack the default does not resist

**Soft spam in a friendly, social-network voice.** The classifier learned from SMS, Telegram and e-mail spam, where spam shouts (prizes, numbers, URGENT). A polite plug with no money or prize words, like "My friend and I started a little page about plants, it would mean a lot if you checked the link in our profile", passes as `ok` (it did in my run, for both filters). A spammer can rewrite any promotion in that voice. Mitigation: a human looks at `/moderation/check` for reported posts, or the classifier is fine-tuned on social-network spam.
