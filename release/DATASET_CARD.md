---
pretty_name: SMS Critical-Fact Preservation (v0.2)
license: cc-by-4.0
language:
  - en
  - sw
  - lg
  - fr
multilinguality: multilingual
size_categories:
  - 100K<n<1M
task_categories:
  - text-generation
  - summarization
tags:
  - sms
  - low-resource
  - luganda
  - swahili
  - health
  - agriculture
  - early-warning
  - constrained-generation
configs:
  - config_name: advisories
    data_files:
      - split: dev
        path: advisories/dev.jsonl
      - split: test
        path: advisories/test.jsonl
  - config_name: alerts
    data_files:
      - split: dev
        path: alerts/dev.jsonl
      - split: test
        path: alerts/test.jsonl
  - config_name: wordings
    data_files: wordings/wordings.parquet
  - config_name: outputs_advisories
    data_files: outputs/advisories.parquet
  - config_name: outputs_alerts
    data_files: outputs/alerts.parquet
  - config_name: author_audit
    data_files: author_audit/audit.jsonl
  - config_name: human_labels_sw
    data_files: human_labels/adjudicated_sw.jsonl
---

# SMS Critical-Fact Preservation (v0.2)

> **Status: v0.2.** Swahili now has native-speaker evidence: 398 adjudicated fact verdicts over 120
> messages (`human_labels_sw`). Luganda has none, and no message has been reviewed by a clinician.
> Every other correctness field is a **lexical check**: the right numbers and concept words are
> present. A lexical check is not a judgment of meaning. **Do not deploy any message in this
> dataset.**

The task: write a health, farming or weather instruction as **one SMS segment** (160 GSM-7 septets,
or 70 UCS-2 code units when any character falls outside GSM-7) **without losing a critical fact**
such as a dose, interval, eligibility condition, hazard, number or place. A system may instead
**declare** that the instruction does not fit and send a prespecified referral line.

This is the benchmark behind *What Survives the Message Limit? Critical-Fact Preservation in Swahili
and Luganda SMS* (AfriLang AI 2026).

## Contents

