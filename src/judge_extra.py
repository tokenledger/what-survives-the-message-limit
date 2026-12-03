"""Extra LLM-panel judgements (same prompt/settings as src/judge.py) on new messages:
ablation cells B (GPT-5.5 bank + gate) and C (pooled bank, no gate) at B=160, and content-aware
retry messages that differ from the first attempt (gpt-5.5, gpt-6.1-sol; B=160 and 120).
Swahili and Luganda only. Items already judged in data/judge_items.json reuse results/judge_raw.jsonl.

usage:
  python src/judge_extra.py items              # build data/judge_items_extra.json
  python src/judge_extra.py run [CAP_USD]      # all four judges in parallel, 3 runs each (resumable)
  python src/judge_extra.py analyze            # results/judge_extra_summary.txt
"""
import collections, hashlib, json, os, sys, threading
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import llm
from judge import PROMPT, prompt_of, parse, RUNS, LNAME  # noqa: F401  (PROMPT reused via prompt_of)
from analyze_judge import judge_vote, verdict

ROOT = llm.ROOT
RES = os.path.join(ROOT, "results")
ITEMS_OLD = os.path.join(ROOT, "data", "judge_items.json")
RAW_OLD = os.path.join(RES, "judge_raw.jsonl")
ITEMS = os.path.join(ROOT, "data", "judge_items_extra.json")
RAW = os.path.join(RES, "judge_raw_extra.jsonl")
OUT = os.path.join(RES, "judge_extra_summary.txt")
CLAUDE = "claude-opus-5-5"
GPT = ["gpt-6.1-sol", "gpt-6-astra", "gpt-5.5"]
JUDGES = [CLAUDE] + GPT
LANGS = ("sw", "lg")


def key_of(lang, adv, text):
    return hashlib.sha1(f"{lang}|{adv}|{text}".encode()).hexdigest()[:12]


def recs(f, method=None, model=None, B=160):
    out = []
    for line in open(os.path.join(RES, f)):
        r = json.loads(line)
        if r.get("failed") or r["lang"] not in LANGS or r["B"] != B:
            continue
        if method and r["method"] != method or model and r["model"] != model:
            continue
        out.append(r)
    return out


CELLS = {  # name -> (file, method, model) at B=160
    "A": ("solvers.jsonl", "exact", "-"),
    "B": ("solvers_gpt-5.5-gated.jsonl", "exact", "alts:gpt-5.5-gated"),
    "C": ("solvers_ablation.jsonl", "exact", "alts:union-ungated"),
    "D": ("solvers_union-gated.jsonl", "exact", "alts:union-gated"),
}
CELL_DESC = {"A": "GPT-5.5 bank, no gate (lexical assembly)", "B": "GPT-5.5 bank + gate",
             "C": "pooled bank, no gate", "D": "pooled bank + gate (semantic-filtered)"}
RETRY_MODELS = ["gpt-5.5", "gpt-6.1-sol"]
RETRY_B = [160, 120]


def changed_retry(m, B):
    return [r for r in recs(f"llm_retry_content_{m}.jsonl", B=B) if r["text"] != r["history"][0]]


def build_items():
    advs = {a["id"]: a for a in json.load(open(os.path.join(ROOT, "data", "advisories.json")))}
    old = {it["key"] for it in json.load(open(ITEMS_OLD))}
    old_rows = collections.Counter()
    for line in open(RAW_OLD):
        r = json.loads(line)
        if r["judge"] in JUDGES:
            old_rows[r["key"]] += 1
    items = {}

    def add(r, origin):
        k = key_of(r["lang"], r["adv"], r["text"])
        it = items.setdefault(k, {"key": k, "lang": r["lang"], "adv": r["adv"], "text": r["text"], "origins": []})
        it["origins"].append(origin)

    for c in ("B", "C"):
        f, me, mo = CELLS[c]
        for r in recs(f, me, mo):
            if not r.get("fallback"):
                add(r, {"set": "ablation", "cell": c, "model": mo, "B": 160})
    for m in RETRY_MODELS:
        for B in RETRY_B:
            for r in changed_retry(m, B):
                add(r, {"set": "retry_content", "model": m, "B": B, "retries": r["retries"],
                        "lexical_complete": r.get("complete_delivered")})
    out = []
    for it in items.values():
        it["facts"] = [{"id": u["id"], "text": u["text"]} for u in advs[it["adv"]]["units"] if u["critical"]]
        it["reuse"] = it["key"] in old and old_rows[it["key"]] > 0
        it["reuse_rows"] = old_rows[it["key"]]
        out.append(it)
    json.dump(out, open(ITEMS, "w"), ensure_ascii=False, indent=1)
    oc = collections.Counter((o["set"], o.get("cell") or o["model"], o["B"]) for it in out for o in it["origins"])
    print(len(out), "items;", sum(it["reuse"] for it in out), "reuse existing judgements;", dict(oc))


