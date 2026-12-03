# What Survives the Message Limit? -- reproduction entry points.
#
# Two kinds of target:
#   OFFLINE  recomputes every number in the paper from the cached model outputs. No API key, no
#            GPU, no network, no cost. `make all` is this.
#   ONLINE   re-runs a stage that calls a model. Every call is cached in cache/llm.jsonl, so these
#            are no-ops on a clean checkout; they only cost money for a model or budget we did not
#            run. Each one prints a warning first.
#
# `make` or `make help` lists everything.

PY      ?= python3
MODEL   ?= gpt-5.5
B       ?= 160
HF_REPO ?=

.DEFAULT_GOAL := help
.PHONY: help install all verify analysis tables dataset clean clean-outputs \
        hf-push hf-status hf-private hf-public \
        data alerts-data wordings gate solvers llm llm-open alerts judge review-sheets \
        ablations review-score review-test online-warning

# ---------------------------------------------------------------- help

help:
	@echo "What Survives the Message Limit? -- make targets"
	@echo
	@echo "  setup"
	@echo "    install          pip install -r requirements.txt"
	@echo
	@echo "  offline (no model calls, no cost) -- this is what reproduces the paper"
	@echo "    all              dataset + verify + analysis + tables"
	@echo "    verify           scorer self-test: reproduce 18 paper table cells exactly"
	@echo "    analysis         every deterministic analysis -> results/*.txt, results/*.json"
	@echo "    tables           LaTeX tables and figures -> paper/ (gitignored)"
	@echo "    ablations        encoding, pooled-bank x gate, coverage-first, number-word runs"
	@echo "    review-score     agreement and error rates from the adjudicated Swahili verdicts"
	@echo "    review-test      smoke-test the review scorer on synthetic labels"
	@echo "    dataset          rebuild release/hf_dataset/ from data/ + results/"
	@echo
	@echo "  publish (all take HF_REPO=user/name)"
	@echo "    hf-push          upload release/hf_dataset/ as a PRIVATE HF dataset"
	@echo "    hf-status        report whether that dataset is private, and its file count"
	@echo "    hf-private       close an existing dataset back up"
	@echo "    hf-public        make it world-readable -- assume this cannot be undone"
	@echo
	@echo "  online (calls models; cached, so normally no-ops -- see docs/USAGE.md)"
	@echo "    data             rebuild data/advisories.json              (no model calls)"
	@echo "    alerts-data      rebuild data/alerts*.json from CAP feeds  (no model calls)"
	@echo "    wordings         wording bank for every unit and language"
	@echo "    gate             semantic gate over a wording bank"
	@echo "    solvers          exact / greedy / template over the budget sweep"
	@echo "    llm MODEL=x B=n  free-form baselines for one Codex model"
	@echo "    llm-open MODEL=x B=n   same, for an open-weight model via Modal vLLM batch"
	@echo "    alerts           the CAP alert test set"
	@echo "    judge            LLM judge panel (3 runs x 4 judges)"
	@echo "    review-sheets    blinded native-speaker review workbooks"
	@echo
	@echo "  housekeeping"
	@echo "    clean            remove __pycache__ and .DS_Store"
	@echo "    clean-outputs    ALSO delete generated tables, figures and hf_dataset/"
	@echo
	@echo "  defaults: MODEL=$(MODEL) B=$(B) PY=$(PY)"

install:
	$(PY) -m pip install -r requirements.txt

# ---------------------------------------------------------------- offline

# dataset first: the scorer that `verify` runs ships inside the dataset folder.
all: dataset verify analysis tables
	@echo
	@echo "OK. Paper numbers recomputed from cached outputs; dataset rebuilt in release/hf_dataset/."

# Standalone `make verify` builds the dataset folder only if it is not already there.
verify: release/hf_dataset/evaluate.py
	@echo "== scorer self-test: 18 paper table cells =="
	cd release/hf_dataset && $(PY) evaluate.py --selftest

release/hf_dataset/evaluate.py:
	$(MAKE) dataset

analysis:
	@echo "== deterministic analyses (no model calls) =="
	$(PY) src/extra.py
	$(PY) src/stats.py
	$(PY) src/optsweep.py
	$(PY) src/analyze_judge.py
	$(PY) src/analyze_alerts.py

tables:
	@echo "== LaTeX tables and figures =="
	$(PY) src/analyze.py
	$(PY) src/analyze_alerts.py
	@echo "wrote paper/tables/*.tex and paper/figures/ (gitignored build products)"

ablations:
	@echo "== ablations and sensitivity (no model calls) =="
	$(PY) src/ablation.py
	$(PY) src/ablation_pool_gate.py
	$(PY) src/greedy_cf.py
	$(PY) src/numword_sensitivity.py

review-score:
	@echo "== native Swahili review: adjudicated verdicts =="
	@$(PY) -c "import json,collections; \
rows=[json.loads(l) for l in open('review_protocol/labels/adjudicated_sw.jsonl')]; \
v=collections.Counter(r['final_verdict'] for r in rows); \
e=collections.Counter(r['system'] for r in rows if r['final_verdict'] in ('wrong','missing')); \
print(len(rows),'facts in',len({r['message_id'] for r in rows}),'messages'); \
print('final verdicts:',dict(v)); \
print('errors after adjudication:',v['wrong']+v['missing'],dict(e)); \
print('still undecided:',v['unsure'])"

