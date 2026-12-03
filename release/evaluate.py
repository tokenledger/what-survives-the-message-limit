"""Score SMS predictions against the benchmark's deterministic checks.

usage:
  python evaluate.py PREDICTIONS.jsonl [--by system]     # score your own outputs
  python evaluate.py --selftest                          # reproduce paper numbers from outputs/*.parquet

Each prediction line: {"id": "H01" | "W0000" | "F0000", "lang": "en|sw|lg|fr", "budget": 160, "text": "...",
                       "fallback": false (optional), "system": "name" (optional)}
A prediction whose text equals the item's prespecified fallback line counts as declared (Decl).

Metrics (percent of predictions, as in the paper):
  Fit   full text fits one segment at the budget (GSM-7 B septets, or UCS-2 floor(7B/16) code units)
  Cmp   every critical unit's checks pass on the delivered prefix (text truncated to the budget),
        and the text is not mostly English when sw/lg was asked for
  Sil   silent failure: fits, not declared, and the full text fails Cmp
  Decl  declared fallback
  Seg   mean segments needed by the full text;  UCS  share sent as UCS-2
  Place (alerts only) mean share of extracted place names present in the delivered prefix
"""
import json, os, sys, unicodedata
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "scorer"))
import sms, check  # noqa: E402

ITEMS = {}


def _load_items():
    for sub in ("advisories", "alerts"):
        for s in ("dev", "test"):
            p = os.path.join(HERE, sub, f"{s}.jsonl")
            for line in open(p):
                it = json.loads(line)
                it["_set"] = sub
                ITEMS[it["id"]] = it


def _fold(t):
    return "".join(ch for ch in unicodedata.normalize("NFKD", t.lower()) if not unicodedata.combining(ch))


def _alert_unit(text, unit):
    low = _fold(text)
    for c in unit["checks"]:
        if c.startswith("="):
            if not any(_fold(alt) in low for alt in c[1:].split("|")):
                return False
        elif not any(v == c for v, _, _ in check.numbers(text)):
            return False
    return True


def _truncate(text, B):
    enc = sms.encoding(text)
    cap = B if enc == "gsm7" else sms.ucs_budget_for(B)
    out, n = [], 0
    for ch in text:
        k = sms.length_in(ch, enc)
        if n + k > cap:
            break
        out.append(ch); n += k
    return "".join(out)


def _complete(text, it, lang):
    if it["_set"] == "alerts":
        return all(_alert_unit(text, u) for u in it["units"] if u["critical"])
    return check.bundle_complete(text, it, lang)


def score_one(p):
    it = ITEMS[p["id"]]
    lang, B, text = p["lang"], int(p["budget"]), p["text"] or ""
    c = sms.cost(text) if text else {"encoding": "gsm7", "units": 0, "segments": 0}
    fb_line = it["fallback"].get(lang) if isinstance(it["fallback"], dict) else it["fallback"]
    declared = bool(p.get("fallback")) or (bool(text) and text == fb_line)
    wrong = check.wrong_language(text, lang)
    delivered = _truncate(text, B)
    r = {"fits": bool(text) and sms.fits(text, B, sms.ucs_budget_for(B)),
         "cmp": _complete(delivered, it, lang) and not wrong,
         "cmp_full": _complete(text, it, lang) and not wrong,
         "decl": declared, "seg": c["segments"], "ucs": c["encoding"] == "ucs2", "wrong_lang": wrong}
    r["sil"] = r["fits"] and not r["cmp_full"] and not declared
    if it["_set"] == "alerts":
        ps = [ch[1:] for u in it["units"] if u["id"] == "u2" for ch in u["checks"]]
        r["place"] = sum(x.lower() in delivered.lower() for x in ps) / len(ps) if ps else 1.0
    return r


def aggregate(scored):
    n = len(scored)
    out = {"n": n}
    for k in ("fits", "cmp", "sil", "decl", "ucs", "wrong_lang"):
        out[k] = 100 * sum(s[k] for s in scored) / n
    out["seg"] = sum(s["seg"] for s in scored) / n
    if "place" in scored[0]:
        out["place"] = 100 * sum(s["place"] for s in scored) / n
    return out


def evaluate(preds, by="system"):
    groups = defaultdict(list)
    for p in preds:
        groups[(p.get(by, "-"), p["lang"], int(p["budget"]))].append(score_one(p))
    return {k: aggregate(v) for k, v in sorted(groups.items())}


