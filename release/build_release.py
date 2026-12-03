"""Build the local Hugging Face dataset folder (v0.2, adjudicated Swahili verdicts included).

Reads the project's data/, results/ and review_protocol/labels/ (read-only) and writes
release/hf_dataset/. Nothing is uploaded; `make hf-push HF_REPO=...` does that.
Rerun after any change in data/ or results/:

    python release/build_release.py        # or: make dataset
"""
import glob, hashlib, json, os, random, shutil, sys
from collections import Counter

import pandas as pd

import metadata   # release-layer annotations; data/ and src/ stay untouched

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)          # repo root: release/ sits one level down
OUT = os.path.join(HERE, "hf_dataset")
SEED = 20261006
DEV_FRAC = 0.2
VERSION = "0.2.0"


def jl(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def split_ids(items, strat):
    """Stratified dev/test split: within each stratum, shuffle with SEED and take round(20%) as dev."""
    by = {}
    for it in items:
        by.setdefault(strat(it), []).append(it["id"])
    dev = set()
    for k in sorted(by):
        ids = sorted(by[k])
        random.Random(f"{SEED}:{k}").shuffle(ids)
        dev.update(ids[:round(len(ids) * DEV_FRAC)])
    return {it["id"]: ("dev" if it["id"] in dev else "test") for it in items}


def main():
    if os.path.exists(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    advs = json.load(open(os.path.join(ROOT, "data", "advisories.json")))
    alerts = json.load(open(os.path.join(ROOT, "data", "alerts.json"))) + \
        json.load(open(os.path.join(ROOT, "data", "alerts_fr.json")))
    split = split_ids(advs, lambda a: a["domain"])
    split.update(split_ids(alerts, lambda a: a["lang_src"]))

    # 1. advisories: one row per advisory (English source units; fallback lines per language)
    for s in ("dev", "test"):
        jl(os.path.join(OUT, "advisories", f"{s}.jsonl"),
           [{"id": a["id"], "domain": a["domain"], "title": a["title"], "source_lang": "en",
             "target_langs": ["en", "sw", "lg"], "units": a["units"], "fallback": a["fallback"],
             # content-safety metadata travels with the row; the card alone is not enough
             "safety": metadata.safety(a["id"], a["domain"]), "split": s}
            for a in advs if split[a["id"]] == s])

    # 2. alerts: one row per CAP alert, in its source language
    for s in ("dev", "test"):
        jl(os.path.join(OUT, "alerts", f"{s}.jsonl"),
           [{"id": a["id"], "lang": a["lang_src"], "country": a["country"], "date": a["date"],
             # license_note is the string the source data carries, verbatim; the fields after it
             # say how the row was obtained and what its claim actually rests on
             "source": a["source"], "url": a["url"], "license_note": a["license"],
             "license_basis": metadata.license_basis(a["source"]),
             "license_detail": metadata.license_detail(a["source"]),
             "retrieval_channel": metadata.channel(a["source"]),
             "lang_note": metadata.lang_note(a["source"], a["lang_src"]), "title": a["title"],
             "units": a["units"], "fallback": a["fallback"], "split": s}
            for a in alerts if split[a["id"]] == s])

    # 3. wording banks (costed alternatives per unit; raw candidates where kept)
    rows = []
    for f in sorted(glob.glob(os.path.join(ROOT, "data", "alternatives*.json"))):
        bank = os.path.basename(f)[len("alternatives"):-5].lstrip("_") or "gpt-5.5"
        for aid, by_lang in json.load(open(f)).items():
            for lang, d in by_lang.items():
                for uid, cands in (d.get("raw") or {}).items():
                    for i, t in enumerate(cands):
                        rows.append({"item_id": aid, "set": "advisories", "lang": lang, "bank": bank, "unit_id": uid,
                                     "stage": "raw", "rank": i, "text": t, "split": split[aid]})
                for uid, cands in (d.get("alts") or {}).items():
                    for c in cands:
                        rows.append({"item_id": aid, "set": "advisories", "lang": lang, "bank": bank, "unit_id": uid,
                                     "stage": "costed", "split": split[aid], **c})
    for f, setname in (("alerts_alternatives.json", "alerts"), ("alerts_fr_alternatives.json", "alerts")):
        for aid, d in json.load(open(os.path.join(ROOT, "data", f))).items():
            lang = next(a["lang_src"] for a in alerts if a["id"] == aid) if aid in split else None
            for uid, cands in (d.get("raw") or {}).items():
                for i, t in enumerate(cands):
                    rows.append({"item_id": aid, "set": setname, "lang": lang, "bank": "gpt-5.5", "unit_id": uid,
                                 "stage": "raw", "rank": i, "text": t, "split": split.get(aid)})
            for uid, cands in (d.get("alts") or {}).items():
                for c in cands:
                    rows.append({"item_id": aid, "set": setname, "lang": lang, "bank": "gpt-5.5", "unit_id": uid,
                                 "stage": "costed", "split": split.get(aid), **c})
    wd = pd.DataFrame(rows)
    os.makedirs(os.path.join(OUT, "wordings"), exist_ok=True)
    wd.to_parquet(os.path.join(OUT, "wordings", "wordings.parquet"), index=False)

    # 4. system outputs (all methods, budgets and models in results/*.jsonl that score messages)
    out_rows = []
    for f in sorted(glob.glob(os.path.join(ROOT, "results", "*.jsonl"))):
        name = os.path.basename(f)[:-6]
        if name.startswith("judge_"):  # judge verdicts, not messages
            continue
        setname = "alerts" if name.startswith("alerts_") else "advisories"
        for line in open(f):
            r = json.loads(line)
            model = r.get("model", "-")
            bank = model[5:] if model.startswith("alts:") else ("gpt-5.5" if model == "-" else None)
            rec = {"output_id": hashlib.sha1(json.dumps([name, r["method"], model, r["adv"], r["lang"], r["B"]])
                                             .encode()).hexdigest()[:16],
                   "set": setname, "source_file": name + ".jsonl", "item_id": r["adv"], "lang": r["lang"],
                   "budget": r["B"], "method": r["method"],
                   "writer_model": None if bank else model, "wording_bank": bank,
                   "text": r["text"], "declared_fallback": bool(r.get("fallback")),
                   "llm_calls": r.get("llm_calls"), "split": split[r["adv"]],
                   # scores as stored by the original run (before analyze.py's wrong-language adjustment)
                   "orig_fits": r.get("fits"), "orig_complete_delivered": r.get("complete_delivered"),
                   "orig_complete_full": r.get("complete_full"), "orig_segments": r.get("segments"),
                   "orig_encoding": r.get("enc")}
            out_rows.append(rec)
    od = pd.DataFrame(out_rows)
    dup = od.duplicated(["output_id"]).sum()
    os.makedirs(os.path.join(OUT, "outputs"), exist_ok=True)
    for s in ("advisories", "alerts"):
        od[od["set"] == s].to_parquet(os.path.join(OUT, "outputs", f"{s}.parquet"), index=False)

    # 5. provisional author audit labels (non-native; NOT gold)
    aud = []
    for f in ("audit_negatives.json", "audit_positives.json"):
        for x in json.load(open(os.path.join(ROOT, "results", f))):
            aud.append({"stratum": f[6:-5], "split": split[x["adv"]], **x})
    jl(os.path.join(OUT, "author_audit", "audit.jsonl"), aud)

    # 6. native Swahili review: adjudicated final verdicts only (the reviewer's raw labels,
    #    comments and naturalness ratings are withheld -- see review_protocol/build_adjudicated.py)
    adjudicated = os.path.join(ROOT, "review_protocol", "labels", "adjudicated_sw.jsonl")
    n_adjudicated = 0
    if os.path.exists(adjudicated):
        os.makedirs(os.path.join(OUT, "human_labels"), exist_ok=True)
        shutil.copy(adjudicated, os.path.join(OUT, "human_labels", "adjudicated_sw.jsonl"))
        n_adjudicated = sum(1 for _ in open(adjudicated))

    schema = {
        "description": "Native-speaker fact-level labels. v0.2 ships adjudicated_sw.jsonl: the final "
                       "adjudicated verdict for each of 398 critical facts in 120 Swahili messages at "
                       "B=160. The reviewer's own per-fact labels, wrong-word notes, comments and "
                       "naturalness ratings are withheld (one paid contractor's work, no release "
                       "consent). fact_labels/message_labels below stay empty until v1.0.",
        "adjudicated_sw": {
            "review_row": "int, stable id within the 398-fact review set",
            "message_id": "string, blinded id the reviewer saw; maps to a system via results/annotation_key.json",
            "lang": "sw", "budget": "int, 160",
            "system": "exact-gated | gpt-6.1-sol",
            "item_id": "string, advisory id, joins advisories/*.jsonl",
            "fact_en": "string, English source fact as shown to the reviewer",
            "final_verdict": "correct|wrong|missing|unsure, after our adjudication",
            "adjudicated": "bool, true for the 45 facts the reviewer flagged",
            "adjudication_reason": "string, our reasoning; empty when not adjudicated"},
        "fact_labels": {
            "output_id": "string, joins outputs/*.parquet",
            "item_id": "string", "lang": "sw|lg", "unit_id": "string (critical unit)",
            "fact_en": "string, English source fact as shown to reviewer",
            "reviewer_id": "string, pseudonymous (R1, R2, ...)",
            "verdict": "correct|wrong|missing|unsure",
            "wrong_words": "string, free text, may be empty",
            "comment": "string, may be empty"},
        "message_labels": {
            "output_id": "string", "reviewer_id": "string",
            "naturalness": "int 1-5 (1 = not the language / unintelligible, 5 = natural)",
            "comment": "string"},
        "adjudication": {
            "output_id": "string", "unit_id": "string",
            "final_verdict": "correct|wrong|missing|unsure", "adjudicator": "native|clinician|agronomist",
            "note": "string"}}
    os.makedirs(os.path.join(OUT, "human_labels"), exist_ok=True)
    json.dump(schema, open(os.path.join(OUT, "human_labels", "schema.json"), "w"), indent=1)
    for n in ("fact_labels", "message_labels"):   # v1.0 placeholders; adjudicated_sw.jsonl is real
        open(os.path.join(OUT, "human_labels", f"{n}.jsonl"), "w").close()

    # 7. scorer (vendored verbatim) + evaluate.py
    os.makedirs(os.path.join(OUT, "scorer"), exist_ok=True)
    for f in ("sms.py", "check.py"):
        shutil.copy(os.path.join(ROOT, "src", f), os.path.join(OUT, "scorer", f))
    shutil.copy(os.path.join(HERE, "evaluate.py"), os.path.join(OUT, "evaluate.py"))
    shutil.copy(os.path.join(HERE, "metadata.py"), os.path.join(OUT, "scorer", "metadata.py"))
    for src_name, dst_name in (("DATASET_CARD.md", "README.md"), ("LICENSES.md", "LICENSES.md")):
        if os.path.exists(os.path.join(HERE, src_name)):
            shutil.copy(os.path.join(HERE, src_name), os.path.join(OUT, dst_name))

    stats = {
        "version": VERSION, "seed": SEED, "dev_frac": DEV_FRAC,
        "advisories": dict(Counter(f"{a['domain']}/{split[a['id']]}" for a in advs)),
        "advisory_units": sum(len(a["units"]) for a in advs),
        "advisory_critical_units": sum(u["critical"] for a in advs for u in a["units"]),
        "alerts": dict(Counter(f"{a['lang_src']}/{split[a['id']]}" for a in alerts)),
        "wordings": dict(Counter(f"{r['set']}/{r['stage']}" for r in rows)),
        "wording_banks": sorted(wd["bank"].unique().tolist()),
        "outputs": dict(Counter(f"{r['set']}/{r['method']}" for r in out_rows)),
        "outputs_total": len(out_rows), "duplicate_output_ids": int(dup),
        "writer_models": sorted({r["writer_model"] for r in out_rows if r["writer_model"]}),
        "author_audit": dict(Counter(f"{x['lang']}/{x['label']}" for x in aud)),
        "adjudicated_sw_facts": n_adjudicated,
        "advisories_expert_reviewed": sum(metadata.safety(a["id"], a["domain"])["expert_reviewed"]
                                          for a in advs),
        "advisories_known_superseded": sorted(
            a["id"] for a in advs if metadata.safety(a["id"], a["domain"])["known_superseded"]),
        "alerts_license_basis": dict(Counter(metadata.license_basis(a["source"]) for a in alerts)),
        "alerts_retrieval_channel": dict(Counter(metadata.channel(a["source"]) for a in alerts)),
        "alerts_with_lang_note": sorted(a["id"] for a in alerts
                                        if metadata.lang_note(a["source"], a["lang_src"])),
    }
    json.dump(stats, open(os.path.join(OUT, "stats.json"), "w"), indent=1)
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main()
