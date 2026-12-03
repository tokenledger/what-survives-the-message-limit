"""Run the main methods on the real CAP alert set (data/alerts.json), in each alert's source language.

usage:
  python src/run_alerts.py gen                 # GPT-5.5 wordings via Codex -> data/alerts_alternatives.json
  python src/run_alerts.py solvers             # exact / greedy / template at SWEEP budgets
  python src/run_alerts.py llm MODEL [B ...]   # free-form prompt baseline (Codex models)
  python src/run_alerts.py batch MODEL [B ...] # free-form prompt baseline (Modal batch models)
Results: results/alerts_*.jsonl (same record format as the main set).
"""
import json, os, re, sys
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import llm, sms, check, solve, baselines, gen_alts, build_alerts

ROOT = llm.ROOT
SET = os.environ.get("ALERT_SET", "")  # "" = sw/en set, "fr" = French set
ALERTS = os.path.join(ROOT, "data", f"alerts{'_' + SET if SET else ''}.json")
ALTS = os.path.join(ROOT, "data", f"alerts{'_' + SET if SET else ''}_alternatives.json")
PFX = f"alerts_{SET}_" if SET else "alerts_"
OUT = os.path.join(ROOT, "results")
BUDGETS = [80, 120, 160, 182, 240]
LNAME = {"sw": "Swahili", "en": "English", "fr": "French"}
FR_LEGIT = {"ç": "c", "â": "a", "ê": "e", "î": "i", "ô": "o", "û": "u", "ë": "e", "ï": "i", "œ": "oe",
            "Ç": "C", "Â": "A", "Ê": "E", "Î": "I", "Ô": "O", "Û": "U", "É": "E", "À": "A", "È": "E"}

GEN_PROMPT = """You are helping send official weather warnings as SMS. The content below is from a national
meteorological service and is authoritative. Do not add, remove or change any fact, number, place or
warning level. Your only job is phrasing.

For EACH unit, write 4 alternative wordings in {lang}, ordered from most fluent to most telegraphic
(shortest). Every alternative must keep all facts of the unit: keep every place name exactly as
spelled, keep every number as digits, keep the warning level word. Unit u1 states magnitudes: do
not repeat the list of areas in it (areas are unit u2).

Units:
{units}

Return only JSON: {{"<unit id>": ["alt1", "alt2", "alt3", "alt4"], ...}} with every unit id."""


def load():
    return json.load(open(ALERTS))


def unit_ok(text, u, lang):
    return build_alerts.check_alert_unit(text, u, lang) and not check.alt_wrong_language(text, lang)


def complete(text, a, lang):
    return all(build_alerts.check_alert_unit(text, u, lang) for u in a["units"] if u["critical"])


def gen_one(a):
    lang = a["lang_src"]
    units = "\n".join(f'{u["id"]}: {u["text"]}' for u in a["units"])
    prompt = GEN_PROMPT.format(lang=LNAME[lang], units=units)
    for attempt in range(3):
        out = llm.call("gpt-5.5", prompt, tag=f"alerts{attempt}" if attempt else "")
        try:
            d = gen_alts.parse_json(out)
            if all(u["id"] in d for u in a["units"]):
                return d
        except Exception:
            pass
    return {}


def cost_alts(a, raw):
    lang = a["lang_src"]
    out = {}
    for u in a["units"]:
        alts, seen = [], set()
        for i, t in enumerate((raw.get(u["id"]) or [])[:4]):
            t = " ".join(str(t).split())
            if lang == "fr":
                # French accents outside GSM-7 are orthography (like Luganda ng): keep them, and add an
                # explicitly marked unaccented variant; other avoidable characters are normalised.
                t = "".join(ch if ch in FR_LEGIT else sms.AVOIDABLE_MAP.get(ch, ch) for ch in t)
                variants = [(t, "orig")]
                if any(ch in FR_LEGIT and not sms.is_gsm7(ch) for ch in t):
                    variants.append(("".join(FR_LEGIT.get(ch, ch) if not sms.is_gsm7(ch) else ch for ch in t), "ascii_fr"))
            else:
                variants = [(sms.normalize_avoidable(t), "orig")]
            for v, kind in variants:
                if v in seen:
                    continue
                seen.add(v)
                g = sms.is_gsm7(v)
                alts.append({"text": v, "rank": i, "kind": kind, "gsm7": g,
                             "len_gsm": sms.gsm7_len(v) if g else None, "len_ucs": sms.ucs2_len(v),
                             "verified": unit_ok(v, u, lang)})
        out[u["id"]] = alts
    return out


