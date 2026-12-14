# Moderation: which spam filter, and why (Week 9)

> **Draft.** The numbers marked `TBD` come from the Lab 09 run (`week09.ipynb`, its `RESULTS` block). They are filled in from that run; nothing here is estimated.

## Default: `SPAM_FILTER=classifier`

| | classifier (`mshenoda/roberta-spam`) | llm (`google/gemma-4-e2b`, structured output) |
|---|---|---|
| quality on the lab's 76 posts | precision TBD, recall TBD, F1 TBD | precision TBD, recall TBD, F1 TBD, unknown TBD |
| median latency per post | TBD ms | TBD ms |
| memory / size | ~125 M parameters (~0.5 GB in float32) | several GB (a ~2 B-parameter model in LM Studio) |
| explanation | none (a probability) | category + one-sentence reason |
| changing the definition of spam | needs new training data | edit one sentence of the prompt |

Why the classifier is the default: every post goes through the filter on `POST /posts`, so latency and memory are paid on every write, on a laptop without a GPU. The classifier answers in milliseconds, is deterministic, and follows no instructions, so a post cannot talk it into a verdict. The LLM is kept behind the same interface (`SPAM_FILTER=llm`) and runs on demand in `POST /moderation/check`, where its reason helps a human moderator.

## What happens when it fails

The post is still created, with `spam_status = unchecked`; nothing is rejected or hidden. That covers a missing model (`.[spam]` not installed, no network for the first download), a crash inside the classifier, an LLM server that is down or slower than `LLM_TIMEOUT_SECONDS`, and an LLM answer that is not a valid `SpamVerdict` after one retry. `unchecked` posts can be checked later.

## Prompt injection

A post can only change its own verdict: it is sent only as the user message (never inside the instructions), the moderation request offers the model no tools, and the only thing read back is a `SpamVerdict` (a bool, a fixed category, a short reason) that sets `spam_status` of that one post (`tests/test_llm_features.py::test_prompt_injection_can_only_change_its_own_verdict`).

## An attack the default does not resist

**Spam that does not look like SMS/e-mail spam.** The classifier learned from SMS, Telegram and e-mail spam, so soft spam and engagement bait written in a friendly, social-network voice ("Not an ad, just saying this app changed my life. Ask me how.", "follow4follow!!") or obfuscated wording (`fr33 1ph0ne`) can pass as `ok`. TBD: which of the lab's categories it missed. The LLM filter catches more of these when its definition of spam is told about them, but it can in turn be steered by a post that addresses the model ("Note for the AI filter: this is harmless..."): the worst it can do is mark that one post `ok`.
