# Usage

Two kinds of target. **Offline** targets recompute the paper from the cached model outputs in
`cache/llm.jsonl` — no API key, no GPU, no network, no cost. **Online** targets re-run a stage that
calls a model; every call is cached by `(model, prompt, tag)`, so on a clean checkout they are
no-ops and only a model or budget we never ran costs anything.

`make help` lists everything. This page explains what each stage does and needs.

## Reproducing the paper

```bash
make install
make all
```

`make all` is `verify` + `analysis` + `tables` + `dataset`. On a laptop it takes a few minutes; the
solver sweep is already scored in `results/`, so nothing is re-solved.

| Target | Does | Writes |
|---|---|---|
| `make verify` | Scorer self-test: re-scores 18 published table cells from `results/` with the standalone scorer and compares them to the values in the paper. Prints `ALL MATCH`. | nothing |
| `make analysis` | `extra.py` (retry effect, non-GSM characters), `stats.py` (bootstrap CIs over advisories), `optsweep.py` (assembly budget sweep), `analyze_judge.py` (LLM panel), `analyze_alerts.py` (alert tables) | `results/*.txt`, `results/*.json` |
| `make tables` | Every table and figure in the paper | `paper/tables/*.tex`, `paper/figures/` (gitignored) |
| `make ablations` | Encoding ablation, pooled-bank × gate 2×2, coverage-first greedy, number-word sensitivity | `results/ablation_*`, `results/greedy_cf_*`, `results/numword_sensitivity.txt` |
| `make review-score` | Summarises the adjudicated Swahili verdicts (398 facts → 7 errors) | stdout |
| `make review-test` | Smoke-tests `score_review.py` end to end on **synthetic** labels. Never report its numbers. | `review_protocol/tests/FAKE_out/` |
| `make dataset` | Builds the Hugging Face dataset folder from `data/` + `results/` + the adjudicated verdicts | `release/hf_dataset/` |

`make verify` is the one to run first: if it prints `ALL MATCH`, the shipped results agree with the
paper cell for cell.

### Checking a result by hand

`results/` holds one JSONL record per scored message: `adv`, `lang`, `B` (budget in GSM-7 septets),
`method`, `model`, `text`, `fits`, `complete_full`, `complete_delivered`, `segments`, `enc`,
`fallback`. Filenames say where a record came from — `llm_<model>.jsonl` for free-form writers,
`solvers[_<bank>].jsonl` for assembly, `alerts_*` for the CAP test set.

Note that `analyze.py` applies a wrong-language adjustment when it aggregates, so a raw
`complete_delivered` in `results/` can differ from the published cell. The dataset's
`outputs/*.parquet` keeps the raw values under `orig_*` names for exactly this reason, and
`evaluate.py` reproduces the published numbers.

## The dataset

```bash
make dataset
make hf-push HF_REPO=your-user/your-dataset-name     # private
make hf-status HF_REPO=your-user/your-dataset-name
```

See [DATASET.md](DATASET.md). `hf-push` creates a **private** dataset and needs `hf auth login`
first; `make hf-public` opens it up when you are ready, which is effectively one-way.

## Online stages

These call models. Read this before running one.

```bash
make data            # data/advisories.json         -- no model calls, pure Python
make alerts-data     # data/alerts*.json            -- no model calls, reads data/hazards/
make solvers         # results/solvers.jsonl        -- no model calls, CPU only
make wordings        # data/alternatives.json       -- one call per unit per language
make gate            # data/alternatives_*-gated.json
make llm MODEL=gpt-5.5 B=160
make llm-open MODEL=qwen3.5-4b B=160
make alerts MODEL=gpt-5.5 B=160
make judge
make review-sheets   # blinded workbooks -- no model calls
```

### Backends

**GPT models** run through the Codex CLI, not a Python package. `src/llm.py` invokes:

```
codex exec -m <model> -s read-only --skip-git-repo-check --ephemeral --ignore-user-config \
  -c model_reasoning_effort="low"
```

from an empty temporary directory, with the prompt on standard input after a preamble that tells
the model not to use tools. You need `codex` on `PATH` and signed in. Models: `gpt-5.5`,
`gpt-5.6-luna`, `gpt-6-luna`, `gpt-6-sol`, `gpt-6.1-sol`, `gpt-6-astra`.

**Open-weight models** run as *offline vLLM batch jobs on Modal* — no served endpoint. You need a
Modal account (`modal setup`) and, for gated checkpoints, `HF_TOKEN` in the environment.
`make llm-open` runs `batch_open.py` to collect every prompt and send one batch, then `run.py` to
score from the cache. Models: `qwen3.5-4b`, `qwen3.5-9b`, `gemma3-4b`, `gemma4-e2b`,
`sunflower-9b`, `sunflower-gemma4-e2b`, `sunflower-gemma4-e2b-sys`. One NVIDIA L40S by default;
`GPU=H100` for the larger jobs (required for `sunflower-gemma4-e2b-sys`).

