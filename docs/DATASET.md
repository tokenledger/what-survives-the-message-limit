# Dataset notes

The benchmark is released on the Hugging Face Hub, not committed here —
`release/hf_dataset/` is a build product and is gitignored.

```bash
make dataset                                        # build it locally (~13 MB)
make hf-push HF_REPO=your-user/your-dataset-name    # upload it, private
make hf-status HF_REPO=your-user/your-dataset-name  # confirm it is private
```

`hf-push` creates the dataset **private**. It runs `hf repos create --private`, then
`hf repos settings --private` — which applies even if the repo already existed as public — and only
then uploads, so the files are never world-readable in between. (`hf upload --private` alone would
not be enough: that flag is ignored when the repo already exists.)

The card that ships with it is [`release/DATASET_CARD.md`](../release/DATASET_CARD.md);
`build_release.py` copies it in as the dataset's `README.md`, so **edit the card, not the copy**.

## What `make dataset` produces

| Config | Rows | From |
|---|---|---|
| `advisories` | 60 (dev 12 / test 48) | `data/advisories.json` |
| `alerts` | 974 (dev 195 / test 779) | `data/alerts.json`, `data/alerts_fr.json` |
| `wordings` | 108,251 | `data/alternatives*.json`, `data/alerts*_alternatives.json` (9 banks) |
| `outputs_advisories` | 159,120 | `results/*.jsonl` |
| `outputs_alerts` | 22,176 | `results/alerts_*.jsonl` |
| `author_audit` | 83 | `results/audit_{negatives,positives}.json` |
| `human_labels_sw` | 398 | `review_protocol/labels/adjudicated_sw.jsonl` |

Plus `scorer/` (`sms.py` and `check.py`, copied verbatim from `src/`), `evaluate.py`, `stats.json`
and `LICENSES.md`.

Splits are stratified with a fixed seed (20261006), 20% dev within each stratum — domain for
advisories, source language for alerts. Output and wording rows inherit their item's split.
Re-running the build reproduces the same split.

## Visibility

| Command | Effect |
|---|---|
| `make hf-push HF_REPO=...` | Upload as a private dataset (sets private first) |
| `make hf-status HF_REPO=...` | Print `private: True/False` and the file count; exits non-zero if public |
| `make hf-private HF_REPO=...` | Close an existing dataset back up |
| `make hf-public HF_REPO=...` | Make it world-readable, after a 10-second abort window |

Going private again does not un-publish anything that was already fetched or indexed. Treat
`hf-public` as one-way.

## Before you go public

Check, in order:

1. **`make verify` prints `ALL MATCH`.** The scorer in the dataset is the paper's scorer, and
   `evaluate.py --selftest` reproduces 18 published cells from the shipped results.
2. **`release/LICENSES.md`.** Two items are still open, and both are judgment calls, not bugs:
   - **CAP provenance.** 168 of the 974 alerts come from Wayback Machine copies; the "public
     domain" label is the feed's own, not a grant from each national met service, and per-service
     terms were not checked. Every row keeps its `source`, `url` and `license_note`.
   - **Model-output terms.** The OpenAI no-competing-models clause binds the account holder, and a
     model trained on the Gemma 3 rows falls under the Gemma terms. Both are noted on the card;
     neither blocks release.
3. **The card's status block is honest.** v0.2 has native-speaker evidence for Swahili only, one
   reviewer, 120 messages, one budget, 2 of 398 facts undecided. Luganda has none.
4. **The reviewer's raw labels are not in the build.** `human_labels/adjudicated_sw.jsonl` should
   carry `final_verdict` and `adjudication_reason` and nothing else from the review. The other
   `human_labels/*.jsonl` are intentionally empty v1.0 placeholders.
5. **`results/annotation_key.json` is not in the build.** It is the blinding key. It ships in this
   repository, where it is provenance, but it is not part of the dataset.

Then:

```bash
hf auth login
make hf-push HF_REPO=your-user/your-dataset-name     # private
make hf-status HF_REPO=your-user/your-dataset-name   # check
make hf-public HF_REPO=your-user/your-dataset-name   # only when the five checks above pass
```

Every target refuses to run without `HF_REPO`. `hf-push` pauses five seconds before uploading and
`hf-public` ten before opening the dataset up.

## Scoring a system against it

Nothing from this repository is needed:

```bash
python evaluate.py predictions.jsonl    # inside the dataset folder
python evaluate.py --selftest
```

`predictions.jsonl` takes one object per line: `{"id", "lang", "budget", "text"}`, optionally
`"system"` and `"fallback"` (true if the system declared that the instruction does not fit and sent
the prespecified referral line instead).

Metrics: **Fit**, **Cmp**, **Sil**, **Decl**, **Seg**, **UCS**, and **Place** for alerts. `Cmp` is a
lexical anchor test, not a judgment of meaning — see the README.

## Versions

- **v0.1** — data, outputs and scorer; no human labels.
- **v0.2** (current) — adds the 398 adjudicated Swahili fact verdicts.
- **v1.0** (planned) — two reviewers per language on the ~257-message core set, agreement
  statistics, the reviewers' raw labels under a release grant, clinician adjudication of disputes.
  **The release grant is the blocker**, not the labelling.
- **v2.0** (planned) — ~300 source-cited advisories, more Ugandan languages.

Bump `VERSION` in `release/build_release.py` and the card's status and versioning blocks together.
