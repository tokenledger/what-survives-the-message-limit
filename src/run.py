"""Run all methods and score them with the deterministic checker.

usage: python src/run.py solvers            # exact / greedy / template, budget sweep (cheap)
       python src/run.py llm MODEL [B ...]  # prompt / retry / crit1st for one model
"""
import json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import sms, check, solve, baselines, llm

ROOT = llm.ROOT
OUT = os.path.join(ROOT, "results")
os.makedirs(OUT, exist_ok=True)
LANGS = ["en", "sw", "lg"]
SWEEP = list(range(60, 341, 10)) + [70, 160, 182]


def truncate_to_budget(text, B):
    enc = sms.encoding(text)
    cap = B if enc == "gsm7" else sms.ucs_budget_for(B)
    out, n = [], 0
    for c in text:
        k = sms.length_in(c, enc)
        if n + k > cap:
            break
        out.append(c); n += k
    return "".join(out)


def score(adv, lang, B, text, extra):
    c = sms.cost(text) if text else {"encoding": "gsm7", "units": 0, "segments": 0}
    nc = sms.non_gsm_chars(text)
    delivered = truncate_to_budget(text, B)
    opt = [u for u in adv["units"] if not u["critical"] and u["checks"]]
    wsum = sum(u["weight"] for u in opt) or 1
    r = {"adv": adv["id"], "domain": adv["domain"], "lang": lang, "B": B, "text": text,
         "enc": c["encoding"], "units": c["units"], "segments": c["segments"],
         "fits": bool(text) and sms.fits(text, B, sms.ucs_budget_for(B)),
         "n_avoidable": len(nc["avoidable"]), "n_legit": len(nc["legitimate"]), "n_other": len(nc["other"]),
         "complete_full": check.bundle_complete(text, adv, lang),
         "complete_delivered": check.bundle_complete(delivered, adv, lang),
         "crit_recall_full": check.critical_recall(text, adv, lang),
         "crit_recall_delivered": check.critical_recall(delivered, adv, lang),
         "opt_cov_delivered": sum(u["weight"] for u in opt if check.unit_present(delivered, u, lang)) / wsum,
         "unsupported_nums": check.unsupported_numbers(text, adv, lang)}
    r.update(extra)
    return r


def load(alts_name="alternatives.json"):
    advs = json.load(open(os.path.join(ROOT, "data", "advisories.json")))
    alts = json.load(open(os.path.join(ROOT, "data", alts_name)))
    return advs, alts


def run_solvers(gen=None):
    """gen=None: GPT-5.5 phrasings (main). gen=MODEL: phrasings from that model; model field records it."""
    advs, alts = load("alternatives.json" if gen is None else f"alternatives_{gen}.json")
    recs = []
    for B in sorted(set(SWEEP)):
        for a in advs:
            for l in LANGS:
                al = alts[a["id"]][l]["alts"]
                if not al:  # unusable generation
                    al = {u["id"]: [] for u in a["units"]}
                for name, fn in (("exact", solve.solve_exact), ("greedy", solve.solve_greedy),
                                 ("template", solve.template)):
                    t0 = time.time()
                    res = fn(a, al, l, B)
                    recs.append(score(a, l, B, res["text"], {
                        "method": name, "model": "-" if gen is None else "alts:" + gen, "feasible": res["feasible"],
                        "fallback": res["fallback"], "kinds": res.get("kinds", []),
                        "reason": res.get("reason"), "opt_selected": res.get("opt_selected", 0.0),
                        "secs": time.time() - t0, "llm_calls": 0}))
    with open(os.path.join(OUT, "solvers.jsonl" if gen is None else f"solvers_{gen}.jsonl"), "w") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("solver records", len(recs))


def run_llm(model, budgets, methods=("prompt", "retry", "crit1st"), workers=8):
    advs, _ = load()
    jobs = [(a, l, B) for B in budgets for a in advs for l in LANGS]

    def one(job):
        a, l, B = job
        out = []
        if "prompt" in methods or "retry" in methods:
            final, nretry, hist = baselines.run_retry(model, a, l, B) if "retry" in methods else \
                (baselines.run_prompt(model, a, l, B), 0, None)
            first = hist[0] if hist else final
            if "prompt" in methods:
                out.append(score(a, l, B, first, {"method": "prompt", "model": model, "llm_calls": 1}))
            if "retry" in methods:
                out.append(score(a, l, B, final, {"method": "retry", "model": model,
                                                  "llm_calls": nretry + 1, "retries": nretry}))
        if "crit1st" in methods:
            t = baselines.run_prompt(model, a, l, B, order=True)
            out.append(score(a, l, B, t, {"method": "crit1st", "model": model, "llm_calls": 1}))
        return out

    path = os.path.join(OUT, f"llm_{model}.jsonl")
    done = 0
    with ThreadPoolExecutor(workers) as ex, open(path, "a") as f:
        for recs in ex.map(one, jobs):
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            done += 1
            if done % 30 == 0:
                print(model, done, "/", len(jobs), flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "solvers":
        run_solvers(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        model = sys.argv[2]
        budgets = [int(b) for b in sys.argv[3:]] or [160]
        methods = os.environ.get("METHODS", "prompt,retry,crit1st").split(",")
        workers = int(os.environ.get("WORKERS", "8"))
        run_llm(model, budgets, methods, workers)