_wlock = threading.Lock()


def write(rows):
    with _wlock, open(RAW, "a") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def done_keys():
    s = set()
    for p in (RAW_OLD, RAW):
        if os.path.exists(p):
            for line in open(p):
                r = json.loads(line)
                s.add((r["key"], r["judge"], r["run"]))
    return s


def spent():
    u = [0, 0]
    if os.path.exists(RAW):
        for line in open(RAW):
            r = json.loads(line)
            if r.get("usage"):
                u[0] += r["usage"][0]; u[1] += r["usage"][1]
    return u


def cost(u):
    return (u[0] * 4 + u[1] * 20) / 1e6


def jobs_for(judge, items, done):
    return [(it, k) for it in items for k in range(RUNS) if (it["key"], judge, k) not in done]


def run_codex(model, items, done):
    jobs = jobs_for(model, items, done)
    stats = {"jobs": len(jobs), "fail": 0}

    def one(job):
        it, k = job
        try:
            out = llm.call(model, prompt_of(it), tag=f"judge{k}")
        except Exception as e:
            stats["fail"] += 1
            return {"key": it["key"], "judge": model, "run": k, "raw": f"error: {e}", "parsed": None}
        return {"key": it["key"], "judge": model, "run": k, "raw": out, "parsed": parse(out)}

    with ThreadPoolExecutor(6) as ex:
        buf = []
        for i, r in enumerate(ex.map(one, jobs)):
            buf.append(r)
            if len(buf) >= 20:
                write(buf); buf = []
            if (i + 1) % 50 == 0:
                print(model, i + 1, "/", len(jobs), flush=True)
        write(buf)
    print(model, "done", stats, flush=True)
    return stats


def run_claude(items, done, cap):
    import anthropic
    client = anthropic.Anthropic()
    jobs = jobs_for(CLAUDE, items, done)
    usage = spent()
    start = list(usage)
    stats = {"jobs": len(jobs), "fail": 0, "skipped_cap": 0}
    lock = threading.Lock()

    def one(job):
        it, k = job
        with lock:
            if cost(usage) >= cap:
                stats["skipped_cap"] += 1
                return None
        try:
            m = client.messages.create(model=CLAUDE, max_tokens=4000,
                                       messages=[{"role": "user", "content": prompt_of(it)}],
                                       output_config={"effort": "low"})
        except Exception as e:
            stats["fail"] += 1
            print("claude error", type(e).__name__, str(e)[:200], flush=True)
            return None  # not written, so a re-run retries it
        with lock:
            usage[0] += m.usage.input_tokens; usage[1] += m.usage.output_tokens
        t = "" if m.stop_reason == "refusal" else next((b.text for b in m.content if b.type == "text"), "")
        r = {"key": it["key"], "judge": CLAUDE, "run": k, "raw": t or m.stop_reason, "parsed": parse(t),
             "usage": [m.usage.input_tokens, m.usage.output_tokens]}
        write([r])
        return r

    with ThreadPoolExecutor(8) as ex:
        list(ex.map(one, jobs))
    run_u = [usage[0] - start[0], usage[1] - start[1]]
    print(f"claude done {stats}; this run tokens in/out {run_u} cost ${cost(run_u):.2f}; "
          f"cumulative tokens {usage} cost ${cost(usage):.2f}", flush=True)
    return stats


def run_all(cap):
    items = [it for it in json.load(open(ITEMS)) if not it["reuse"]]
    done = done_keys()
    with ThreadPoolExecutor(4) as ex:
        futs = {CLAUDE: ex.submit(run_claude, items, done, cap)}
        for m in GPT:
            futs[m] = ex.submit(run_codex, m, items, done)
        for j, f in futs.items():
            print(j, f.result())


