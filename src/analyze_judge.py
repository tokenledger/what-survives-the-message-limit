"""Calibrate the LLM review panel against hand labels, measure agreement, summarise its review."""
import collections, json, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(__file__))
import judge, analyze

ITEMS = {it["key"]: it for it in json.load(open(judge.ITEMS))}


def load():
    rows = collections.defaultdict(list)  # (key, judge) -> [parsed per run]
    for line in open(judge.RAW):
        r = json.loads(line)
        rows[(r["key"], r["judge"])].append(judge.parse(r["raw"]) if isinstance(r["raw"], str) else None)
    return rows


def verdict(parsed, fact_id):
    if not parsed:
        return None
    for f in parsed.get("facts", []):
        if str(f.get("id")) == fact_id:
            v = str(f.get("verdict", "")).lower()
            return v if v in ("correct", "wrong", "missing", "unsure") else None
    return None


RUNS = 3


def judge_vote(runs, fact_id):
    """TRUE majority of three runs: 'ok' if at least 2 of the 3 runs say correct, 'bad' if at least 2
    say wrong or missing, otherwise None (undecided: unsure, unparsed or missing runs count against
    a verdict, never for one)."""
    vs = [verdict(p, fact_id) for p in runs]
    ok = sum(v == "correct" for v in vs)
    bad = sum(v in ("wrong", "missing") for v in vs)
    if ok >= 2:
        return "ok"
    if bad >= 2:
        return "bad"
    return None


def run_consistency(runs, fact_id):
    """All three runs parsed and gave the same (non-None) verdict for this fact."""
    vs = [verdict(p, fact_id) for p in runs]
    return len(vs) == RUNS and None not in vs and len(set(vs)) == 1


def availability(runs, fact_id):
    """(runs present, runs parsed, runs with a verdict for this fact)."""
    return len(runs), sum(1 for p in runs if p), sum(1 for p in runs if verdict(p, fact_id) is not None)


def current_audit_labels():
    """Labels are read from the audit files at analysis time (not from the snapshot in judge_items.json),
    so a re-adjudicated case (e.g. H15 'akalagala' -> uncertain) is reflected without re-running judges."""
    import hashlib
    lab = {}
    for f in ("audit_negatives.json", "audit_positives.json"):
        for x in json.load(open(os.path.join(analyze.RES, f))):
            key = hashlib.sha1(f"{x['lang']}|{x['adv']}|{x['text']}".encode()).hexdigest()[:12]
            lab[(key, x["unit"])] = x["label"]
    return lab


def gold_cases():
    """(key, unit, gold) for decidable audit labels: present-and-correct=ok, error=bad."""
    out = []
    lab = current_audit_labels()
    for it in ITEMS.values():
        for o in it["origins"]:
            if o["set"] != "audit":
                continue
            label = lab.get((it["key"], o["unit"]), o["label"])
            g = {"checker_miss": "ok", "correct_accept": "ok", "true_error": "bad", "false_accept": "bad"}.get(label)
            if g:
                out.append((it["key"], o["unit"], g))
    return out


def fleiss_kappa(table):
    """table: n_items x n_categories counts (same number of raters per item)."""
    t = np.array(table, dtype=float)
    n = t.sum(1)[0]
    p = t.sum(0) / t.sum()
    P = ((t * (t - 1)).sum(1)) / (n * (n - 1))
    Pbar, Pe = P.mean(), (p ** 2).sum()
    return (Pbar - Pe) / (1 - Pe) if Pe < 1 else float("nan")


SYSTEMS = [  # (name, results file, method, model)
    ("lexical-assembly", "solvers.jsonl", "exact", "-"),
    ("semantic-filtered-assembly", "solvers_union-gated.jsonl", "exact", "alts:union-gated"),
    ("gpt61-freeform", "llm_gpt-6.1-sol.jsonl", "prompt", "gpt-6.1-sol"),
]