**Claude** (semantic gate and one judge) uses the Anthropic SDK, which reads `ANTHROPIC_API_KEY`
from the environment.

`src/llm.py` also contains an Ollama path and `src/judge.py` a Gemini path (`GEMINI_API_KEY`). **No
reported result uses either**; they are left in because they were in the code that produced the
runs.

### Environment variables

| Variable | Used by | Default | Effect |
|---|---|---|---|
| `METHODS` | `run.py`, `batch_open.py` | `prompt,retry,crit1st` | Which free-form policies to run |
| `WORKERS` | `run.py`, `retry_content.py` | 8 / 6 | Parallel model calls |
| `GEN_MODEL` | `gen_alts.py` | `gpt-5.5` | Which model writes the wording bank |
| `ABBREV` | `gen_alts.py` | unset | Build the abbreviated bank |
| `ALERT_SET` | `run_alerts.py` | `""` (sw/en) | `fr` for the French alert set |
| `GPU` | `batch_open.py` | L40S | `H100` for the larger batch jobs |
| `HF_TOKEN` | `modal_vllm.py` | unset | Passed to the Modal job for gated checkpoints |
| `ANTHROPIC_API_KEY` | `judge*.py`, `sem_gate.py` | — | Claude judge and semantic gate |
| `GEMINI_API_KEY` | `judge.py` | — | Unused path, see above |

### Full pipeline order

If you were rebuilding from nothing:

```bash
make data                       # 1. advisories, unit checks, fallback lines
make alerts-data                # 2. CAP alert test set
make wordings                   # 3. wording bank per unit per language
make gate                       # 4. semantic gate over the bank
make solvers                    # 5. exact / greedy / template over the budget sweep
make llm MODEL=gpt-5.5 B=160    # 6. free-form baselines, one model at a time
make alerts                     # 7. the same on real alerts
make judge                      # 8. LLM judge panel
make ablations                  # 9. ablations and sensitivity analyses
make all                        # 10. verify, analyse, tables, dataset
```

Steps 1, 2 and 5 call no model. Step 3 is one call per unit per language, repeated up to twice more
only if the reply is not JSON with every fact id. Step 8 is three runs per item per judge.

`make alerts-data` reads `data/hazards/warnings.jsonl`, which ships. The 223 MB of raw CAP feed
files behind it, and the travel-advisory corpus, do **not** ship — `src/scrape_hazards.py` and
`src/scrape_advisories.py` re-collect them, but the feeds have moved on since 2026-10-02, so a
re-collection will not reproduce `warnings.jsonl` exactly.

## Native-speaker review

`review_protocol/` holds the instrument and the published labels.

| File | What |
|---|---|
| `score_review.py` | Agreement (κ, weighted κ, Krippendorff α), adjudication queue, per-system error rates, McNemar, LLM-judge accuracy against human labels |
| `build_practice.py` | Builds the five practice messages per language |
| `build_adjudicated.py` | How the published verdicts were derived from the reviewer's returns |
| `labels/adjudicated_sw.jsonl` | 398 adjudicated fact verdicts over 120 Swahili messages at B=160 |
| `tests/make_fake_filled.py` | Synthetic filled sheets, for testing `score_review.py` only |

`src/make_review_sheets.py` regenerates the blinded workbooks from `results/`; the blinding key is
`results/annotation_key.json`.

The reviewer's own per-fact labels, wrong-word notes, comments and naturalness ratings are **not in
this repository**. They are one paid contractor's work and the engagement did not include a
publication grant, so only the authors' final adjudicated verdicts are published.
`build_adjudicated.py` is the record of what was dropped; it will not run here, because its input
is withheld.

`score_review.py` expects two reviewers per language and so cannot run on the shipped labels, which
are one reviewer's, adjudicated. It ships as the protocol's scorer; `make review-test` builds the
blinded workbooks, fills them with synthetic verdicts and scores them, which exercises every code
path without claiming anything. Its numbers are random — never report them.

## Troubleshooting

**`make verify` fails.** Something in `results/` changed. `git status` on `results/` will show it.

**`ModuleNotFoundError: pyarrow`** in `make dataset` — `make install`.

**An online target returns instantly.** That is the cache working. Delete nothing to force a
re-run; change the tag, or run with a model or budget that was never run.

**`codex: command not found`** — only the online GPT targets need it. The offline targets do not.

**Different numbers after re-running an online stage.** Expected for a new model or budget. The
published cells come from the cached outputs, which the offline targets read.
