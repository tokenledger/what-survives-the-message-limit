"""2x2 ablation: wording bank (GPT-5.5 only vs pooled GPT-5.5 + GPT-6.1-sol) x semantic gate (off/on).

LEXICAL outcomes only; no LLM/API calls.
  A  GPT-5.5, no gate   data/alternatives.json                 results/solvers.jsonl            model "-"
  B  GPT-5.5, gate      data/alternatives_gpt-5.5-gated.json   results/solvers_gpt-5.5-gated.jsonl
  C  pooled, no gate    data/alternatives_union-ungated.json   results/solvers_ablation.jsonl   (built + run here)
  D  pooled, gate       data/alternatives_union-gated.json     results/solvers_union-gated.jsonl

usage: python src/ablation_pool_gate.py
"""
import json, os, sys, time
from collections import defaultdict
sys.path.insert(0, os.path.dirname(__file__))
import run, solve

ROOT = run.ROOT
D = os.path.join(ROOT, "data")
R = os.path.join(ROOT, "results")
LANGS = run.LANGS
UNGATED = "alternatives_union-ungated.json"
OUT_JSONL = os.path.join(R, "solvers_ablation.jsonl")
OUT_TXT = os.path.join(R, "ablation_pool_gate_summary.txt")
MODEL_C = "alts:union-ungated"

CELLS = {  # cell -> (bank, results file, model tag)
    "A": ("alternatives.json", "solvers.jsonl", "-"),
    "B": ("alternatives_gpt-5.5-gated.json", "solvers_gpt-5.5-gated.jsonl", "alts:gpt-5.5-gated"),
    "C": (UNGATED, "solvers_ablation.jsonl", MODEL_C),
    "D": ("alternatives_union-gated.json", "solvers_union-gated.jsonl", "alts:union-gated"),
}
DESC = {"A": "GPT-5.5 bank, no gate", "B": "GPT-5.5 bank, gate", "C": "pooled bank, no gate",
        "D": "pooled bank, gate"}


def jl(p):
    return json.load(open(os.path.join(D, p)))