def per_system(rows, judges):
    """Per judge and system, outcomes per ALL 60 advisories per language at B=160:
    correct-sent (every critical fact voted ok by a true majority of 3 runs), incorrect-sent (any fact
    voted bad), declared (fallback sent; not judged), undecided (sent, no fact bad, some fact without a
    majority, including unparsed runs). Also the conditional rate among judged messages with all 3 runs
    parsed, as reported before."""
    import hashlib
    advs = {a["id"]: a for a in json.load(open(os.path.join(analyze.ROOT, "data", "advisories.json")))}
    out = ["Per-judge outcomes per all 60 advisories (B=160), TRUE majority of 3 runs per fact "
           "(ok: >=2 correct; bad: >=2 wrong/missing; else undecided).",
           "correct = all critical facts ok | incorrect = any fact bad | declared = referral sent (not judged) | "
           "undecided = sent, no fact bad, some fact without majority. 'cond' = correct / (sent messages with all 3 runs parsed)."]
    for name, f, me, mo in SYSTEMS:
        recs = [json.loads(l) for l in open(os.path.join(analyze.RES, f))]
        recs = [r for r in recs if r["B"] == 160 and r["method"] == me and r["model"] == mo and r["lang"] in ("sw", "lg")]
        for j in judges:
            cells = []
            for l in ("sw", "lg"):
                c = collections.Counter()
                cond_n = cond_ok = 0
                for r in [r for r in recs if r["lang"] == l]:
                    if r.get("fallback"):
                        c["declared"] += 1
                        continue
                    key = hashlib.sha1(f"{l}|{r['adv']}|{r['text']}".encode()).hexdigest()[:12]
                    facts = [u["id"] for u in advs[r["adv"]]["units"] if u["critical"]]
                    runs = rows.get((key, j), [])
                    fv = [judge_vote(runs, fid) for fid in facts]
                    if all(v == "ok" for v in fv):
                        c["correct"] += 1
                    elif any(v == "bad" for v in fv):
                        c["incorrect"] += 1
                    else:
                        c["undecided"] += 1
                    if len(runs) == RUNS and all(runs):
                        cond_n += 1; cond_ok += all(v == "ok" for v in fv)
                n = sum(c.values())
                cells.append(f"{l}: correct {c['correct']}/{n} incorrect {c['incorrect']} declared {c['declared']} "
                             f"undecided {c['undecided']} | cond {cond_ok}/{cond_n}" + (f"={cond_ok/cond_n:.0%}" if cond_n else ""))
            out.append(f"{name:28s} {j:16s} " + " || ".join(cells))
    txt = "\n".join(out)
    print(txt)
    open(os.path.join(analyze.RES, "judge_per_system.txt"), "w").write(txt + "\n")