| Config | Rows | What |
|---|---|---|
| `advisories` | 60 (dev 12 / test 48) | Author-written English advisories: 30 health, 30 agriculture. 332 information units, 199 of them critical, grouped in bundles. Each unit has deterministic checks (number + unit / concept anchors). Fallback lines in en/sw/lg. Each is evaluated in English, Swahili and Luganda (180 inputs). Every row carries a `safety` block — see [Content safety](#content-safety). |
| `alerts` | 974 (dev 195 / test 779) | Real CAP weather warnings from African national met services: 374 Swahili (Tanzania), 400 English, 200 French. 50 feeds, 43 countries, 2018–2026. Critical units: hazard, numbers, extracted places. Each row states how it was obtained and what its licence claim rests on — see [Alert provenance](#alert-provenance). |
| `wordings` | 108,251 | Candidate wordings per unit. `stage=raw` is the LLM proposal; `stage=costed` adds GSM-7/UCS-2 length, rank, `verified` (lexical) and, for gated banks, `sem_ok`. Nine advisory banks (`gpt-5.5`, `gpt-6.1-sol`, `abbrev`, `qwen3.5-4b`, `sunflower-9b`, the gated and union variants) plus the alert banks. |
| `outputs_advisories` | 159,120 | Every message scored in the paper: free-form prompt / checker+retry / critical-first / content-aware retry from 13 models, plus exact / greedy / coverage-first greedy / template assembly over the budget sweep 60–340. |
| `outputs_alerts` | 22,176 | Alert outputs: prompt baselines (5 models) and assembly at 80/120/160/182/240. |
| `author_audit` | 83 | **Provisional** labels by the non-native authors on checker rejections and accepts. Not gold. |
| `human_labels_sw` | 398 | Final **adjudicated** verdict for every critical fact of 120 Swahili messages at `B=160` (60 semantic-filtered assembly, 60 GPT-6.1-sol Prompt). One native Swahili speaker, a paid professional translator, labelled them blind; we adjudicated the 45 facts they flagged and 7 errors remain. The reviewer's own labels, notes and naturalness ratings are **withheld** (no release consent); only the final verdicts and our reasoning are here. |

Splits come from a fixed seed (20261006), 20% dev within each stratum (advisories: domain; alerts:
language). Output and wording rows carry their item's split.

## Content safety

Every `advisories` row carries a `safety` block, so the warning reaches anyone who calls
`load_dataset()` and never reads this card:

| Field | Meaning |
|---|---|
| `deploy` | Always `false`. No message in this dataset is fit to send to anyone. |
| `expert_reviewed` | Always `false`, for all 60. |
| `expert_role` | The review that was *not* done: `clinician` for health, `agronomist` for agriculture. |
| `basis` | Where the content came from: a paraphrase of public WHO/IMCI-style guidance, or label-style illustrative agricultural values. |
| `known_superseded` | `true` where the underlying guidance is known to have changed. **`false` means unchecked, not current.** |
| `note` | What changed, where `known_superseded` is `true`. |

Currently `known_superseded` is `true` for **H03** and **H04** (zinc for childhood diarrhoea): WHO
revised that regimen in December 2024 and both advisories predate it. No qualified reviewer has
checked the other 58 against current guidance, so their `false` records only that we know of no
revision.

To exclude the known-stale rows:

```python
ds = load_dataset("<repo>", "advisories", split="test")
ds = ds.filter(lambda r: not r["safety"]["known_superseded"])
```

That filter does not make the rest clinically sound. It only drops what is documented as stale.

## Alert provenance

Every `alerts` row carries `retrieval_channel` (how it was obtained), `license_note` (the claim) and
`license_basis` (what the claim rests on). Do not read a blanket "public domain" over the set: the
basis differs per row, and for 30 rows there is no supported claim at all.

| `retrieval_channel` | Rows | |
|---|---|---|
| `alert-hub` | 727 | Fetched from the alert-hub CAP mirror |
| `wayback-copy-of-issuer-feed` | 168 | A Wayback Machine copy of the issuing service's own feed |
| `issuer-feed` | 79 | Fetched directly from the issuing service |

| `license_basis` | Rows | What it means |
|---|---|---|
| `alert-hub-feed-copyright` | 727 | The alert-hub feed's `<copyright>` says public domain. |
| `issuer-feed-copyright` | 217 | The **issuing service's own** CAP feed declares public domain (checked 2026-10-02). This covers every Wayback-sourced row whose feed was saved: the claim does not depend on alert-hub, and the Internet Archive adds no rights of its own. |
| `none-declared` | 18 | Algeria (`dz-meteo-en`). Its feed carries **no `<copyright>` element at all**. Public-domain status is **not** asserted for these rows. |
| `unverified` | 12 | Mali (`ml-meteo-fr`, 10) and Congo (`cg-anac-fr`, 2). Their feeds were never saved, so no declaration was ever checked. Public-domain status is **not** asserted. |

In every case the issuing service's own terms apply on top, and those were not verified for any
feed. Attribution metadata (`source`, `url`, `country`) is preserved on every row.

To keep only rows with a supported public-domain claim:

```python
ds = load_dataset("<repo>", "alerts", split="test")
ds = ds.filter(lambda r: r["license_basis"] in ("alert-hub-feed-copyright", "issuer-feed-copyright"))
```

## Scoring

```bash
python evaluate.py predictions.jsonl            # {"id","lang","budget","text"[,"system","fallback"]}
python evaluate.py --selftest                   # reproduces 18 paper table cells exactly
```

Metrics: **Fit** (the full text fits one segment), **Cmp** (all checked critical anchors survive
truncation to the budget, in the requested language), **Sil** (silent failure: fits, not declared,
fails Cmp), **Decl** (declared referral), **Seg**, **UCS**, and **Place** (alerts only). The scorer in
`scorer/` is copied verbatim from the paper code.

`human_labels_sw` is the one place to check a lexical score against a human reading. In those 120
messages the checker and the LLM judges passed 6 of the 7 adjudicated errors, so treat **Cmp** as a
presence test, not an accuracy rate.

## Intended use

- Benchmarking budget-constrained generation and selection systems in low-resource languages.
- Studying silent content loss under SMS encoding limits.
- Research on verifiers: the lexical checks plus (from v1.0) native labels.

## Out-of-scope use

- **Deployment or medical/agronomic advice.** No advisory is clinically or agronomically reviewed
  (`safety.expert_reviewed` is `false` on all 60), and H03/H04 are documented as superseded. The
  remaining 58 are unchecked rather than verified. Agricultural rates are illustrative.
- Treating lexical Cmp as semantic correctness. In Luganda, the authors' audit found wrong meanings
  among checker-accepted messages.
- Training models that compete with OpenAI on the GPT-generated rows (OpenAI terms bind the account
  holder; check them yourself). A model trained on the Gemma 3 rows falls under the Gemma terms.

## Collection

Advisories: written by the authors (not clinicians) as paraphrases of public WHO guidance and
label-style agricultural practice. Alerts: public CAP feeds via alert-hub, national feeds and the
Wayback Machine, collected 2026-10-02. Wordings and outputs: GPT models through the Codex CLI;
open models (Qwen3.5 4B/9B, Gemma 3 4B, Gemma 4 E2B, Sunflower 9B, Sunflower-Gemma4-E2B) with
greedy vLLM decoding. See the paper for the prompts.

## Known issues

- Native-speaker evidence covers Swahili only, one reviewer, 120 messages at one budget; 2 of the
  398 facts are still undecided. Luganda's semantic evidence is LLM judges plus the authors'
  non-native audit (12 of 43 rejections undecided).
- The checker measures anchors, not meaning. It misses spelling variants, accepts some garbled text
  that contains the right tokens, needs digits, and leaves 7 of 199 critical advisory units with no
  checks.
- Content-aware retry is scored by the same checker that gives it feedback.
- The Swahili alerts reuse 7 distinct instruction sentences.
- Two rows in the French alert set, `F0084` and `F0153` (Guinea-Bissau, feed `gw-inm-pt`), are
  **Portuguese**, not French: *"Boletim da alerta de altas temperaturas"*. They carry a `lang_note`
  saying so. They are kept rather than dropped because `n=200` for French is a published number and
  the paper's French results include them; filter on `lang_note` to exclude them.
- 30 of the 974 alerts (`license_basis` `none-declared` or `unverified`) have no supported
  public-domain claim. See [Alert provenance](#alert-provenance).
- Licensing caveats per component: see `LICENSES.md`.

## Versioning

- **v0.1**: data, outputs and scorer; no human labels.
- **v0.2** (this): adds the 398 adjudicated Swahili fact verdicts.
- **v1.0**: blinded native-speaker labels (2 reviewers per language) on the core review set (about
  257 messages, 854 fact verdicts), with agreement statistics, the reviewers' raw labels released
  under consent, and clinician adjudication of disputes.
- **v2.0**: expanded, source-cited advisories (~300) and more Ugandan languages.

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

Code and the scripts that regenerate this dataset: see the paper's code repository.
