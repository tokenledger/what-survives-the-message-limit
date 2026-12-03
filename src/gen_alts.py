"""Step 2: an LLM proposes wording alternatives per unit per language (it phrases, never authors).
Step 3: each alternative is costed deterministically and verified against the unit's checks.
"""
import json, os, re, sys
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import llm, sms, check

ROOT = llm.ROOT
LANGS = {"en": "English", "sw": "Swahili", "lg": "Luganda"}
GEN_MODEL = os.environ.get("GEN_MODEL", "gpt-5.5")
OUT_NAME = "alternatives.json" if GEN_MODEL == "gpt-5.5" else f"alternatives_{GEN_MODEL}.json"

PROMPT = """You are helping write SMS health and farming advice for people in East Africa.
The content below is vetted. Do not add, remove or change any fact, number or condition.
Your only job is phrasing.

For EACH unit, write 4 alternative wordings in {lang}, ordered from most fluent/complete
sentence to most telegraphic (shortest). Every alternative must keep all facts of the unit.
Rules: write every number as digits (2, not "two"); keep units like ml, mg, kg, g, cm, %;
keep drug and product names recognisable; plain words a rural reader understands.
{extra}
Units:
{units}

Return only JSON: {{"<unit id>": ["alt1", "alt2", "alt3", "alt4"], ...}} with every unit id."""

EXTRA = {"en": "", "sw": "Use standard Swahili (Kiswahili sanifu) as used in Uganda/Kenya/Tanzania.",
         "lg": "Use standard Luganda orthography."}


ABBREV = """You are helping write SMS health and farming advice for people in East Africa.
The content below is vetted. Do not add, remove or change any fact, number or condition.

For EACH unit, write 2 extra-short SMS-style wordings in {lang}: as few characters as possible while
keeping every fact. Abbreviations common in SMS are allowed (L, ml, kg, 2x/day, <5y, wk, mo), digits
for all numbers, no full sentences needed, but a reader must still understand it. {extra}
Units:
{units}

Return only JSON: {{"<unit id>": ["short1", "short2"], ...}} with every unit id."""


def gen_abbrev(adv, lang):
    units = "\n".join(f'{u["id"]}: {u["text"]}' for u in adv["units"])
    prompt = ABBREV.format(lang=LANGS[lang], units=units, extra=EXTRA[lang])
    for attempt in range(3):
        out = llm.call(GEN_MODEL, prompt, tag=f"abbrev{attempt}" if attempt else "")
        try:
            d = parse_json(out)
            if all(u["id"] in d for u in adv["units"]):
                return d
        except Exception:
            pass
    return {}


def parse_json(txt):
    m = re.search(r"\{.*\}", txt, re.S)
    return json.loads(m.group(0))


def gen_one(adv, lang):
    units = "\n".join(f'{u["id"]}: {u["text"]}' for u in adv["units"])
    prompt = PROMPT.format(lang=LANGS[lang], units=units, extra=EXTRA[lang])
    for attempt in range(3):
        out = llm.call(GEN_MODEL, prompt, tag=f"alts{attempt}" if attempt else "")
        try:
            d = parse_json(out)
            if all(u["id"] in d for u in adv["units"]):
                return d
        except Exception:
            pass
    return {}  # unusable generation: every unit has no alternatives -> solver declares infeasible