def main():
    rows = load()
    judges = sorted({j for _, j in rows})
    gold = gold_cases()
    print(f"calibration cases: {len(gold)} ({sum(g=='bad' for *_, g in gold)} errors)")
    calib = {}
    for j in judges:
        tp = fn = tn = fp = abst = cons = n = 0
        av = [0, 0, 0]
        for key, unit, g in gold:
            runs = rows.get((key, j), [])
            v = judge_vote(runs, unit)
            n += 1; cons += run_consistency(runs, unit)
            for i, x in enumerate(availability(runs, unit)):
                av[i] += x
            if v is None:
                abst += 1
            elif g == "bad":
                tp += v == "bad"; fn += v == "ok"
            else:
                tn += v == "ok"; fp += v == "bad"
        acc = (tp + tn) / max(1, tp + tn + fp + fn)
        calib[j] = {"acc": acc, "err_recall": tp / max(1, tp + fn), "ok_recall": tn / max(1, tn + fp),
                    "abstain": abst / n, "run_consistency": cons / n, "n": n, "tp": tp, "fn": fn, "tn": tn, "fp": fp,
                    "undecided": abst, "consistent": cons, "runs_present": av[0], "runs_parsed": av[1], "runs_with_verdict": av[2]}
        print(f"{j:16s} acc={acc:.2f} ({tp+tn}/{tp+tn+fp+fn}) catches-errors={calib[j]['err_recall']:.2f} ({tp}/{tp+fn}) "
              f"accepts-correct={calib[j]['ok_recall']:.2f} ({tn}/{tn+fp}) undecided={abst}/{n} "
              f"same-verdict-all-3-runs={cons}/{n}={calib[j]['run_consistency']:.2f} "
              f"runs present/parsed/with-verdict={av[0]}/{av[1]}/{av[2]} of {RUNS*n}")
    # panel majority on calibration
    def panel(key, unit, js):
        vs = [judge_vote(rows.get((key, j), []), unit) for j in js]
        ok, bad = vs.count("ok"), vs.count("bad")
        return None if ok == bad else ("ok" if ok > bad else "bad")
    for name, js in (("panel-all", judges), ("panel-GPT", [j for j in judges if j.startswith("gpt")]),
                     ("panel-open", [j for j in judges if not j.startswith("gpt")])):
        if not js:
            continue
        res = [(panel(k, u, js), g) for k, u, g in gold]
        dec = [(p, g) for p, g in res if p]
        acc = sum(p == g for p, g in dec) / max(1, len(dec))
        er = [p for p, g in dec if g == "bad"]
        print(f"{name:16s} acc={acc:.2f} on {len(dec)}/{len(res)} decided; catches-errors {sum(p=='bad' for p in er)}/{sum(g=='bad' for _,g in res)}")
    # agreement: Fleiss kappa over judges' majority votes on all review facts
    table = []
    for it in ITEMS.values():
        for f in it["facts"]:
            vs = [judge_vote(rows.get((it["key"], j), []), f["id"]) for j in judges]
            if None in vs:
                continue
            table.append([vs.count("ok"), vs.count("bad")])
    if table:
        print(f"Fleiss kappa (ok/bad, {len(judges)} judges, {len(table)} facts): {fleiss_kappa(table):.2f}")
    # review: panel completeness per system x language
    summ = {}
    for it in ITEMS.values():
        for o in it["origins"]:
            if o["set"] != "review":
                continue
            fv = [panel(it["key"], f["id"], judges) for f in it["facts"]]
            sysname = ("Exact+gate (union)" if o.get("model") == "alts:union-gated" else "Exact solver") \
                if o["method"] == "exact" else "GPT-6.1-sol prompt"
            d = summ.setdefault((sysname, it["lang"]), {"n": 0, "complete": 0, "any_bad": 0, "undecided": 0, "flu": []})
            d["n"] += 1
            d["complete"] += all(v == "ok" for v in fv)
            d["any_bad"] += any(v == "bad" for v in fv)
            d["undecided"] += (None in fv) and not any(v == "bad" for v in fv)
            fl = [p.get("fluency") for j in judges for p in rows.get((it["key"], j), []) if p and isinstance(p.get("fluency"), (int, float))]
            if fl:
                d["flu"].append(np.mean(fl))
    for (s, l), d in sorted(summ.items()):
        print(f"{s:20s} {l} n={d['n']} panel-complete={d['complete']/d['n']:.2f} any-fact-flagged={d['any_bad']/d['n']:.2f} "
              f"undecided={d['undecided']/d['n']:.2f} fluency={np.mean(d['flu']):.2f}")
    per_system(rows, judges)
    # most-flagged wrong words (triage list for native speakers)
    ww = collections.Counter()
    for (key, j), runs in rows.items():
        for p in runs:
            for w in (p or {}).get("wrong_words", []) or []:
                if isinstance(w, dict) and w.get("word"):
                    ww[(ITEMS[key]["lang"], str(w["word"]).lower())] += 1
    print("most-flagged words:", ww.most_common(15))
    json.dump({"calibration": calib}, open(os.path.join(analyze.RES, "judge_calibration.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
