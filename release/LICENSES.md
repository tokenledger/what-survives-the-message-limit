# License audit (updated for v0.2, 2026-12-03; first written 2026-10-06)

Proposed dataset license: **CC BY 4.0** for author-written content and annotations, with the
per-component terms below carried through. This is an engineering audit, not legal advice.

Verification key: **[V]** checked on the source during this audit; **[V-proj]** taken from files
the project saved when it collected the data; **[U]** unverified.

| Component | Files | Terms that apply | Basis | Release status |
|---|---|---|---|---|
| 60 advisories (English facts, bundles, checks, fallback lines) | `advisories/` | Authors' own work → CC BY 4.0 (authors' choice) | Written by the authors as paraphrases of public WHO guidance (paper §3). Facts themselves are not copyrightable; the wording is the authors'. | OK. **Content caveat:** not clinically reviewed; some are outdated (the zinc regimen in H03/H04 was revised by WHO Dec 2024). Card must say "do not deploy". |
| Luganda/Swahili fallback lines | `advisories/` (`fallback`) | Authors' own → CC BY 4.0 | Not reviewed by native speakers (README caveat). | OK, with the caveat. |
| 974 CAP weather alerts (374 sw, 400 en, 200 fr; 50 feeds, 43 countries) | `alerts/` | Feed says "public domain"; authored by national met services | [V-proj] Of the 28 saved feed files in `data/hazards/raw/feeds/`, 27 declare `<copyright>public domain</copyright>` and `dz-meteo-en` declares nothing. By how the row was obtained: 727 alert-hub, 168 Wayback copies of the issuer's own feed, 79 direct from the issuer. Cross-referencing the two: 727 rest on the alert-hub feed's declaration, 217 on the issuing feed's own, 18 (Algeria) on no declaration at all, and 12 (Mali 10, Congo 2) on feeds that were never saved. Per-service terms not checked for any feed [U]. | **Your call.** The published dataset states this per row as `license_basis`, so a user can filter; `source`, `url` and `country` are kept throughout. Still open: whether to ship the 30 rows with no supported claim. |
| Wording banks, GPT models (gpt-5.5, gpt-6.1-sol, union banks) | `wordings/` | OpenAI Terms of Use (Codex through a ChatGPT account) | [V, search snippet; openai.com page returned 403] The user owns Output and OpenAI assigns its rights; prohibited use: "use Output to develop models that compete with OpenAI". | Redistribution OK. **Card note:** the no-competing-models restriction binds the account holder; downstream training users should check the terms themselves. |
| System outputs, GPT-5.5 / 5.6-luna / 6-luna / 6-sol / 6.1-sol / 6-astra | `outputs/` | Same OpenAI terms | as above | OK, with the same note. |
| Outputs/wordings, Qwen3.5-4B, Qwen3.5-9B | `outputs/`, `wordings/` (qwen3.5-4b) | Apache-2.0 (model) | [V] HF API `cardData.license = apache-2.0` for both | OK. Apache-2.0 does not restrict outputs. |
| Outputs, Gemma 3 4B | `outputs/` | Gemma Terms of Use | [V] HF API `license: gemma`. [V] ai.google.dev/gemma/terms: "Google claims no rights in Outputs you generate"; outputs are not Model Derivatives, **but** a model trained on Gemma outputs (distillation / synthetic data) *is* a Model Derivative. | Redistribution OK. **Card note:** training on these rows brings the Gemma terms (including the Prohibited Use Policy) to the trained model. |
| Outputs, Gemma 4 E2B, Sunflower-Gemma4-E2B (± system prompt) | `outputs/` | Apache-2.0 | [V] HF API `license: apache-2.0`, `license_link` = gemma_4_license | OK. |
| Outputs/wordings, Sunflower 9B (Sunflower-Qwen3.5-9B) | `outputs/`, `wordings/` | Apache-2.0 | [V] HF API `license: apache-2.0` | OK. |
| Author audit labels (83 rows) | `author_audit/` | Authors' own → CC BY 4.0 | Labelled by non-native authors | OK. Card must say they are **provisional and not gold**. |
| Scorer (`scorer/sms.py`, `scorer/check.py`), `evaluate.py` | | MIT | Authors' code; MIT chosen for the whole code repository | Resolved. |
| Adjudicated Swahili verdicts (398 rows) | `human_labels/adjudicated_sw.jsonl` | Authors' own → CC BY 4.0 | The published verdicts are the authors' adjudication calls, not the reviewer's labels. The reviewer's own per-fact verdicts, wrong-word notes, comments and naturalness ratings are withheld; `review_protocol/build_adjudicated.py` records the derivation. | OK. **Card note:** one reviewer, Swahili only, 120 messages at one budget. |
| Reviewer's raw labels (withheld) | not released | To be set in a reviewer release agreement | One paid contractor's work; the engagement did not include a publication grant | **Blocker for v1.0:** get a release grant (CC BY 4.0 + consent to publish pseudonymised labels) before publishing raw labels. |

Not included in the Hugging Face dataset: LLM judge verdicts (`results/judge_*`), the blinded
review workbooks, the reviewer's raw returns, and the blinding key `results/annotation_key.json`.
The judge verdicts and the blinding key do ship in the **code** repository under `results/`, where
they are the paper's provenance; the reviewer's raw returns ship nowhere. The full scraped hazard corpus (4,115 records)
and the travel-advisory corpus are also left out (different terms; not used for the paper's numbers).

## Blockers / open items before a public release

1. ~~**Anonymity.**~~ Resolved: the paper is accepted and camera-ready under the author's name, so a
   named public HF repo no longer de-anonymises anything.
2. ~~**Code license.**~~ Resolved: MIT, see `LICENSE` at the repository root.
3. **CAP provenance.** Still your decision. Findings that bear on it, from the saved feed files:
   - The 168 Wayback-sourced rows come from feeds that **themselves** declare
     `<copyright>public domain</copyright>`, so their claim does not depend on alert-hub's label or
     on anything the Internet Archive adds. That weakens the original reason for dropping them, and
     dropping them would cost 38% of the French set and 23% of the English.
   - **Algeria (`dz-meteo-en`), 18 rows** — the one saved feed with no `<copyright>` element at all.
     These carry the same blanket "public domain" string as every other row, on no declaration.
   - **Mali (`ml-meteo-fr`, 10) and Congo (`cg-anac-fr`, 2)** — feeds never saved, so nothing was
     ever checked.
   - Per-service terms remain unchecked for every feed, including TMA Tanzania (414 rows). That is a
     blanket [U] and is not specific to the Wayback rows.
   The published dataset labels each row's basis so a user can filter. What to do about the 30 rows
   with no supported claim, and whether a feed's own "public domain" tag is a grant you want to rely
   on, are legal judgements this audit does not make.
4. **Content warning.** Not clinically reviewed; outdated in places. State "do not deploy" on the card.
5. **Reviewer consent** for v1.0 labels (release grant, pseudonymous IDs, payment terms). v0.2
   sidesteps this by publishing only the authors' adjudicated verdicts; raw labels still need a grant.
6. **Model-terms notes** (OpenAI competing-models clause, Gemma 3 derivative clause) on the card.
   They do not block release.
