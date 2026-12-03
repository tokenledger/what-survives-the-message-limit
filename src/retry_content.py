"""Content-aware checker+retry baseline (external review §11).

Same call budget as the length-only `retry` baseline (1 + up to MAX_RETRIES calls), but the
checker feedback also lists the critical facts the deterministic lexical checker did not find,
and flags wrong-language output.

CAVEAT: the content feedback uses the same lexical checker (check.unit_present /
check.wrong_language) that scores the outputs, so this baseline is optimised against the
evaluation metric (it can learn to insert lexical anchors). Semantic correctness is unmeasured.

usage: python src/retry_content.py run MODEL [B ...]   # writes results/llm_retry_content_MODEL.jsonl
       python src/retry_content.py summary             # writes results/retry_content_summary.txt
"""
import json, os, sys, time, traceback
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import llm, sms, check, baselines, run

ROOT = llm.ROOT
RES = os.path.join(ROOT, "results")
LANGS = ["en", "sw", "lg"]
TAG = "retry_content"


def checks(text, adv, lang, B):
    fits = bool(text) and sms.fits(text, B, sms.ucs_budget_for(B))
    missing = [u for u in adv["units"] if u["critical"] and not check.unit_present(text, u, lang)]
    wrong = check.wrong_language(text, lang)
    return fits, missing, wrong


def content_feedback(text, adv, lang, B):
    fits, missing, wrong = checks(text, adv, lang, B)
    parts = [baselines.feedback(text, B)]
    if missing:
        parts.append("These critical facts are missing or not recognisable: " +
                     "; ".join(f"- {u['text']}" for u in missing) + ". Include every critical fact exactly.")
    if wrong:
        parts.append(f"Write the message in {baselines.LANGS[lang]}, not English.")
    return " ".join(parts)


def run_retry_content(model, adv, lang, B):
    p = baselines.make_prompt(adv, lang, B)
    hist = [baselines.clean(llm.call(model, p))]  # no tag: shared with prompt/retry baselines
    while len(hist) <= baselines.MAX_RETRIES:
        fits, missing, wrong = checks(hist[-1], adv, lang, B)
        if fits and not missing and not wrong:
            break
        conv = p
        for i, h in enumerate(hist):
            conv += f"\n\n--- Attempt {i+1} ---\n{h}\n--- Checker ---\n{content_feedback(h, adv, lang, B)}"
        conv += "\n\nNew attempt:"
        hist.append(baselines.clean(llm.call(model, conv, tag=TAG)))
    return hist[-1], len(hist) - 1, hist


def run_model(model, budgets, workers=6):
    advs = json.load(open(os.path.join(ROOT, "data", "advisories.json")))
    jobs = [(a, l, B) for B in budgets for a in advs for l in LANGS]
    log = open(os.path.join(ROOT, f"logs_retry_content_{model}.txt"), "a")
    mem = llm._load()
    first_hits = sum(llm._key(model, baselines.make_prompt(a, l, B), "") in mem for a, l, B in jobs)
    print(f"{time.ctime()} {model}: {len(jobs)} jobs; attempt-1 cache hits {first_hits}/{len(jobs)}",
          file=log, flush=True)

    def one(job):
        a, l, B = job
        for k in range(2):
            try:
                final, nr, hist = run_retry_content(model, a, l, B)
                r = run.score(a, l, B, final, {"method": "retry_content", "model": model,
                                               "llm_calls": nr + 1, "retries": nr})
                r["history"] = hist
                return r
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
        return {"adv": a["id"], "lang": l, "B": B, "method": "retry_content", "model": model,
                "failed": True, "error": err}

    path = os.path.join(RES, f"llm_retry_content_{model}.jsonl")
    done = fails = 0
    t0 = time.time()
    with ThreadPoolExecutor(workers) as ex, open(path, "w") as f:
        for r in ex.map(one, jobs):
            f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
            done += 1; fails += bool(r.get("failed"))
            if r.get("failed"):
                print(f"FAILED {r['adv']} {r['lang']} {r['B']}: {r['error']}", file=log, flush=True)
            if done % 10 == 0 or done == len(jobs):
                print(f"{time.ctime()} {model} {done}/{len(jobs)} fails={fails} {time.time()-t0:.0f}s",
                      file=log, flush=True)


# ---------------------------------------------------------------- summary
def _post(r):
    """Same post-processing as analyze.load(): complete only if in the right language."""
    r = dict(r)
    r["wrong_lang"] = check.wrong_language(r["text"], r["lang"])
    r["complete_full"] = r["complete_full"] and not r["wrong_lang"]
    r["complete_delivered"] = r["complete_delivered"] and not r["wrong_lang"]
    return r