# Exercises score_review.py end to end on SYNTHETIC labels. Never report these numbers.
review-test: review-sheets
	@echo "== review scorer smoke test (FAKE labels) =="
	$(PY) review_protocol/tests/make_fake_filled.py
	cd review_protocol && $(PY) score_review.py \
	  --lg tests/FAKE_filled/FAKE_lg_r1.xlsx tests/FAKE_filled/FAKE_lg_r2.xlsx \
	  --sw tests/FAKE_filled/FAKE_sw_r1_facts.csv tests/FAKE_filled/FAKE_sw_r2_facts.csv \
	  --adjudication tests/FAKE_filled/FAKE_adjudication.csv --out tests/FAKE_out
	@echo "OK (synthetic labels -- not results)"

dataset:
	@echo "== rebuild Hugging Face dataset folder =="
	$(PY) release/build_release.py

# ---------------------------------------------------------------- publish

# Uploads the dataset as a PRIVATE Hugging Face dataset. Privacy is set on the repo before any
# file is sent, and is re-asserted even if the repo already existed as public, so the data is
# never readable by anyone else in between. `make hf-public` opens it up, deliberately.
hf-push: dataset
	@if [ -z "$(HF_REPO)" ]; then \
	  echo "ERROR: set the target repo, e.g."; \
	  echo "  make hf-push HF_REPO=your-user/sms-critical-fact-preservation"; \
	  echo; \
	  echo "You need to be logged in first:  hf auth login"; \
	  echo "The dataset is created PRIVATE. Read release/DATASET_CARD.md and docs/DATASET.md first."; \
	  exit 1; \
	fi
	@echo "Target: https://huggingface.co/datasets/$(HF_REPO)  (private)"
	@echo "Press Ctrl-C within 5 seconds to abort."
	@sleep 5
	hf repos create $(HF_REPO) --type dataset --private --exist-ok
	hf repos settings $(HF_REPO) --type dataset --private
	hf upload $(HF_REPO) release/hf_dataset . --repo-type=dataset --private \
	  --commit-message "SMS critical-fact preservation v0.2"
	@echo
	@echo "Done, PRIVATE: https://huggingface.co/datasets/$(HF_REPO)"
	@echo "Verify:        make hf-status HF_REPO=$(HF_REPO)"
	@echo "Go public:     make hf-public HF_REPO=$(HF_REPO)"

hf-status:
	@if [ -z "$(HF_REPO)" ]; then echo "ERROR: set HF_REPO=user/name"; exit 1; fi
	@$(PY) release/hf_status.py "$(HF_REPO)"

hf-private:
	@if [ -z "$(HF_REPO)" ]; then echo "ERROR: set HF_REPO=user/name"; exit 1; fi
	hf repos settings $(HF_REPO) --type dataset --private
	@echo "Now private: https://huggingface.co/datasets/$(HF_REPO)"

# Irreversible in practice: once it is public, assume it has been copied.
hf-public:
	@if [ -z "$(HF_REPO)" ]; then echo "ERROR: set HF_REPO=user/name"; exit 1; fi
	@echo "This makes $(HF_REPO) PUBLIC and world-readable."
	@echo "Check first: the card's status block, release/LICENSES.md (CAP provenance and the"
	@echo "OpenAI/Gemma output terms), and that the reviewer's raw labels are not in the build."
	@echo "Press Ctrl-C within 10 seconds to abort."
	@sleep 10
	hf repos settings $(HF_REPO) --type dataset --public
	@echo "Now PUBLIC: https://huggingface.co/datasets/$(HF_REPO)"

# ---------------------------------------------------------------- online

online-warning:
	@echo "NOTE: this target calls models. Cached calls are free; anything new is not."
	@echo "      See docs/USAGE.md for what each backend needs."

data:
	$(PY) src/build_data.py

# Both sets: the plain run writes data/alerts.json (sw/en), `fr` writes data/alerts_fr.json.
alerts-data:
	$(PY) src/build_alerts.py
	$(PY) src/build_alerts.py fr

wordings: online-warning
	$(PY) src/gen_alts.py

gate: online-warning
	@echo "usage: $(PY) src/sem_gate.py data/alternatives.json data/alternatives_gpt-5.5-gated.json"
	$(PY) src/sem_gate.py data/alternatives.json data/alternatives_gpt-5.5-gated.json

solvers:
	$(PY) src/run.py solvers

llm: online-warning
	$(PY) src/run.py llm $(MODEL) $(B)

llm-open: online-warning
	$(PY) src/batch_open.py $(MODEL) $(B)
	$(PY) src/run.py llm $(MODEL) $(B)

alerts: online-warning
	$(PY) src/run_alerts.py solvers
	$(PY) src/run_alerts.py llm $(MODEL) $(B)

judge: online-warning
	$(PY) src/judge.py items
	$(PY) src/judge.py run
	$(PY) src/judge.py analyze

review-sheets:
	$(PY) src/make_review_sheets.py

# ---------------------------------------------------------------- housekeeping

clean:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	find . -name '.DS_Store' -delete
	find . -name '*.pyc' -delete

clean-outputs: clean
	rm -rf release/hf_dataset paper
