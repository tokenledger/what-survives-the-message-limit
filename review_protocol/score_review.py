"""Score the native-speaker review: agreement, adjudication queue, per-system error rates,
audit-case resolution and LLM-judge accuracy against human gold.

Inputs per language: two filled workbooks (the .xlsx sent to reviewers) or two pairs of CSVs
(<prefix>_facts.csv + <prefix>_messages.csv). Optional adjudication CSV with columns
lang,row,verdict (row = the 'Row' number in the Facts sheet).

  python expansion/step1_review/score_review.py \
      --lg filled/lg_r1.xlsx filled/lg_r2.xlsx --sw filled/sw_r1.xlsx filled/sw_r2.xlsx \
      [--adjudication adjudicated.csv] [--out out_dir] [--part A|AB]

Writes <out>/report.md, <out>/disputed_<lang>.csv (rows for the adjudicator) and <out>/gold_<lang>.csv.
Read-only on the project: reads results/annotation_key.json, results/audit_*.json,
data/judge_items*.json, results/judge_raw*.jsonl.
"""
import argparse, collections, csv, hashlib, json, math, os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)   # repo root: review_protocol/ sits one level down
RES, DATA = os.path.join(ROOT, "results"), os.path.join(ROOT, "data")
VERDICTS = ("correct", "wrong", "missing", "unsure")
SYSTEMS = ("exact-gated", "gpt-6.1-sol", "audit", "exact-ungated", "alert-exact")
JUDGE_RAW = ("judge_raw.jsonl", "judge_raw_extra.jsonl")


# ---------- reading ----------
def _norm_verdict(v):
    v = str(v or "").strip().lower()
    return v if v in VERDICTS else None


def _nat(v):
    try:
        x = int(float(str(v).strip()))
        return x if 1 <= x <= 5 else None
    except ValueError:
        return None


def read_sheet(path):
    """-> (facts {row: dict}, nat {message_id: int|None}) from an .xlsx or a *_facts.csv prefix."""
    facts, nat = {}, {}
    if path.endswith(".xlsx"):
        from openpyxl import load_workbook
        wb = load_workbook(path, data_only=True)
        frows = [list(r) for r in wb["Facts"].iter_rows(min_row=2, values_only=True)]
        mrows = [list(r) for r in wb["Messages"].iter_rows(min_row=2, values_only=True)]
    else:
        pre = path[:-len("_facts.csv")] if path.endswith("_facts.csv") else path
        frows = list(csv.reader(open(pre + "_facts.csv", encoding="utf-8-sig")))[1:]
        mrows = list(csv.reader(open(pre + "_messages.csv", encoding="utf-8-sig")))[1:]
    for r in frows:
        if r[0] in (None, "ex") or r[2] in (None, "M000"):
            continue
        facts[int(r[0])] = {"part": r[1], "mid": r[2], "fact": r[3], "sms": r[4],
                            "v": _norm_verdict(r[5]), "ww": (r[6] or "").strip() if r[6] else "",
                            "comment": r[7] or ""}
    for r in mrows:
        if r[1] in (None, "M000"):
            continue
        nat[r[1]] = _nat(r[3])
    return facts, nat


# ---------- statistics ----------
def cohen_kappa(a, b, cats):
    n = len(a)
    if n == 0:
        return float("nan")
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = collections.Counter(a), collections.Counter(b)
    pe = sum(ca[c] * cb[c] for c in cats) / n ** 2
    return float("nan") if pe == 1 else (po - pe) / (1 - pe)


def weighted_kappa(a, b, k=5):
    """Quadratic-weighted kappa for ratings 1..k."""
    n = len(a)
    if n == 0:
        return float("nan")
    w = lambda i, j: (i - j) ** 2 / (k - 1) ** 2
    ca, cb = collections.Counter(a), collections.Counter(b)
    obs = sum(w(x, y) for x, y in zip(a, b)) / n
    exp = sum(ca[i] * cb[j] * w(i, j) for i in range(1, k + 1) for j in range(1, k + 1)) / n ** 2
    return float("nan") if exp == 0 else 1 - obs / exp


def kripp_alpha_interval(a, b):
    """Krippendorff's alpha, interval metric, two coders, no missing values."""
    vals = list(a) + list(b)
    n = len(vals)
    if n < 2:
        return float("nan")
    do = sum((x - y) ** 2 for x, y in zip(a, b)) * 2 / n  # pairable values within units
    de = sum((x - y) ** 2 for x in vals for y in vals) / (n * (n - 1))
    return float("nan") if de == 0 else 1 - do / de


