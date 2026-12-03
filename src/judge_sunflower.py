"""LLM-panel judgements (same prompt, judges and verdict rule as src/judge.py / src/judge_extra.py)
on Sunflower-Qwen3.5-9B's free-form prompt messages at B=160, Swahili and Luganda (60 + 60).

usage:
  python src/judge_sunflower.py items            # build data/judge_items_sunflower.json
  python src/judge_sunflower.py run [CAP_USD]    # all four judges in parallel, 3 runs each (resumable)
  python src/judge_sunflower.py analyze          # results/judge_sunflower_summary.txt
Output: results/judge_raw_sunflower.jsonl (one line per item x judge x run)
"""
import collections, json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import judge_extra as je
from judge_extra import key_of, JUDGES, CLAUDE, GPT, outcome
from analyze_judge import judge_vote

ROOT = je.ROOT
RES = je.RES
ITEMS = os.path.join(ROOT, "data", "judge_items_sunflower.json")
RAW = os.path.join(RES, "judge_raw_sunflower.jsonl")
OUT = os.path.join(RES, "judge_sunflower_summary.txt")
je.ITEMS, je.RAW = ITEMS, RAW  # redirect judge_extra's item/raw files; done_keys still reads judge_raw.jsonl
WRITER = "sunflower-9b"
COMPARE = [  # (label, results file, method, model): systems with existing judgements, same cell (B=160)
    ("GPT-6.1-sol free-form", "llm_gpt-6.1-sol.jsonl", "prompt", "gpt-6.1-sol"),
    ("Gemma 3 4B free-form", "llm_gemma3-4b.jsonl", "prompt", "gemma3-4b"),
    ("Qwen3.5 4B free-form", "llm_qwen3.5-4b.jsonl", "prompt", "qwen3.5-4b"),
]


def build_items():
    advs = {a["id"]: a for a in json.load(open(os.path.join(ROOT, "data", "advisories.json")))}
    old = collections.Counter()
    for p in (je.RAW_OLD, je.RAW.replace("judge_raw_sunflower", "judge_raw_extra")):
        if os.path.exists(p):
            for line in open(p):
                r = json.loads(line)
                if r["judge"] in JUDGES:
                    old[r["key"]] += 1
    items = {}
    for r in je.recs(f"llm_{WRITER}.jsonl", "prompt", WRITER):
        k = key_of(r["lang"], r["adv"], r["text"])
        it = items.setdefault(k, {"key": k, "lang": r["lang"], "adv": r["adv"], "text": r["text"], "origins": []})
        it["origins"].append({"set": "sunflower", "model": WRITER, "B": 160, "lexical_complete": r["complete_delivered"]})
    out = []
    for it in items.values():
        it["facts"] = [{"id": u["id"], "text": u["text"]} for u in advs[it["adv"]]["units"] if u["critical"]]
        it["reuse"] = old[it["key"]] > 0
        it["reuse_rows"] = old[it["key"]]
        out.append(it)
    json.dump(out, open(ITEMS, "w"), ensure_ascii=False, indent=1)
    print(len(out), "items;", sum(it["reuse"] for it in out), "reuse existing judgements;",
          collections.Counter(it["lang"] for it in out))


def load_rows():
    rows = collections.defaultdict(dict)
    for p in (je.RAW_OLD, os.path.join(RES, "judge_raw_extra.jsonl"), RAW):
        if not os.path.exists(p):
            continue
        for line in open(p):
            r = json.loads(line)
            if r["judge"] not in JUDGES:
                continue
            d = rows[(r["key"], r["judge"])]
            if r["run"] not in d:
                d[r["run"]] = je.parse(r["raw"]) if isinstance(r["raw"], str) else None
    return {k: [v[i] for i in sorted(v)] for k, v in rows.items()}


