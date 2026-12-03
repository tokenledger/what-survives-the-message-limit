"""Encoding ablations at B=160, using the raw (un-normalised) GPT-5.5 wordings.

  normalised  : our pipeline (avoidable Unicode mapped to GSM-7 before costing)
  raw+aware   : no normalisation, but the solver knows the encoding rule (y is global)
  raw+naive   : no normalisation, solver counts characters against 160 and ignores encoding;
                we then measure what is actually sent
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import sms, check, solve

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
advs = json.load(open(os.path.join(ROOT, "data", "advisories.json")))
alts = json.load(open(os.path.join(ROOT, "data", "alternatives.json")))


def raw_alts(adv, lang, naive):
    out = {}
    for u in adv["units"]:
        lst = []
        for i, t in enumerate(alts[adv["id"]][lang]["raw"][u["id"]]):
            t = " ".join(str(t).split())
            g = sms.is_gsm7(t)
            lst.append({"text": t, "rank": i, "kind": "raw", "gsm7": True if naive else g,
                        "len_gsm": len(t) if naive else (sms.gsm7_len(t) if g else None),
                        "len_ucs": len(t) if naive else sms.ucs2_len(t),
                        "verified": check.unit_present(t, u, lang) and not check.alt_wrong_language(t, lang)})
        out[u["id"]] = lst
    return out


def run(B=160):
    res = {}
    for l in ["en", "sw", "lg"]:
        rows = {"normalised": [], "raw+aware": [], "raw+naive": []}
        for a in advs:
            r = solve.solve_exact(a, alts[a["id"]][l]["alts"], l, B)
            rows["normalised"].append(r)
            rows["raw+aware"].append(solve.solve_exact(a, raw_alts(a, l, False), l, B))
            # naive: pretend everything is GSM-7 and 1 char = 1 unit
            el = solve.eligible(a, raw_alts(a, l, True), l)
            best = solve._solve_case(a, el, "gsm7", B)
            t = solve.assemble(a, best[1]) if best else a["fallback"][l]
            rows["raw+naive"].append({"text": t, "feasible": bool(best), "fallback": not best})
        res[l] = {}
        for k, rs in rows.items():
            n = len(rs)
            res[l][k] = {
                "fallback": sum(r["fallback"] for r in rs) / n,
                "ucs2": sum(sms.encoding(r["text"]) == "ucs2" for r in rs) / n,
                "one_segment": sum(sms.cost(r["text"])["segments"] == 1 for r in rs) / n,
                "segments": sum(sms.cost(r["text"])["segments"] for r in rs) / n,
                "complete_in_1seg": sum(check.bundle_complete(sms.truncate_to_segment(r["text"]), a, l) and not r["fallback"]
                                        for r, a in zip(rs, advs)) / n,
            }
    return res


if __name__ == "__main__":
    res = run()
    json.dump(res, open(os.path.join(ROOT, "results", "ablation_encoding.json"), "w"), indent=1)
    for l, d in res.items():
        for k, v in d.items():
            print(l, f"{k:11s}", {kk: round(vv, 3) for kk, vv in v.items()})