def summary():
    models = ["gpt-5.5", "gpt-6.1-sol"]
    budgets = [160, 120]
    R = {}
    for m in models:
        for line in open(os.path.join(RES, f"llm_{m}.jsonl")):
            r = json.loads(line)
            if r["method"] in ("prompt", "retry") and r["B"] in budgets:
                R[(r["method"], m, r["adv"], r["lang"], r["B"])] = _post(r)
        p = os.path.join(RES, f"llm_retry_content_{m}.jsonl")
        if os.path.exists(p):
            for line in open(p):
                r = json.loads(line)
                if not r.get("failed"):
                    R[("retry_content", m, r["adv"], r["lang"], r["B"])] = _post(r)
    EX = {}
    for line in open(os.path.join(RES, "solvers.jsonl")):
        r = json.loads(line)
        if r["method"] == "exact" and r["model"] == "-" and r["B"] in budgets:
            EX[(r["adv"], r["lang"], r["B"])] = _post(r)
    # hybrid gate exactly as analyze.load()
    for (me, mo, adv, l, B), r in list(R.items()):
        if me != "prompt":
            continue
        ex = EX.get((adv, l, B))
        ok = r["fits"] and r["complete_full"] and not r["wrong_lang"]
        if ok and ex["complete_full"] and ex["opt_cov_delivered"] > r["opt_cov_delivered"]:
            ok = False
        h = dict(r if ok else ex); h.update({"llm_calls": 1})
        R[("hybrid", mo, adv, l, B)] = h

    def agg(rs):
        n = len(rs)
        if not n:
            return None
        return {"n": n, "fits": sum(r["fits"] for r in rs) / n,
                "comp": sum(r["complete_delivered"] for r in rs) / n,
                "silent": sum(r["fits"] and not r["complete_full"] and not r.get("fallback") for r in rs) / n,
                "wrong": sum(r["wrong_lang"] for r in rs) / n,
                "calls": sum(float(r.get("llm_calls", 0)) for r in rs) / n}

    out = []
    W = out.append
    W("Content-aware checker+retry vs. existing baselines (deterministic lexical checker).")
    W("comp = complete_delivered (checked complete, right language); silent = fits & !complete_full & !fallback;")
    W("wrong = wrong-language rate; calls = mean LLM calls. n/a = not run in existing results.")
    W("CAVEAT: content-retry feedback uses the same lexical checker that scores outputs; it is optimised")
    W("against the evaluation metric and its semantic correctness (esp. Luganda word choice) is unmeasured.\n")
    meths = ["prompt", "retry", "retry_content", "exact", "hybrid"]
    for m in models:
        for B in budgets:
            W(f"=== {m}  B={B} ===")
            W(f"{'lang':4} {'method':14} {'n':>3} {'fits':>6} {'comp':>6} {'silent':>7} {'wrong':>6} {'calls':>6}")
            for l in LANGS + ["all"]:
                for me in meths:
                    if me == "exact":
                        rs = [r for (a, ll, b), r in EX.items() if b == B and (l == "all" or ll == l)]
                    else:
                        rs = [r for (mm, mo, a, ll, b), r in R.items()
                              if mm == me and mo == m and b == B and (l == "all" or ll == l)]
                    s = agg(rs)
                    if s is None:
                        W(f"{l:4} {me:14}   n/a"); continue
                    W(f"{l:4} {me:14} {s['n']:>3} {100*s['fits']:5.1f}% {100*s['comp']:5.1f}% "
                      f"{100*s['silent']:6.1f}% {100*s['wrong']:5.1f}% {s['calls']:6.2f}")
            # transitions
            W("  content retry transitions (first attempt = prompt output):")
            for l in LANGS + ["all"]:
                keys = [(a, ll) for (mm, mo, a, ll, b) in R if mm == "retry_content" and mo == m and b == B
                        and (l == "all" or ll == l)]
                n = len(keys)
                if not n:
                    continue
                okf = lambda r: r["fits"] and r["complete_delivered"] and not r["wrong_lang"]
                first_fail = [k for k in keys if not okf(R[("prompt", m, k[0], k[1], B)])]
                rescued = [k for k in first_fail if okf(R[("retry_content", m, k[0], k[1], B)])]
                exhausted = [k for k in keys if R[("retry_content", m, k[0], k[1], B)]["retries"] == 3
                             and not okf(R[("retry_content", m, k[0], k[1], B)])]
                W(f"  {l:4} first-attempt failing {len(first_fail)}/{n} ({100*len(first_fail)/n:.1f}%); "
                  f"rescued to fit+checked-complete {len(rescued)}/{len(first_fail)} "
                  f"({100*len(rescued)/max(1,len(first_fail)):.1f}% of failing; {100*len(rescued)/n:.1f}% of all); "
                  f"still failing after 3 retries {len(exhausted)}/{n} ({100*len(exhausted)/n:.1f}%)")
            W("")
    # failures and new-call count
    for m in models:
        p = os.path.join(RES, f"llm_retry_content_{m}.jsonl")
        if os.path.exists(p):
            recs = [json.loads(l) for l in open(p)]
            nf = sum(bool(r.get("failed")) for r in recs)
            nr = sum(r.get("retries", 0) for r in recs if not r.get("failed"))
            W(f"{m}: {len(recs)} jobs, {nf} failed, {nr} retry calls (tag={TAG})")
    txt = "\n".join(out)
    open(os.path.join(RES, "retry_content_summary.txt"), "w").write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    if sys.argv[1] == "run":
        run_model(sys.argv[2], [int(b) for b in sys.argv[3:]] or [160, 120],
                  int(os.environ.get("WORKERS", "6")))
    else:
        summary()