# ------------------------------------------------------------------ analysis
def load_rows():
    rows = collections.defaultdict(dict)  # (key, judge) -> {run: parsed}
    for p in (RAW_OLD, RAW):  # old first; extra never overwrites an existing (key, judge, run)
        for line in open(p):
            r = json.loads(line)
            if r["judge"] not in JUDGES:
                continue
            d = rows[(r["key"], r["judge"])]
            if r["run"] not in d:
                d[r["run"]] = parse(r["raw"]) if isinstance(r["raw"], str) else None
    return {k: [v[i] for i in sorted(v)] for k, v in rows.items()}


def outcome(rows, key, facts, j):
    runs = rows.get((key, j), [])
    fv = [judge_vote(runs, f) for f in facts]
    if all(v == "ok" for v in fv):
        return "correct"
    if any(v == "bad" for v in fv):
        return "incorrect"
    return "undecided"


def main_analyze():
    advs = {a["id"]: a for a in json.load(open(os.path.join(ROOT, "data", "advisories.json")))}
    crit = {a: [u["id"] for u in d["units"] if u["critical"]] for a, d in advs.items()}
    rows = load_rows()
    items = json.load(open(ITEMS))
    out = []
    P = lambda s="": out.append(s)
    P("LLM-panel judgements on new messages (same prompt/settings as src/judge.py). Swahili (sw) and Luganda (lg).")
    P("Per judge, TRUE majority of 3 runs per critical fact: ok >=2 correct; bad >=2 wrong/missing; else undecided.")
    P("correct = all critical facts ok | incorrect = any fact bad | declared = solver referral (not judged) | "
      "undecided = rest. Counts out of all 60 advisories; cond = correct / sent.")
    P(f"Items: {len(items)} unique (lang, adv, text); {sum(it['reuse'] for it in items)} reuse existing judgements "
      f"from results/judge_raw.jsonl (not re-judged).")
    oc = collections.Counter()
    for it in items:
        for o in it["origins"]:
            oc[(o["set"], o.get("cell") or o["model"], o["B"], it["lang"], it["reuse"])] += 1
    for k, v in sorted(oc.items(), key=str):
        P(f"  origin {k[0]:13s} {k[1]:12s} B={k[2]} {k[3]} reuse={k[4]}: {v}")

    # availability over all extra items and A/D items
    P(); P("Run-parse availability per judge (extra items): rows present / parsed / expected (items x 3)")
    for j in JUDGES:
        pres = sum(len(rows.get((it["key"], j), [])) for it in items)
        pars = sum(1 for it in items for p in rows.get((it["key"], j), []) if p)
        rec = sum(1 for it in items for p in rows.get((it["key"], j), []) if p and p.get("recovered"))
        P(f"  {j:16s} {pres}/{pars}/{RUNS*len(items)} (regex-recovered {rec})")

    # (a) 2x2
    P(); P("(a) Semantic 2x2 at B=160 (bank x gate).")
    for c in "ABCD":
        P(f"  {c}: {CELL_DESC[c]}  [{CELLS[c][0]} model {CELLS[c][1:]}]")
    res = {}  # (cell, lang, judge) -> {adv: outcome}
    for c, (f, me, mo) in CELLS.items():
        for r in recs(f, me, mo):
            for j in JUDGES:
                o = "declared" if r.get("fallback") else outcome(rows, key_of(r["lang"], r["adv"], r["text"]), crit[r["adv"]], j)
                res.setdefault((c, r["lang"], j), {})[r["adv"]] = o
    for l in ("lg", "sw"):
        P(); P(f"  --- {l} ---")
        P(f"  {'judge':16s} " + " | ".join(f"{c}: cor/inc/dec/und  cond" for c in "ABCD"))
        for j in JUDGES:
            cells = []
            for c in "ABCD":
                d = res[(c, l, j)]
                n = collections.Counter(d.values())
                sent = len(d) - n["declared"]
                cells.append(f"{c}: {n['correct']:2d}/{n['incorrect']:2d}/{n['declared']:2d}/{n['undecided']:2d} "
                             f"{(n['correct']/sent if sent else 0):4.0%}")
            P(f"  {j:16s} " + " | ".join(cells))
        P(f"  (n advisories per cell: " + ", ".join(f"{c}={len(res[(c, l, CLAUDE)])}" for c in "ABCD") + ")")
    P(); P("  Effects on correct count (X - Y), with paired advisory flips: c->i = correct in Y, incorrect in X;")
    P("  i->c = incorrect in Y, correct in X; c->other / other->c = to/from declared or undecided.")
    for name, X, Y in (("gate | GPT-5.5 bank (B-A)", "B", "A"), ("gate | pooled bank (D-C)", "D", "C"),
                       ("pool | no gate (C-A)", "C", "A"), ("pool | gate (D-B)", "D", "B")):
        for l in ("lg", "sw"):
            for j in JUDGES:
                x, y = res[(X, l, j)], res[(Y, l, j)]
                cx = sum(v == "correct" for v in x.values()); cy = sum(v == "correct" for v in y.values())
                fl = collections.Counter()
                for a in set(x) & set(y):
                    if y[a] == "correct" and x[a] == "incorrect": fl["c->i"] += 1
                    elif y[a] == "incorrect" and x[a] == "correct": fl["i->c"] += 1
                    elif y[a] == "correct" and x[a] != "correct": fl["c->other"] += 1
                    elif y[a] != "correct" and x[a] == "correct": fl["other->c"] += 1
                P(f"  {name:26s} {l} {j:16s} {cx - cy:+3d} ({cy}->{cx})  c->i {fl['c->i']}  i->c {fl['i->c']}  "
                  f"c->other {fl['c->other']}  other->c {fl['other->c']}")

    # (b) content-aware retry
    P(); P("(b) Content-aware retry: final messages whose text differs from the first attempt.")
    P("  per model x B x lang: n changed; lexical checker complete; per judge correct/incorrect/undecided;")
    P("  panel row 'GPT-maj' = fact bad if >=2 of 3 GPT judges vote bad, ok if >=2 vote ok.")
    flagged = []
    for m in RETRY_MODELS:
        for B in RETRY_B:
            for l in ("lg", "sw"):
                rs = [r for r in changed_retry(m, B) if r["lang"] == l]
                if not rs:
                    P(f"  {m:11s} B={B} {l}: n=0"); continue
                lex = sum(bool(r.get("complete_delivered")) for r in rs)
                parts = []
                for j in JUDGES + ["GPT-maj"]:
                    n = collections.Counter()
                    for r in rs:
                        k = key_of(l, r["adv"], r["text"])
                        if j == "GPT-maj":
                            fv = []
                            for f in crit[r["adv"]]:
                                vs = [judge_vote(rows.get((k, g), []), f) for g in GPT]
                                fv.append("bad" if vs.count("bad") >= 2 else "ok" if vs.count("ok") >= 2 else None)
                            n["correct" if all(v == "ok" for v in fv) else "incorrect" if "bad" in fv else "undecided"] += 1
                        else:
                            n[outcome(rows, k, crit[r["adv"]], j)] += 1
                    parts.append(f"{j}: {n['correct']}/{n['incorrect']}/{n['undecided']}")
                P(f"  {m:11s} B={B} {l}: n={len(rs):2d} lex-complete={lex:2d} | " + " | ".join(parts))
                for r in rs:
                    k = key_of(l, r["adv"], r["text"])
                    for f in crit[r["adv"]]:
                        gv = [judge_vote(rows.get((k, g), []), f) for g in GPT]
                        cv = judge_vote(rows.get((k, CLAUDE), []), f)
                        if gv.count("bad") >= 2 or cv == "bad":
                            reason = ""
                            for p in rows.get((k, CLAUDE), [])[:1]:
                                for x in (p or {}).get("facts", []):
                                    if str(x.get("id")) == f:
                                        reason = f"[{x.get('verdict')}] {x.get('reason', '')}"
                            ftxt = next(u["text"] for u in advs[r["adv"]]["units"] if u["id"] == f)
                            flagged.append((r["adv"], l, m, B, f, ftxt, f"GPT bad {gv.count('bad')}/3", f"Claude {cv}",
                                            reason, r["text"]))
    P(); P(f"  Flagged facts (majority of GPT judges OR Claude says wrong/missing): {len(flagged)}")
    for a, l, m, B, f, ftxt, g, c, reason, text in flagged:
        P(f"  - {a} {l} {m} B={B} {f} ('{ftxt[:70]}'): {g}, {c}. Claude run0: {reason[:160]}")
        P(f"      SMS: {text}")
    txt = "\n".join(out)
    open(OUT, "w").write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "items":
        build_items()
    elif cmd == "run":
        run_all(float(sys.argv[2]) if len(sys.argv) > 2 else 5.0)
    elif cmd == "analyze":
        main_analyze()