def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def mcnemar_exact(b, c):
    """Two-sided exact McNemar p from discordant counts b, c."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def fmt(x, d=2):
    return "n/a" if x != x else f"{x:.{d}f}"


def pct(k, n):
    if n == 0:
        return "0/0"
    lo, hi = wilson(k, n)
    return f"{k}/{n} ({100 * k / n:.1f}%, 95% CI {100 * lo:.1f}-{100 * hi:.1f})"


# ---------- gold ----------
def gold_labels(lang, r1, r2, adj):
    """Agreeing reviewers -> gold; disagreement -> adjudicated verdict if given, else 'disputed'.
    'unsure' from both -> 'unsure'. One blank -> the other reviewer's verdict, flagged single."""
    gold = {}
    for row in sorted(set(r1) | set(r2)):
        a = r1.get(row, {}).get("v"); b = r2.get(row, {}).get("v")
        base = r1.get(row) or r2.get(row)
        if (lang, row) in adj:
            g, src = adj[(lang, row)], "adjudicated"
        elif a and b and a == b:
            g, src = a, "agree"
        elif a and b:
            g, src = "disputed", "disagree"
        elif a or b:
            g, src = a or b, "single"
        else:
            g, src = None, "blank"
        gold[row] = dict(base, gold=g, src=src, v1=a, v2=b)
    return gold


# ---------- judges ----------
def load_judges():
    items = json.load(open(os.path.join(DATA, "judge_items.json"))) + \
        json.load(open(os.path.join(DATA, "judge_items_extra.json")))
    by_text = {}
    for it in items:
        by_text.setdefault((it["lang"], it["text"]), it)
    runs = collections.defaultdict(list)  # (key, judge) -> [parsed]
    for f in JUDGE_RAW:
        p = os.path.join(RES, f)
        if not os.path.exists(p):
            continue
        seen = set()
        for line in open(p):
            r = json.loads(line)
            k = (r["key"], r["judge"], r["run"])
            if k in seen:
                continue
            seen.add(k)
            runs[(r["key"], r["judge"])].append(r.get("parsed"))
    return by_text, runs