def cost_alternatives(adv, lang, raw):
    """Expand raw wordings into costed variants. Avoidable Unicode is normalised (it carries no
    meaning); legitimate Unicode (Luganda ŋ) is kept, and an ASCII ng' variant is added as a
    separate, explicitly marked orthographic alternative."""
    out = {}
    for u in adv["units"]:
        alts, seen = [], set()
        raw_u = raw.get(u["id"], [])
        if not isinstance(raw_u, list):
            raw_u = []
        for i, t in enumerate(raw_u[:6]):
            t = " ".join(str(t).split())
            nc = sms.non_gsm_chars(t)
            variants = [(sms.normalize_avoidable(t), "normalized" if nc["avoidable"] else "orig")]
            if nc["legitimate"]:
                variants.append((sms.asciify_legitimate(sms.normalize_avoidable(t)), "ascii_ng"))
            for v, kind in variants:
                if v in seen:
                    continue
                seen.add(v)
                alts.append({"text": v, "rank": i, "kind": kind,
                             "gsm7": sms.is_gsm7(v),
                             "len_gsm": sms.gsm7_len(v) if sms.is_gsm7(v) else None,
                             "len_ucs": sms.ucs2_len(v),
                             "raw_avoidable": len(nc["avoidable"]),
                             "raw_legit": len(nc["legitimate"]),
                             "verified": check.unit_present(v, u, lang) and not check.alt_wrong_language(v, lang)})
        out[u["id"]] = alts
    return out


def main():
    advs = json.load(open(os.path.join(ROOT, "data", "advisories.json")))
    jobs = [(a, l) for a in advs for l in LANGS]
    if llm.MODELS[GEN_MODEL][0] == "batch":
        import modal_vllm
        with modal_vllm.app.run():
            while True:
                need = {}
                for j in jobs:
                    try:
                        gen_one(*j)
                    except llm.Missing as m:
                        need[m.prompt] = m.tag
                print("batch round:", len(need), flush=True)
                if not need:
                    break
                ps = list(need)
                for p, o in zip(ps, modal_vllm.generate.remote(llm.MODELS[GEN_MODEL][1], ps, 1500)):
                    llm.put(GEN_MODEL, p, o, need[p])
    with ThreadPoolExecutor(8) as ex:
        raws = list(ex.map(lambda j: gen_one(*j), jobs))
    res = {}
    for (a, l), raw in zip(jobs, raws):
        res.setdefault(a["id"], {})[l] = {"raw": raw, "alts": cost_alternatives(a, l, raw)}
    json.dump(res, open(os.path.join(ROOT, "data", OUT_NAME), "w"), ensure_ascii=False, indent=1)
    # verification report
    for l in LANGS:
        tot = ok = 0
        for a in advs:
            for u in a["units"]:
                if not u["checks"]:
                    continue
                for alt in res[a["id"]][l]["alts"][u["id"]] or [{"verified": False}]:
                    tot += 1; ok += alt["verified"]
        print(l, f"verified {ok}/{tot} = {ok/tot:.3f}")


def main_abbrev():
    """Variant: append 2 abbreviated wordings (ranks 4, 5) per unit to the GPT-5.5 alternatives."""
    advs = json.load(open(os.path.join(ROOT, "data", "advisories.json")))
    base = json.load(open(os.path.join(ROOT, "data", "alternatives.json")))
    jobs = [(a, l) for a in advs for l in LANGS]
    with ThreadPoolExecutor(8) as ex:
        abbr = list(ex.map(lambda j: gen_abbrev(*j), jobs))
    res = {}
    for (a, l), ab in zip(jobs, abbr):
        raw = {u["id"]: list(base[a["id"]][l]["raw"][u["id"]])[:4] + list(ab.get(u["id"], []))[:2]
               for u in a["units"]}
        res.setdefault(a["id"], {})[l] = {"raw": raw, "alts": cost_alternatives(a, l, raw)}
    json.dump(res, open(os.path.join(ROOT, "data", "alternatives_abbrev.json"), "w"), ensure_ascii=False, indent=1)
    for l in LANGS:
        v = [alt["verified"] for a in advs for u in a["units"] if u["checks"]
             for alt in res[a["id"]][l]["alts"][u["id"]] if alt["rank"] >= 4]
        print(l, f"abbrev verified {sum(v)}/{len(v)}")


if __name__ == "__main__":
    if os.environ.get("ABBREV"):
        main_abbrev()
    else:
        main()
