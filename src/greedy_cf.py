"""Coverage-first greedy baseline (external review, section 11).

Procedure, per encoding case (GSM-7-only alternatives with budget B; any alternative with the UCS-2
budget floor(7B/16)), mirroring solve._solve_case's length accounting:
  1. every critical unit takes its SHORTEST eligible wording (ties -> more fluent);
  2. optional units are added in order of weight per character of their shortest wording,
     each with its shortest wording, if it still fits;
  3. only then fluency is upgraded: repeatedly take the single wording swap (same unit) with the
     largest rank improvement that still fits, until none remains.
The better case is kept by solve_exact's objective (W_SCALE * optional weight - sum of ranks),
and the result goes through solve.finish (send-time recheck, opt_selected).

usage: python src/greedy_cf.py          # runs both banks, writes results/greedy_cf.jsonl + summary
"""
import json, os, sys, time
from collections import defaultdict
sys.path.insert(0, os.path.dirname(__file__))
import sms, solve
from solve import eligible, finish, _plen, SEP, W_SCALE


def _case(adv, el, enc, cap):
    cap = cap + len(SEP)  # last separator is not emitted (as in solve._solve_case)
    units = {u["id"]: u for u in adv["units"]}
    cands = {uid: [a for a in el[uid] if enc == "ucs2" or a["gsm7"]] for uid in units}
    crit = [u for u in adv["units"] if u["critical"]]
    if any(not cands[u["id"]] for u in crit):
        return None
    shortest = lambda uid: min(cands[uid], key=lambda a: (_plen(a, enc), a["rank"]))
    choice = {u["id"]: shortest(u["id"]) for u in crit}
    used = sum(_plen(a, enc) for a in choice.values())
    if used > cap:
        return None
    # 2. optional units by weight per character of their shortest wording, shortest wording
    opt = [u for u in adv["units"] if not u["critical"] and cands[u["id"]]]
    opt.sort(key=lambda u: (-u["weight"] / _plen(shortest(u["id"]), enc), -u["weight"]))
    for u in opt:
        a = shortest(u["id"])
        if used + _plen(a, enc) <= cap:
            choice[u["id"]] = a
            used += _plen(a, enc)
    # 3. fluency upgrades while fitting: best single rank improvement first
    while True:
        best = None
        for uid, cur in choice.items():
            for a in cands[uid]:
                gain = cur["rank"] - a["rank"]
                if gain <= 0 or used - _plen(cur, enc) + _plen(a, enc) > cap:
                    continue
                key = (gain, -(_plen(a, enc) - _plen(cur, enc)))
                if best is None or key > best[0]:
                    best = (key, uid, a)
        if best is None:
            break
        _, uid, a = best
        used += _plen(a, enc) - _plen(choice[uid], enc)
        choice[uid] = a
    obj = sum((0 if units[uid]["critical"] else W_SCALE * units[uid]["weight"]) - a["rank"]
              for uid, a in choice.items())
    return obj, choice


def solve_greedy_cf(adv, alts, lang, B):
    el = eligible(adv, alts, lang)
    best = None
    for enc, cap in (("gsm7", B), ("ucs2", sms.ucs_budget_for(B))):
        r = _case(adv, el, enc, cap)
        if r and (best is None or r[0] > best[0]):
            best = r
    r = finish(adv, lang, B, best[1] if best else None)
    r["obj"] = best[0] if best else None
    return r


BANKS = (("alternatives.json", "-", "solvers.jsonl"),
         ("alternatives_union-gated.json", "alts:union-gated", "solvers_union-gated.jsonl"))
BUDGETS = [80, 120, 160, 182, 240]


def run():
    import run as R
    recs = []
    for bank, model, _ in BANKS:
        advs, alts = R.load(bank)
        for B in BUDGETS:
            for a in advs:
                for l in R.LANGS:
                    al = alts[a["id"]][l]["alts"] or {u["id"]: [] for u in a["units"]}
                    t0 = time.time()
                    res = solve_greedy_cf(a, al, l, B)
                    recs.append(R.score(a, l, B, res["text"], {
                        "method": "greedy_cf", "model": model, "feasible": res["feasible"],
                        "fallback": res["fallback"], "kinds": res.get("kinds", []),
                        "reason": res.get("reason"), "opt_selected": res.get("opt_selected", 0.0),
                        "obj": res.get("obj"), "secs": time.time() - t0, "llm_calls": 0}))
    with open(os.path.join(R.OUT, "greedy_cf.jsonl"), "w") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("greedy_cf records", len(recs))
    return recs