def judge_vote(parsed_runs, fid):
    """Same rule as src/analyze_judge.py: ok if >=2 of 3 runs say correct, bad if >=2 wrong/missing."""
    vs = []
    for p in parsed_runs:
        v = None
        for f in (p or {}).get("facts", []) or []:
            if str(f.get("id")) == fid:
                v = _norm_verdict(f.get("verdict"))
        vs.append(v)
    ok = sum(v == "correct" for v in vs); bad = sum(v in ("wrong", "missing") for v in vs)
    return "ok" if ok >= 2 else "bad" if bad >= 2 else None


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lg", nargs=2, metavar=("R1", "R2"))
    ap.add_argument("--sw", nargs=2, metavar=("R1", "R2"))
    ap.add_argument("--adjudication")
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    ap.add_argument("--part", default="A", choices=("A", "AB"))
    ap.add_argument("--key", default=os.path.join(RES, "annotation_key.json"))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    key = json.load(open(args.key))
    adj = {}
    if args.adjudication:
        for r in csv.DictReader(open(args.adjudication, encoding="utf-8-sig")):
            v = _norm_verdict(r["verdict"])
            if v:
                adj[(r["lang"], int(r["row"]))] = v
    audit = {}
    for f in ("audit_negatives.json", "audit_positives.json"):
        for x in json.load(open(os.path.join(RES, f))):
            audit[(x["lang"], x["text"], x["unit_text"])] = x
    by_text, jruns = load_judges()
    judges = sorted({j for (_, j) in jruns})

    rep = ["# Native review report", "",
           f"Scope: Part {'A' if args.part == 'A' else 'A+B'}. Gold = both reviewers agree, else adjudicated, "
           "else 'disputed' (excluded from rates). Error = wrong or missing among decided facts "
           "(correct/wrong/missing); 'unsure' and 'disputed' are excluded and counted separately.", ""]
    jstats = {j: collections.Counter() for j in judges}
    for lang, paths in (("lg", args.lg), ("sw", args.sw)):
        if not paths:
            continue
        (f1, n1), (f2, n2) = read_sheet(paths[0]), read_sheet(paths[1])
        parts = ("A",) if args.part == "A" else ("A", "B")
        f1 = {k: v for k, v in f1.items() if v["part"] in parts}
        f2 = {k: v for k, v in f2.items() if v["part"] in parts}
        mids = {v["mid"] for v in f1.values()} | {v["mid"] for v in f2.values()}
        gold = gold_labels(lang, f1, f2, adj)
        rep += [f"## {'Luganda' if lang == 'lg' else 'Swahili'}", ""]

        # agreement
        both = [r for r in gold.values() if r["v1"] and r["v2"]]
        a, b = [r["v1"] for r in both], [r["v2"] for r in both]
        ab = ["ok" if x == "correct" else "err" if x in ("wrong", "missing") else "uns" for x in a]
        bb = ["ok" if x == "correct" else "err" if x in ("wrong", "missing") else "uns" for x in b]
        na = [(n1.get(m), n2.get(m)) for m in sorted(mids) if n1.get(m) and n2.get(m)]
        rep += ["**Inter-annotator agreement**", "",
                f"- Facts with both verdicts: {len(both)} of {len(gold)}",
                f"- Raw agreement (4 labels): {fmt(sum(x == y for x, y in zip(a, b)) / max(1, len(a)), 3)}; "
                f"Cohen's kappa: {fmt(cohen_kappa(a, b, VERDICTS), 3)}",
                f"- Collapsed correct / error / unsure kappa: {fmt(cohen_kappa(ab, bb, ('ok', 'err', 'uns')), 3)}",
                f"- Naturalness ({len(na)} messages rated by both): quadratic-weighted kappa "
                f"{fmt(weighted_kappa([x for x, _ in na], [y for _, y in na]), 3)}, Krippendorff alpha (interval) "
                f"{fmt(kripp_alpha_interval([x for x, _ in na], [y for _, y in na]), 3)}", ""]
        conf = collections.Counter(zip(a, b))
        rep += ["Confusion (rows reviewer 1, cols reviewer 2):", "",
                "| | " + " | ".join(VERDICTS) + " |", "|---" * (len(VERDICTS) + 1) + "|"]
        rep += [f"| {x} | " + " | ".join(str(conf[(x, y)]) for y in VERDICTS) + " |" for x in VERDICTS]
        rep += [""]

        # disputed queue + gold file
        disp = [(row, r) for row, r in gold.items() if r["gold"] == "disputed"]
        with open(os.path.join(args.out, f"disputed_{lang}.csv"), "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["lang", "row", "message_id", "fact", "sms", "reviewer1", "reviewer1_comment",
                        "reviewer2", "reviewer2_comment", "health_item", "verdict"])
            for row, r in disp:
                adv = key[lang].get(r["mid"], {}).get("adv") or ""
                w.writerow([lang, row, r["mid"], r["fact"], r["sms"], r["v1"], f1.get(row, {}).get("comment", ""),
                            r["v2"], f2.get(row, {}).get("comment", ""), "yes" if adv.startswith("H") else "no", ""])
        with open(os.path.join(args.out, f"gold_{lang}.csv"), "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["row", "message_id", "system", "adv", "fact", "gold", "source", "reviewer1", "reviewer2"])
            for row, r in sorted(gold.items()):
                k = key[lang].get(r["mid"], {})
                w.writerow([row, r["mid"], k.get("system"), k.get("adv"), r["fact"], r["gold"], r["src"], r["v1"], r["v2"]])
        rep += [f"Disputed facts awaiting adjudication: {len(disp)} "
                f"({sum(1 for _, r in disp if (key[lang].get(r['mid'], {}).get('adv') or '').startswith('H'))} health) "
                f"-> `disputed_{lang}.csv`", ""]

        # per-system rates
        rep += ["**Per-system fact outcomes (human gold)**", "",
                "| System | Messages | Facts | Correct | Wrong | Missing | Unsure | Disputed | Fact error rate | Messages all-correct |",
                "|---|---|---|---|---|---|---|---|---|---|"]
        msg_ok = collections.defaultdict(dict)  # system -> adv -> bool|None
        for s in SYSTEMS:
            rows = [r for r in gold.values() if key[lang].get(r["mid"], {}).get("system") == s]
            if not rows:
                continue
            c = collections.Counter(r["gold"] for r in rows)
            dec = c["correct"] + c["wrong"] + c["missing"]
            per_msg = collections.defaultdict(list)
            for r in rows:
                per_msg[r["mid"]].append(r["gold"])
            ok_msgs = 0; decided_msgs = 0
            for mid, gs in per_msg.items():
                adv = key[lang][mid]["adv"]
                if any(g in ("wrong", "missing") for g in gs):
                    decided_msgs += 1; msg_ok[s][adv] = False
                elif all(g == "correct" for g in gs):
                    decided_msgs += 1; ok_msgs += 1; msg_ok[s][adv] = True
                else:
                    msg_ok[s][adv] = None
            rep.append(f"| {s} | {len(per_msg)} | {len(rows)} | {c['correct']} | {c['wrong']} | {c['missing']} | "
                       f"{c['unsure']} | {c['disputed']} | {pct(c['wrong'] + c['missing'], dec)} | {pct(ok_msgs, decided_msgs)} |")
        rep += ["", "'audit' = author-labelled undecided/error cases (a stratum, not a random sample); "
                "do not pool it with the systems."]
        g, f = msg_ok.get("exact-gated", {}), msg_ok.get("gpt-6.1-sol", {})
        paired = [adv for adv in g if adv in f and g[adv] is not None and f[adv] is not None]
        bb_ = sum(g[x] and not f[x] for x in paired); cc_ = sum(f[x] and not g[x] for x in paired)
        rep += ["", f"Paired message-level comparison on {len(paired)} advisories decided for both: semantic-filtered "
                f"assembly correct & GPT-6.1-sol not = {bb_}; reverse = {cc_}; exact McNemar p = {fmt(mcnemar_exact(bb_, cc_), 4)}. "
                "Advisories the solver declared (referral) are not in the review set and are not counted here.", ""]

        # wrong words (lexical substitutions such as 'akameza' for tablet)
        ww = collections.Counter()
        for row in set(f1) | set(f2):
            for fx in (f1.get(row), f2.get(row)):
                if fx and fx["ww"]:
                    s = key[lang].get(fx["mid"], {}).get("system")
                    ww[(s, fx["ww"].lower())] += 1
        if ww:
            rep += ["**Wrong words flagged (either reviewer; count = flags)**", "", "| System | Word(s) | Flags |", "|---|---|---|"]
            rep += [f"| {s} | {w} | {n} |" for (s, w), n in ww.most_common(25)] + [""]

        # audit resolution
        rep += ["**Author audit labels vs human gold**", "",
                "| Adv | Fact | Author label | Human gold | v1 / v2 |", "|---|---|---|---|---|"]
        tally = collections.Counter()
        for r in gold.values():
            x = audit.get((lang, r["sms"], r["fact"]))
            if not x:
                continue
            rep.append(f"| {x['adv']} | {x['unit_text']} | {x['label']} | {r['gold']} | {r['v1']} / {r['v2']} |")
            tally[(x["label"], r["gold"])] += 1
        unc = {k: v for k, v in tally.items() if k[0] == "uncertain"}
        rep += ["", f"Undecided ('uncertain') author cases resolved: "
                f"{sum(v for (l, g), v in unc.items() if g in ('correct', 'wrong', 'missing'))} of {sum(unc.values())} "
                f"(correct {unc.get(('uncertain', 'correct'), 0)}, wrong {unc.get(('uncertain', 'wrong'), 0)}, "
                f"missing {unc.get(('uncertain', 'missing'), 0)}).", ""]

        # judges
        for r in gold.values():
            if r["gold"] not in ("correct", "wrong", "missing"):
                continue
            it = by_text.get((lang, r["sms"]))
            if not it:
                continue
            fid = next((fx["id"] for fx in it["facts"] if fx["text"] == r["fact"]), None)
            if fid is None:
                continue
            h = "ok" if r["gold"] == "correct" else "bad"
            for j in judges:
                v = judge_vote(jruns.get((it["key"], j), []), fid)
                jstats[j][(lang, h, v)] += 1

    rep += ["## LLM judges vs human gold (majority of 3 runs; both languages and per language)", "",
            "Accuracy is over facts with a decided human gold AND a judge majority; coverage = share with a judge majority. "
            "Error recall = human-error facts the judge marked bad.", "",
            "| Judge | Lang | Coverage | Accuracy | Error recall | False-alarm rate | Cohen's kappa |", "|---|---|---|---|---|---|---|"]
    for j in judges:
        for lang in ("lg", "sw", "all"):
            c = collections.Counter()
            for (l, h, v), n in jstats[j].items():
                if lang in (l, "all"):
                    c[(h, v)] += n
            tot = sum(c.values())
            if tot == 0:
                continue
            dec = [(h, v) for (h, v), n in c.items() for _ in range(n) if v]
            acc = sum(h == v for h, v in dec)
            err = c[("bad", "bad")] + c[("bad", "ok")]; fa = c[("ok", "bad")] + c[("ok", "ok")]
            k = cohen_kappa([h for h, _ in dec], [v for _, v in dec], ("ok", "bad"))
            rep.append(f"| {j} | {lang} | {len(dec)}/{tot} | {pct(acc, len(dec))} | {pct(c[('bad', 'bad')], err)} | "
                       f"{pct(c[('ok', 'bad')], fa)} | {fmt(k, 3)} |")
    open(os.path.join(args.out, "report.md"), "w").write("\n".join(rep) + "\n")
    print(f"wrote {args.out}/report.md")


if __name__ == "__main__":
    main()