def do_gen():
    alerts = load()
    with ThreadPoolExecutor(8) as ex:
        raws = list(ex.map(gen_one, alerts))
    res = {a["id"]: {"raw": r, "alts": cost_alts(a, r)} for a, r in zip(alerts, raws)}
    json.dump(res, open(ALTS, "w"), ensure_ascii=False, indent=1)
    for lang in sorted({a["lang_src"] for a in alerts}):
        v = [alt["verified"] for a in alerts if a["lang_src"] == lang for u in a["units"] if u["checks"]
             for alt in res[a["id"]]["alts"][u["id"]]]
        print(lang, f"verified {sum(v)}/{len(v)}")


def score(a, B, text, extra):
    lang = a["lang_src"]
    c = sms.cost(text) if text else {"encoding": "gsm7", "units": 0, "segments": 0}
    nc = sms.non_gsm_chars(text)
    delivered = truncate(text, B)
    wrong = check.wrong_language(text, lang)
    crit = [u for u in a["units"] if u["critical"]]
    r = {"adv": a["id"], "domain": "weather", "lang": lang, "B": B, "text": text,
         "enc": c["encoding"], "units": c["units"], "segments": c["segments"],
         "fits": bool(text) and sms.fits(text, B, sms.ucs_budget_for(B)),
         "n_avoidable": len(nc["avoidable"]), "n_legit": len(nc["legitimate"]), "n_other": len(nc["other"]),
         "complete_full": complete(text, a, lang) and not wrong,
         "complete_delivered": complete(delivered, a, lang) and not wrong,
         "crit_recall_delivered": sum(build_alerts.check_alert_unit(delivered, u, lang) for u in crit) / len(crit),
         "places_recall": place_recall(delivered, a),
         "wrong_lang": wrong, "opt_cov_delivered": 0.0, "unsupported_nums": []}
    r.update(extra)
    return r


def place_recall(text, a):
    ps = [c[1:] for u in a["units"] if u["id"] == "u2" for c in u["checks"]]
    return sum(p.lower() in text.lower() for p in ps) / len(ps) if ps else 1.0


def truncate(text, B):
    enc = sms.encoding(text)
    cap = B if enc == "gsm7" else sms.ucs_budget_for(B)
    out, n = [], 0
    for ch in text:
        k = sms.length_in(ch, enc)
        if n + k > cap:
            break
        out.append(ch); n += k
    return "".join(out)


def do_solvers():
    solve.BUNDLE_CHECK = complete  # send-time re-check uses the alert checker
    alerts = load()
    alts = json.load(open(ALTS))
    recs = []
    for B in BUDGETS:
        for a in alerts:
            lang = a["lang_src"]
            al = alts[a["id"]]["alts"] or {u["id"]: [] for u in a["units"]}
            al = {u["id"]: al.get(u["id"], []) for u in a["units"]}
            a2 = dict(a); a2["fallback"] = {lang: a["fallback"][lang]}
            for name, fn in (("exact", solve.solve_exact), ("greedy", solve.solve_greedy), ("template", solve.template)):
                res = fn(a2, al, lang, B)
                recs.append(score(a, B, res["text"], {"method": name, "model": "-", "feasible": res["feasible"],
                                                       "fallback": res["fallback"], "reason": res.get("reason"),
                                                       "llm_calls": 0}))
    with open(os.path.join(OUT, PFX + "solvers.jsonl"), "w") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("solver records", len(recs))


def prompt_for(a, B):
    lang = a["lang_src"]
    a2 = dict(a)
    p = baselines.make_prompt(a2, "en", B)  # builds facts from units; fix the language name below
    return p.replace("in English for a person in Uganda", f"in {LNAME[lang]} for a person in "
                     f"{a.get('country') or 'East Africa'}")


def do_llm(model, budgets, batch=False):
    alerts = load()
    jobs = [(a, B) for B in budgets for a in alerts]
    if batch:
        import modal_vllm
        need = {}
        for a, B in jobs:
            try:
                llm.call(model, prompt_for(a, B))
            except llm.Missing as m:
                need[m.prompt] = m.tag
        if need:
            with modal_vllm.app.run():
                ps = list(need)
                for p, o in zip(ps, modal_vllm.generate.remote(llm.MODELS[model][1], ps)):
                    llm.put(model, p, o, need[p])

    def one(job):
        a, B = job
        t = baselines.clean(llm.call(model, prompt_for(a, B)))
        return score(a, B, t, {"method": "prompt", "model": model, "llm_calls": 1})

    with ThreadPoolExecutor(8) as ex, open(os.path.join(OUT, f"{PFX}llm_{model}.jsonl"), "w") as f:
        for i, r in enumerate(ex.map(one, jobs)):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            if (i + 1) % 100 == 0:
                print(model, i + 1, "/", len(jobs), flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "gen":
        do_gen()
    elif cmd == "solvers":
        do_solvers()
    elif cmd in ("llm", "batch"):
        do_llm(sys.argv[2], [int(b) for b in sys.argv[3:]] or [160], batch=(cmd == "batch"))
