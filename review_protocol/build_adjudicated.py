"""Derive the published native-review file: adjudicated fact verdicts only.

The native Swahili reviewer's returned workbook (raw per-fact labels, free-text comments and
naturalness ratings) is NOT part of the release: it is one paid contractor's work and no release
consent covers it. This script is the record of how the published file was produced from it.

Input (withheld, not in this repo); pass the directory holding them with --returned:
    <workbook>.xlsx    sheet "Facts": 398 facts x 120 messages, the reviewer's verdicts
    <adjudication>.csv the 45 flagged facts with our final verdict and reason
Both are named with --workbook / --adjudication; the defaults are the names we used.

Output (published):
    labels/adjudicated_sw.jsonl         one row per fact, final verdict only

Published per fact: the review-set row id, message id, system, advisory id, the English source
fact (author-written), the final verdict and our adjudication reason. Withheld: the reviewer's own
verdict, their wrong-word notes and comments, and their naturalness ratings.

A fact the reviewer did not flag is published as "correct": that is the final verdict, and it
coincides with the reviewer's. For the 45 flagged facts the final verdict is ours, from
Table 7 of the paper (36 overturned, 6 wrong, 1 missing, 2 still undecided).

Reviewer notes quoted in an adjudication reason are stripped, so no withheld reviewer datum
(verdict, wrong-word note, comment or naturalness rating) reaches the published file.

usage: python review_protocol/build_adjudicated.py --returned DIR [--workbook X.xlsx]
           [--adjudication Y.csv] [--out FILE]
"""
import argparse, collections, csv, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANG = "sw"
BUDGET = 160

# Our adjudication notes occasionally cite one of the reviewer's withheld fields. Drop any such
# clause so the published file carries final verdicts and our reasoning only.
_WITHHELD = re.compile(r"\s*[;,]?\s*reviewer (?:also )?(?:rated|noted|wrote|commented)[^;]*", re.I)


def clean_reason(text):
    return _WITHHELD.sub("", text or "").strip(" ;,")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--returned", required=True,
                    help="directory holding the reviewer's workbook and the adjudication csv")
    ap.add_argument("--workbook", default="swahili_partA.xlsx",
                    help="reviewer's returned workbook, inside --returned")
    ap.add_argument("--adjudication", default="adjudication_sw.csv",
                    help="our adjudication of the flagged facts, inside --returned")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                  "labels", "adjudicated_sw.jsonl"))
    a = ap.parse_args()

    import pandas as pd

    xlsx = os.path.join(a.returned, a.workbook)
    adj_csv = os.path.join(a.returned, a.adjudication)
    for p in (xlsx, adj_csv):
        if not os.path.exists(p):
            sys.exit(f"missing input: {p}\n(the reviewer's raw returns are withheld; see the "
                     f"module docstring -- the published output is already in labels/)")

    facts = pd.read_excel(xlsx, sheet_name="Facts")
    facts = facts[facts["Row"] != "ex"].copy()          # drop the worked example
    facts["Row"] = facts["Row"].astype(int)

    adj = {int(r["row"]): r for r in csv.DictReader(open(adj_csv, encoding="utf-8-sig"))}
    key = json.load(open(os.path.join(ROOT, "results", "annotation_key.json")))[LANG]

    rows = []
    for _, f in facts.sort_values("Row").iterrows():
        mid = f["Message ID"]
        r = adj.get(int(f["Row"]))
        rows.append({
            "review_row": int(f["Row"]),
            "message_id": mid,
            "lang": LANG,
            "budget": BUDGET,
            "system": (r or {}).get("system") or key[mid]["system"],
            "item_id": key[mid]["adv"],
            "fact_en": f["Fact (English source)"],
            "final_verdict": (r["verdict"] if r else "correct"),
            "adjudicated": bool(r),
            "adjudication_reason": clean_reason(r["reason"]) if r else "",
        })

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    n_adj = sum(r["adjudicated"] for r in rows)
    verdicts = collections.Counter(r["final_verdict"] for r in rows)
    errors = verdicts["wrong"] + verdicts["missing"]
    by_sys = collections.Counter(r["system"] for r in rows
                                 if r["final_verdict"] in ("wrong", "missing"))
    print(f"{a.out}: {len(rows)} facts, {len({r['message_id'] for r in rows})} messages, "
          f"{n_adj} adjudicated")
    print("final verdicts:", dict(verdicts))
    print(f"errors after adjudication: {errors}", dict(by_sys))
    print("undecided:", verdicts["unsure"])


if __name__ == "__main__":
    main()