def summarize(recs):
    import run as R
    pct = lambda k, n: f"{k:3d}/{n:<3d}({100 * k / n:5.1f}%)" if n else "   -   "
    out = ["Coverage-first greedy (greedy_cf) vs exact vs published greedy. No LLM calls.",
           "feas = solver returned a message; complete = complete_delivered (checker);",
           "declared = fallback referral sent; safe = complete or declared;",
           "optSel = mean opt_selected (solver objective, fallbacks count 0); optSel|f = mean over feasible;",
           "optCov = mean opt_cov_delivered (checker proxy, all rows).",
           "match = greedy_cf opt_selected == exact opt_selected, both feasible / exact feasible;",
           "cf>ex / cf<ex = greedy_cf feasible-row opt_selected above/below exact; feasDiff = feasibility disagreements.", ""]
    for bank, model, sfile in BANKS:
        rows = [json.loads(l) for l in open(os.path.join(R.OUT, sfile))]
        rows = [r for r in rows if r["method"] in ("exact", "greedy") and r["B"] in BUDGETS]
        rows += [r for r in recs if r["model"] == model]
        idx = defaultdict(dict)
        for r in rows:
            idx[(r["B"], r["lang"], r["adv"])][r["method"]] = r
        out.append(f"=== bank {bank} (model={model}) ===")
        out.append(f"{'B':>4} {'lang':4} {'method':10} {'feas':>15} {'complete':>15} {'declared':>15} "
                   f"{'safe':>15} {'optSel':>7} {'optSel|f':>8} {'optCov':>7}")
        for B in BUDGETS:
            for l in R.LANGS + ["all"]:
                keys = [k for k in idx if k[0] == B and (l == "all" or k[1] == l)]
                n = len(keys)
                for m in ("exact", "greedy", "greedy_cf"):
                    rs = [idx[k][m] for k in keys]
                    fe = [r for r in rs if r["feasible"]]
                    c = sum(r["complete_delivered"] for r in rs)
                    d = sum(bool(r["fallback"]) for r in rs)
                    safe = sum(r["complete_delivered"] or bool(r["fallback"]) for r in rs)
                    out.append(f"{B:>4} {l:4} {m:10} {pct(len(fe), n)} {pct(c, n)} {pct(d, n)} {pct(safe, n)} "
                               f"{sum(r['opt_selected'] for r in rs) / n:7.3f} "
                               f"{(sum(r['opt_selected'] for r in fe) / len(fe)) if fe else 0:8.3f} "
                               f"{sum(r['opt_cov_delivered'] for r in rs) / n:7.3f}")
                ex_f = [k for k in keys if idx[k]["exact"]["feasible"]]
                both = [k for k in ex_f if idx[k]["greedy_cf"]["feasible"]]
                eq = sum(abs(idx[k]["greedy_cf"]["opt_selected"] - idx[k]["exact"]["opt_selected"]) < 1e-9 for k in both)
                hi = sum(idx[k]["greedy_cf"]["opt_selected"] > idx[k]["exact"]["opt_selected"] + 1e-9 for k in both)
                lo = sum(idx[k]["greedy_cf"]["opt_selected"] < idx[k]["exact"]["opt_selected"] - 1e-9 for k in both)
                fd = sum(idx[k]["greedy_cf"]["feasible"] != idx[k]["exact"]["feasible"] for k in keys)
                gq = sum(abs(idx[k]["greedy"]["opt_selected"] - idx[k]["exact"]["opt_selected"]) < 1e-9
                         for k in ex_f if idx[k]["greedy"]["feasible"])
                out.append(f"{'':>4} {l:4} match cf=exact {pct(eq, len(ex_f))}  cf>ex {hi}  cf<ex {lo}  "
                           f"feasDiff {fd}   [published greedy=exact {pct(gq, len(ex_f))}]")
            out.append("")
    txt = "\n".join(out)
    with open(os.path.join(R.OUT, "greedy_cf_summary.txt"), "w") as f:
        f.write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    summarize(run())
