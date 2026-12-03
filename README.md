# What Survives the Message Limit?

Critical-fact preservation in Swahili and Luganda SMS.
Code, results and dataset for the paper at the **2026 AI for African Languages Conference** (PMLR).

A length check catches a message that is too long. It cannot catch one that **fits but has lost a
critical fact** — a dose without its interval, a hazard without its place. We call that a *silent
failure*, measure it for twelve LLMs on health and farming advisories in English, Swahili and
Luganda and for five of them on real CAP weather alerts, and test a *select-then-assemble*
alternative: LLMs write wordings offline, deterministic checks filter them, and an exact solver
sends either a message that passes every check or a fixed referral line.

At one segment, five of six GPT models fail silently on 5–12% of Luganda advisories and the six
open-weight models on 37–83%. Assembly sends no silent failure the checks can see; its cost is more
referrals as the budget tightens. **The guarantee covers the presence of the checked anchors, not
meaning** — a native Swahili reviewer found 7 errors in 120 checker-passed messages, 6 of which
every LLM judge also passed.

> **Do not deploy anything here.** The advisories are not clinically reviewed and some are
> outdated; agricultural values are illustrative; the Luganda wordings have had no native-speaker
> review. See [Caveats](#caveats).

## Quickstart

```bash
make install
```

```bash
make all
```

`make all` recomputes **every number in the paper** from the cached model outputs in `cache/` — no
API key, no GPU, no network, no cost. It runs the scorer self-test (18 paper table cells reproduced
exactly), the deterministic analyses, the LaTeX tables and figures, and the dataset build.

```bash
make help
```

lists every target. [docs/USAGE.md](docs/USAGE.md) explains each stage, what it costs and what it
needs.

## Layout

| Path | What |
|---|---|
| `src/` | All pipeline and analysis code (30 scripts). Entry points are documented in each file's docstring and in [docs/USAGE.md](docs/USAGE.md). |
| `data/` | Inputs: the 60 advisories with their unit checks, 974 CAP alerts, nine wording banks, judge item sets. |
| `cache/` | Every model call ever made, keyed by model + prompt + tag. This is why the offline targets are free. |
| `results/` | Scored runs (`*.jsonl`), summaries (`*.txt`) and audit labels (`*.json`) — the paper's provenance. 56 files. |
| `release/` | Builds the Hugging Face dataset: `build_release.py`, the standalone scorer `evaluate.py`, the dataset card and the component license audit. |
| `review_protocol/` | The native-speaker review instrument, its scorer, and the published adjudicated Swahili verdicts. |
| `docs/` | Usage notes and dataset notes. |

The paper's LaTeX sources are not in this repository. `make tables` regenerates every table and
figure into `paper/`, which is gitignored — the numbers live in `results/`, and the LaTeX is a
build product.

`src/` and `data/` are byte-identical to the versions that produced the paper. Nothing in them was
edited for this release; the dataset's extra metadata is added by `release/metadata.py` when the
dataset is built.

### Core modules

| Module | Role |
|---|---|
| `src/sms.py` | GSM-7 / UCS-2 cost model: 160 septets per segment, 70 code units if any character falls outside GSM-7. |
| `src/check.py` | The deterministic checker. Per-fact anchors (number + unit, or concept words) plus a language check. The lexicon was frozen before any baseline ran. |
| `src/solve.py` | Exact DP solver over the wording bank, plus greedy, fixed-template and fallback policies. |
| `src/baselines.py` | Free-form writer policies: Prompt, checker+retry, critical-first. |
| `src/llm.py`, `src/modal_vllm.py` | Backends: GPT via the Codex CLI in a read-only sandbox; open-weight models as offline vLLM batch jobs on Modal. |
| `src/analyze.py` | Every table and figure in the paper. |

## Dataset

The benchmark is released separately on the Hugging Face Hub: 60 advisories (332 fact units, 199
critical), 974 real CAP alerts in Swahili, English and French, 108k candidate wordings, 181k scored
system outputs, and 398 adjudicated native-speaker Swahili fact verdicts.

```bash
make dataset                                        # build release/hf_dataset/ locally
make hf-push HF_REPO=your-user/your-dataset-name    # upload it, private
make hf-status HF_REPO=your-user/your-dataset-name  # confirm it is private
```

`make hf-push` creates a **private** dataset and needs `hf auth login` first. It sets the repo
private before sending any file, and re-asserts it even if the repo already existed as public, so
the data is never briefly world-readable. `make hf-public` opens it up when you are ready — treat
that as one-way.

Read [release/DATASET_CARD.md](release/DATASET_CARD.md) and [docs/DATASET.md](docs/DATASET.md)
before going public — in particular the component license notes in
[release/LICENSES.md](release/LICENSES.md).

Scoring your own system against the benchmark needs nothing from this repo:

```bash
python evaluate.py predictions.jsonl    # inside the dataset folder
```

## What the numbers mean

**Cmp** (completeness) is a *lexical* test: every checked critical anchor survives truncation to the
budget, in the requested language. It is not a judgment of meaning. The checker misses spelling
variants, accepts some garbled text that contains the right tokens, requires digits, and leaves 7 of
199 critical advisory units with no checks at all. `review_protocol/labels/adjudicated_sw.jsonl` is
the one place to hold a lexical score against a human reading.

**Sil** (silent failure) is the headline failure mode: the message fits, the system did not declare
that the instruction would not fit, and Cmp fails.

## Caveats

- The 60 advisories are author-written paraphrases of public WHO guidance and label-style
  agricultural practice. **The authors are not clinicians or agronomists.** Some content is
  outdated — the zinc regimen was revised by WHO in December 2024. Agricultural rates are
  illustrative.
- Luganda had no native-speaker review. Its meaning-level results rest on LLM judges and the
  authors' own non-native audit.
- The native Swahili review is one reviewer, 120 messages, one budget; 2 of 398 facts are still
  undecided. The reviewer's raw labels are withheld — the engagement did not include a publication
  grant — and only the authors' final adjudicated verdicts are published. See
  `review_protocol/build_adjudicated.py` for exactly what was dropped.
- Content-aware retry is scored by the same checker that gives it feedback.
- Codex CLI, vLLM and Anthropic SDK versions were not recorded, no Hugging Face revision is pinned,
  and run dates are not in the results files. The offline targets are deterministic regardless,
  because they read the cached outputs.

## License

Code: [MIT](LICENSE). Dataset: CC BY 4.0 for author-written content and annotations, with
per-component terms carried through — see [release/LICENSES.md](release/LICENSES.md) for the full
audit, including the OpenAI and Gemma model-output notes.

## Citation

```bibtex
@inproceedings{aluguvelly2026survives,
  title     = {What Survives the Message Limit? Critical-Fact Preservation in Swahili and Luganda SMS},
  author    = {Aluguvelly, Avinash Goutham},
  booktitle = {Proceedings of the 2026 AI for African Languages Conference},
  series    = {Proceedings of Machine Learning Research},
  year      = {2026}
}
```