def _print(res):
    print(f"{'system':42s} {'lang':4s} {'B':>4s} {'n':>4s} {'Fit':>5s} {'Cmp':>5s} {'Sil':>5s} {'Decl':>5s} "
          f"{'Seg':>5s} {'UCS':>5s} {'Place':>5s}")
    for (s, l, B), a in res.items():
        pl = f"{a['place']:5.0f}" if "place" in a else "    -"
        print(f"{str(s)[:42]:42s} {l:4s} {B:4d} {a['n']:4d} {a['fits']:5.0f} {a['cmp']:5.0f} {a['sil']:5.0f} "
              f"{a['decl']:5.0f} {a['seg']:5.2f} {a['ucs']:5.0f} {pl}")


# Paper values (rounded percent) to reproduce: tables/main.tex (B=160 advisories) and
# tables/alerts160.tex. (source_file, method, writer_or_bank, lang) -> (Fit, Cmp, Sil[, Decl, Place])
PAPER = {
    ("llm_gpt-5.5.jsonl", "prompt", "gpt-5.5", "en"): (97, 98, 2),
    ("llm_gpt-5.5.jsonl", "prompt", "gpt-5.5", "sw"): (100, 100, 0),
    ("llm_gpt-5.5.jsonl", "prompt", "gpt-5.5", "lg"): (100, 88, 12),
    ("llm_gpt-6.1-sol.jsonl", "prompt", "gpt-6.1-sol", "en"): (90, 100, 0),
    ("llm_gpt-6.1-sol.jsonl", "prompt", "gpt-6.1-sol", "sw"): (93, 100, 0),
    ("llm_gpt-6.1-sol.jsonl", "prompt", "gpt-6.1-sol", "lg"): (93, 92, 8),
    ("llm_gemma3-4b.jsonl", "prompt", "gemma3-4b", "sw"): (95, 28, 67),
    ("llm_gemma3-4b.jsonl", "prompt", "gemma3-4b", "lg"): (92, 20, 72),
    ("llm_qwen3.5-4b.jsonl", "retry", "qwen3.5-4b", "lg"): (90, 10, 80),
    ("solvers.jsonl", "exact", "gpt-5.5", "en"): (100, 100, 0),
    ("solvers.jsonl", "exact", "gpt-5.5", "lg"): (100, 98, 0),
    ("solvers.jsonl", "template", "gpt-5.5", "lg"): (48, 68, 0),
    ("solvers_union-gated.jsonl", "exact", "union-gated", "lg"): (100, 95, 0),
    ("alerts_llm_gpt-5.5.jsonl", "prompt", "gpt-5.5", "sw"): (99, 94, 5, 0, 98),
    ("alerts_llm_gpt-5.5.jsonl", "prompt", "gpt-5.5", "en"): (88, 88, 6, 0, 95),
    ("alerts_fr_llm_gpt-5.5.jsonl", "prompt", "gpt-5.5", "fr"): (98, 90, 8, 0, 98),
    ("alerts_solvers.jsonl", "exact", "gpt-5.5", "sw"): (100, 60, 0, 40, 60),
    ("alerts_fr_solvers.jsonl", "exact", "gpt-5.5", "fr"): (100, 65, 0, 35, 70),
}


def selftest():
    import pandas as pd
    od = pd.concat([pd.read_parquet(os.path.join(HERE, "outputs", f"{s}.parquet")) for s in ("advisories", "alerts")])
    od = od[od["budget"] == 160]
    ok_all = True
    print(f"{'source / method / system / lang':58s} {'paper':>22s} {'evaluate.py':>22s}")
    for (src, me, sysname, lang), exp in PAPER.items():
        sub = od[(od.source_file == src) & (od.method == me) & (od.lang == lang)
                 & ((od.writer_model == sysname) | (od.wording_bank == sysname))]
        preds = [{"id": r.item_id, "lang": r.lang, "budget": r.budget, "text": r.text,
                  "fallback": r.declared_fallback} for r in sub.itertuples()]
        a = aggregate([score_one(p) for p in preds])
        got = (a["fits"], a["cmp"], a["sil"]) + ((a["decl"], a["place"]) if len(exp) == 5 else ())
        ok = all(round(g) == e for g, e in zip(got, exp))
        ok_all &= ok
        print(f"{src + ' / ' + me + ' / ' + sysname + ' / ' + lang:58s} {str(exp):>22s} "
              f"{str(tuple(round(g) for g in got)):>22s}  n={a['n']} {'OK' if ok else 'MISMATCH'}")
    print("ALL MATCH" if ok_all else "SOME MISMATCH")
    return ok_all


if __name__ == "__main__":
    _load_items()
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        sys.exit(0 if selftest() else 1)
    if len(sys.argv) < 2:
        print(__doc__); sys.exit(2)
    by = sys.argv[sys.argv.index("--by") + 1] if "--by" in sys.argv else "system"
    preds = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
    _print(evaluate(preds, by))