# ---------------------------------------------------------------- step 1: ungated pooled bank
def build_union_ungated():
    """Same construction as alternatives_union-gated.json (per unit: GPT-5.5 wordings then GPT-6.1-sol
    wordings, deduped by exact text, original ranks kept, 'src' field), from the UNGATED banks."""
    a5, a6 = jl("alternatives.json"), jl("alternatives_gpt-6.1-sol.json")
    out = {}
    for aid in a5:
        out[aid] = {}
        for l in a5[aid]:
            units = {}
            for bank in (a5, a6):
                for uid in (bank[aid][l]["alts"] or {}):
                    units.setdefault(uid, [])
            for uid in units:
                seen = set()
                for src, bank in (("gpt-5.5", a5), ("gpt-6.1-sol", a6)):
                    for w in (bank[aid][l]["alts"] or {}).get(uid, []):
                        if w["text"] in seen:
                            continue
                        seen.add(w["text"])
                        w = {k: v for k, v in w.items() if k != "sem_ok"}
                        w["src"] = src
                        units[uid].append(w)
            out[aid][l] = {"raw": {}, "alts": units}
    with open(os.path.join(D, UNGATED), "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    return out


def verify_union(ung):
    g = jl("alternatives_union-gated.json")
    assert set(g) == set(ung)
    n_units = n_w = 0
    for aid in g:
        for l in g[aid]:
            assert set(g[aid][l]["alts"]) == set(ung[aid][l]["alts"]), (aid, l)
            for uid, ws in g[aid][l]["alts"].items():
                us = ung[aid][l]["alts"][uid]
                assert [{k: v for k, v in w.items() if k != "sem_ok"} for w in ws] == us, (aid, l, uid)
                assert not any("sem_ok" in w for w in us)
                n_units += 1; n_w += len(us)
    return n_units, n_w


# ---------------------------------------------------------------- step 2: run cell C
def run_cell_c():
    advs, alts = run.load(UNGATED)
    recs = []
    for B in sorted(set(run.SWEEP)):
        for a in advs:
            for l in LANGS:
                al = alts[a["id"]][l]["alts"] or {u["id"]: [] for u in a["units"]}
                for name, fn in (("exact", solve.solve_exact), ("greedy", solve.solve_greedy),
                                 ("template", solve.template)):
                    t0 = time.time()
                    res = fn(a, al, l, B)
                    recs.append(run.score(a, l, B, res["text"], {
                        "method": name, "model": MODEL_C, "feasible": res["feasible"],
                        "fallback": res["fallback"], "kinds": res.get("kinds", []),
                        "reason": res.get("reason"), "opt_selected": res.get("opt_selected", 0.0),
                        "secs": time.time() - t0, "llm_calls": 0}))
    with open(OUT_JSONL, "w") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return recs


# ---------------------------------------------------------------- step 3: summarise
def read_results(cell):
    _, fn, model = CELLS[cell]
    out = {}
    for line in open(os.path.join(R, fn)):
        r = json.loads(line)
        if r.get("model") != model:
            continue
        out[(r["method"], r["adv"], r["lang"], r["B"])] = r
    return out


def outcome(r):
    """checked-complete / declared / silent (sent a non-fallback message that fails the check)."""
    if r["fallback"] or (r["method"] == "template" and not r["text"]):
        return "declared"
    return "complete" if r["complete_delivered"] else "silent"


def pct(k, n):
    return f"{k:3d}/{n:<3d} ({100 * k / n:5.1f}%)" if n else "  -  "


def main():
    lines = []
    P = lines.append
    ung = build_union_ungated()
    nu, nw = verify_union(ung)
    P("2x2 ABLATION: wording bank (GPT-5.5 vs pooled GPT-5.5+GPT-6.1-sol) x semantic gate (off/on)")
    P("LEXICAL OUTCOMES ONLY (deterministic checker). No LLM/API calls were made.")
    P("")
    for c in "ABCD":
        P(f"  {c}: {DESC[c]:24s} bank=data/{CELLS[c][0]}  results=results/{CELLS[c][1]} model={CELLS[c][2]}")
    P("")
    P(f"Step 1 check: data/{UNGATED} has the same wordings (text, rank, kind, lengths, verified, src, order)")
    P(f"as alternatives_union-gated.json for all {nu} (adv,lang,unit) lists ({nw} wordings); only sem_ok is absent.")
    P("")

    recs_c = run_cell_c()
    P(f"Cell C solver records written: {len(recs_c)} -> results/solvers_ablation.jsonl")
    res = {c: read_results(c) for c in "ABCD"}
    advs = json.load(open(os.path.join(D, "advisories.json")))
    adv_by = {a["id"]: a for a in advs}
    banks = {c: jl(CELLS[c][0]) for c in "ABCD"}
    for c in "ABCD":
        n = sum(1 for k in res[c] if k[0] == "exact")
        P(f"  cell {c}: {n} exact records")
    P("")

    def cells_for(lang):
        return "ABCD" if lang != "en" else "AC"

    def tab(B, method):
        P(f"--- B={B}, method={method} (n = advisories per language) ---")
        P(f"{'lang':4s} {'cell':4s} {'desc':24s} {'complete':>16s} {'declared':>16s} {'silent':>16s} {'opt_sel':>8s} {'opt_cov':>8s}")
        for l in LANGS:
            for c in cells_for(l):
                rs = [r for k, r in res[c].items() if k[0] == method and k[2] == l and k[3] == B]
                n = len(rs)
                o = [outcome(r) for r in rs]
                comp = [r for r in rs if outcome(r) == "complete"]
                osel = sum(r.get("opt_selected", 0.0) for r in comp) / len(comp) if comp else 0
                ocov = sum(r["opt_cov_delivered"] for r in comp) / len(comp) if comp else 0
                P(f"{l:4s} {c:4s} {DESC[c]:24s} {pct(o.count('complete'), n):>16s} {pct(o.count('declared'), n):>16s} "
                  f"{pct(o.count('silent'), n):>16s} {osel:8.3f} {ocov:8.3f}")
        P("  (opt_sel / opt_cov = mean selected optional weight / delivered optional coverage over checked-complete messages)")
        P("")

    P("=" * 100)
    P("TABLE 1. Outcomes at B=160 and B=120 (exact solver). silent = sent a non-referral message that fails the lexical check")
    P("=" * 100)
    for B in (160, 120):
        tab(B, "exact")
    P("Greedy and template at B=160 / 120 for reference:")
    for B in (160, 120):
        for m in ("greedy", "template"):
            tab(B, m)

    # full sweep, compact: checked-complete count per budget, exact
    P("=" * 100)
    P("TABLE 2. Full sweep, exact solver: checked-complete count (declared = n - complete; silent always shown if >0)")
    P("=" * 100)
    Bs = sorted(set(run.SWEEP))
    for l in LANGS:
        n = sum(1 for k in res["A"] if k[0] == "exact" and k[2] == l and k[3] == Bs[0])
        P(f"lang={l} (n={n})")
        P("  B     " + " ".join(f"{B:>4d}" for B in Bs))
        for c in cells_for(l):
            row, sil = [], 0
            for B in Bs:
                rs = [r for k, r in res[c].items() if k[0] == "exact" and k[2] == l and k[3] == B]
                o = [outcome(r) for r in rs]
                row.append(o.count("complete")); sil += o.count("silent")
            P(f"  {c}     " + " ".join(f"{x:>4d}" for x in row) + f"   silent total={sil}")
        P("")
    # silent across all solver methods / budgets
    P("Silent failures across ALL solver records (exact, greedy, template; all budgets):")
    for c in "ABCD":
        parts = []
        for m in ("exact", "greedy", "template"):
            rs = [r for k, r in res[c].items() if k[0] == m]
            parts.append(f"{m} {sum(1 for r in rs if outcome(r) == 'silent')}/{len(rs)}")
        P(f"  cell {c}: " + "; ".join(parts))
    P("  (template sends its fixed message regardless of budget, so its delivered/truncated text can fail the check;")
    P("   exact and greedy never send an unchecked message)")
    P("")

    # eligible wordings per critical unit
    P("=" * 100)
    P("TABLE 3. Eligible wordings per critical unit (solve.eligible), mean over (advisory, critical unit);")
    P("         'zero' = critical units with no eligible wording; 'adv_blocked' = advisories with >=1 such unit")
    P("=" * 100)
    elig = {}
    for l in LANGS:
        for c in cells_for(l):
            tot = cnt = zero = 0; blocked = []
            gsm_tot = 0
            for a in advs:
                al = banks[c][a["id"]][l]["alts"] or {u["id"]: [] for u in a["units"]}
                el = solve.eligible(a, al, l)
                elig[(c, a["id"], l)] = el
                bad = False
                for u in a["units"]:
                    if not u["critical"]:
                        continue
                    k = len(el[u["id"]]); tot += k; cnt += 1
                    gsm_tot += sum(1 for w in el[u["id"]] if w["gsm7"])
                    if k == 0:
                        zero += 1; bad = True
                if bad:
                    blocked.append(a["id"])
            P(f"  {l:3s} {c} {DESC[c]:24s} mean eligible={tot / cnt:6.2f}  (GSM-7 eligible={gsm_tot / cnt:5.2f})  "
              f"crit units={cnt}  zero={zero}  adv_blocked={len(blocked)} {blocked}")
    P("")

    # Luganda declared reasons
    def reason_of(c, aid, l, B):
        r = res[c][("exact", aid, l, B)]
        if not r["fallback"]:
            return None
        a = adv_by[aid]
        el = elig[(c, aid, l)]
        empty = [u["id"] for u in a["units"] if u["critical"] and not el[u["id"]]]
        if empty:
            return "no eligible wording for critical unit(s) " + ",".join(empty)
        # minimum possible length of the critical skeleton in each encoding
        mins = []
        for enc, cap in (("gsm7", B), ("ucs2", run.sms.ucs_budget_for(B))):
            tot = 0; ok = True
            for u in a["units"]:
                if not u["critical"]:
                    continue
                cs = [w for w in el[u["id"]] if enc == "ucs2" or w["gsm7"]]
                if not cs:
                    ok = False; break
                tot += min(solve._plen(w, enc) for w in cs)
            if ok:
                mins.append(f"{enc} min={tot - len(solve.SEP)}/{cap}")
        return f"over budget [{r.get('reason')}]: shortest critical skeleton " + "; ".join(mins)

    for l in ("lg", "sw"):
        P("=" * 100)
        P(f"TABLE 4{'a' if l == 'lg' else 'b'}. {l}: advisories DECLARED (referral sent) by the exact solver, and why")
        P("=" * 100)
        for B in (160, 120):
            P(f"--- B={B} ---")
            for c in "ABCD":
                dec = sorted(aid for (m, aid, ll, BB), r in res[c].items()
                             if m == "exact" and ll == l and BB == B and r["fallback"])
                P(f"  cell {c} ({DESC[c]}): {len(dec)} declared")
                for aid in dec:
                    P(f"     {aid}: {reason_of(c, aid, l, B)}")
            P("")

    # text differences
    P("=" * 100)
    P("TABLE 5. Messages that differ textually (exact solver): what a semantic judge would need to re-label")
    P("=" * 100)
    for pair in (("C", "D"), ("A", "B"), ("A", "C")):
        x, y = pair
        for l in ("sw", "lg"):
            for B in (160, 120):
                ks = [k for k in res[x] if k[0] == "exact" and k[2] == l and k[3] == B]
                diff = [k for k in ks if res[x][k]["text"] != res[y][k]["text"]]
                newc = [k for k in diff if not res[x][k]["fallback"]]
                P(f"  {x} vs {y}  {l} B={B}: {len(diff):3d}/{len(ks)} differ; of these {len(newc)} are "
                  f"cell-{x} sent (non-referral) messages")
        for l in ("sw", "lg"):
            ks = [k for k in res[x] if k[0] == "exact" and k[2] == l]
            diff = [k for k in ks if res[x][k]["text"] != res[y][k]["text"]]
            ut = {res[x][k]["text"] for k in diff if not res[x][k]["fallback"]}
            P(f"  {x} vs {y}  {l} full sweep: {len(diff)}/{len(ks)} records differ; {len(ut)} distinct cell-{x} sent texts")
        P("")
    # labels actually missing: sent messages whose exact text is neither in cell A nor cell D at the same
    # (adv, lang, B), nor among data/judge_items.json texts (judged items so far are B=160 messages)
    J = {(x["adv"], x["lang"], x["text"]) for x in json.load(open(os.path.join(D, "judge_items.json")))}
    P("New semantic labels needed to complete the factorial (sent, non-referral exact messages whose text")
    P("differs from BOTH cell A and cell D at the same advisory/lang/B; 'not judged' = text absent from data/judge_items.json):")
    for c in ("C", "B"):
        for B in (160, 120):
            for l in ("sw", "lg"):
                ks = [k for k in res[c] if k[0] == "exact" and k[2] == l and k[3] == B and not res[c][k]["fallback"]]
                nad = [k for k in ks if res[c][k]["text"] not in (res["A"][k]["text"], res["D"][k]["text"])]
                nj = [k for k in ks if (k[1], l, res[c][k]["text"]) not in J]
                P(f"  cell {c} {l} B={B}: sent {len(ks):2d}; differ from both A and D: {len(nad):2d}; not judged: {len(nj):2d}")
    P("")
    P("HONESTY NOTE: every number above is a LEXICAL outcome (deterministic bundle check). Cells B and D")
    P("additionally filter wordings by the semantic gate, but the gate's effect on MEANING cannot be separated")
    P("from pooling without new panel/judge semantic labels on cell C's (and, for the GPT-5.5 row, cell A's)")
    P("messages; the counts in Table 5 are the messages that would need such labels.")
    txt = "\n".join(lines) + "\n"
    open(OUT_TXT, "w").write(txt)
    print(txt)


if __name__ == "__main__":
    main()