def main_analyze():
    advs = {a["id"]: a for a in json.load(open(os.path.join(ROOT, "data", "advisories.json")))}
    crit = {a: [u["id"] for u in d["units"] if u["critical"]] for a, d in advs.items()}
    rows = load_rows()
    items = json.load(open(ITEMS))
    out = []
    P = lambda s="": out.append(s)
    P("LLM-panel judgements on Sunflower-Qwen3.5-9B free-form prompt messages at B=160 (same prompt and settings as "
      "src/judge.py). Swahili (sw) and Luganda (lg).")
    P("Per judge, TRUE majority of 3 runs per critical fact: ok >=2 correct; bad >=2 wrong/missing; else undecided.")
    P("correct = all critical facts ok | incorrect = any fact bad | undecided = rest. Counts out of all 60 advisories "
      "per language (every message is sent; nothing is declared). 'judged'/'not judged' marks systems with no panel rows.")
    P("Note: the judge prompt asks whether numbers are RIGHT, not whether they are digits; number words can be judged correct.")
    P(f"Items: {len(items)} unique (lang, adv, text); {sum(it['reuse'] for it in items)} reuse existing judgements.")
    P(); P("Run-parse availability per judge: rows present / parsed / expected (items x 3)")
    for j in JUDGES:
        pres = sum(len(rows.get((it["key"], j), [])) for it in items)
        pars = sum(1 for it in items for p in rows.get((it["key"], j), []) if p)
        P(f"  {j:16s} {pres} / {pars} / {3*len(items)}")
    systems = [("Sunflower 9B free-form", f"llm_{WRITER}.jsonl", "prompt", WRITER)] + COMPARE
    P(); P("Per judge and system, counts of 60 advisories per language: correct / incorrect / undecided  (lexical: checker-complete in language)")
    import check
    res = {}
    for name, f, me, mo in systems:
        rs = je.recs(f, me, mo)
        for l in ("sw", "lg"):
            rl = [r for r in rs if r["lang"] == l]
            lex = sum(bool(r["complete_delivered"]) and not check.wrong_language(r["text"], l) for r in rl)
            wl = sum(check.wrong_language(r["text"], l) for r in rl)
            parts = []
            for j in JUDGES:
                n = collections.Counter()
                judged = 0
                for r in rl:
                    k = key_of(l, r["adv"], r["text"])
                    if rows.get((k, j)):
                        judged += 1
                    o = outcome(rows, k, crit[r["adv"]], j)
                    n[o] += 1
                    res[(name, l, j, r["adv"])] = o
                tag = "" if judged == len(rl) else f" (judged {judged}/{len(rl)})"
                parts.append(f"{j}: {n['correct']:2d}/{n['incorrect']:2d}/{n['undecided']:2d}{tag}")
            P(f"  {name:24s} {l} n={len(rl)} lex-complete={lex:2d} wrong-lang={wl:2d} | " + " | ".join(parts))
    # Sunflower: per-judge detail and flagged words
    P(); P("Sunflower 9B: flagged facts (majority of GPT judges OR Claude says wrong/missing), with lexical outcome")
    words = collections.Counter()
    nflag = 0
    for it in sorted(items, key=lambda x: (x["lang"], x["adv"])):
        k = it["key"]
        flags = []
        for f in crit[it["adv"]]:
            gv = [judge_vote(rows.get((k, g), []), f) for g in GPT]
            cv = judge_vote(rows.get((k, CLAUDE), []), f)
            if gv.count("bad") >= 2 or cv == "bad":
                reason = ""
                for p in rows.get((k, CLAUDE), [])[:1]:
                    for x in (p or {}).get("facts", []):
                        if str(x.get("id")) == f:
                            reason = f"[{x.get('verdict')}] {x.get('reason', '')}"
                ftxt = next(u["text"] for u in advs[it["adv"]]["units"] if u["id"] == f)
                flags.append((f, ftxt, gv.count("bad"), cv, reason))
        for j in JUDGES:
            for p in rows.get((k, j), []):
                for w in (p or {}).get("wrong_words", []) or []:
                    if isinstance(w, dict) and w.get("word"):
                        words[(it["lang"], str(w.get("word")).lower(), str(w.get("meaning", ""))[:40], str(w.get("intended", ""))[:40])] += 1
        if flags:
            nflag += 1
            lex = it["origins"][0]["lexical_complete"]
            P(f"  - {it['adv']} {it['lang']} lexical-complete={lex}: " + "; ".join(
                f"{f} ('{ft[:60]}') GPT bad {g}/3, Claude {c}. Claude run0: {r[:140]}" for f, ft, g, c, r in flags))
            P(f"      SMS: {it['text']}")
    P(f"  Messages with any flagged fact: {nflag} of {len(items)}")
    P(); P("Wrong words listed by judges (lang, word, meaning, intended): count over judge runs, top 40")
    for (l, w, m, i), c in words.most_common(40):
        P(f"  {l} {w!r:28s} meaning={m!r:30s} intended={i!r:30s} x{c}")
    # in-language and fluency, Sunflower, per judge
    P(); P("Sunflower 9B: judge-reported in_language rate and mean fluency (1-5), majority/mean over parsed runs")
    for l in ("sw", "lg"):
        for j in JUDGES:
            inl, fl, n = 0, [], 0
            for it in items:
                if it["lang"] != l:
                    continue
                ps = [p for p in rows.get((it["key"], j), []) if p]
                if not ps:
                    continue
                n += 1
                v = [p.get("in_language") for p in ps]
                inl += sum(x is True for x in v) * 2 > len(v)
                fl += [float(p["fluency"]) for p in ps if isinstance(p.get("fluency"), (int, float))]
            P(f"  {l} {j:16s} in_language {inl}/{n}  fluency mean {sum(fl)/len(fl) if fl else float('nan'):.2f}")
    txt = "\n".join(out)
    open(OUT, "w").write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "items":
        build_items()
    elif cmd == "run":
        je.run_all(float(sys.argv[2]) if len(sys.argv) > 2 else 5.0)
    elif cmd == "analyze":
        main_analyze()
