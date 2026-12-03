"""FAKE reviewer data for testing score_review.py end to end. NOT real labels; never report these numbers.

Fills copies of the packet workbooks with random verdicts (reviewer 2 agrees with reviewer 1 ~80% of the
time), writes Swahili also as CSV to exercise the CSV reader, and a small fake adjudication file.
Reads the blinded workbooks that `make review-sheets` writes to review/, so run that first
(or `make review-test`, which does both and then scores the result).
  python review_protocol/tests/make_fake_filled.py
"""
import csv, os, random
from openpyxl import load_workbook

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PACKET = os.path.join(ROOT, "review")       # written by: make review-sheets
OUT = os.path.join(HERE, "FAKE_filled")
os.makedirs(OUT, exist_ok=True)
V = ["correct"] * 7 + ["wrong", "missing", "unsure"]


def fill(lang, name, rng, base=None):
    src = os.path.join(PACKET, f"review_{name}.xlsx")
    if not os.path.exists(src):
        raise SystemExit(f"missing {src}\nrun `make review-sheets` first to build the workbooks")
    wb = load_workbook(src)
    fs, ms = wb["Facts"], wb["Messages"]
    picks = {}
    for r in range(3, fs.max_row + 1):
        if fs.cell(r, 1).value is None:
            continue
        v = base[r] if base and rng.random() < 0.8 else rng.choice(V)
        if rng.random() < 0.02:
            v = None  # a few blanks
        fs.cell(r, 6, v); picks[r] = v
        if v == "wrong":
            fs.cell(r, 7, "FAKEWORD")
    nat = {}
    for r in range(3, ms.max_row + 1):
        if ms.cell(r, 2).value is None:
            continue
        n = base["nat"][r] if base and rng.random() < 0.6 else rng.randint(2, 5)
        ms.cell(r, 4, n); nat[r] = n
    picks["nat"] = nat
    return wb, picks


def to_csv(wb, prefix):
    for sheet, suf in (("Facts", "_facts.csv"), ("Messages", "_messages.csv")):
        with open(prefix + suf, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            for row in wb[sheet].iter_rows(values_only=True):
                w.writerow(["" if x is None else x for x in row])


def main():
    rng = random.Random(0)
    for lang, name in (("lg", "luganda"), ("sw", "swahili")):
        wb1, p1 = fill(lang, name, rng)
        wb2, _ = fill(lang, name, rng, base=p1)
        if lang == "lg":
            wb1.save(os.path.join(OUT, "FAKE_lg_r1.xlsx")); wb2.save(os.path.join(OUT, "FAKE_lg_r2.xlsx"))
        else:
            to_csv(wb1, os.path.join(OUT, "FAKE_sw_r1")); to_csv(wb2, os.path.join(OUT, "FAKE_sw_r2"))
    with open(os.path.join(OUT, "FAKE_adjudication.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(["lang", "row", "verdict"])
        for row in (1, 2, 3, 5, 8):
            w.writerow(["lg", row, "correct"])
    print("FAKE filled sheets in", OUT)


if __name__ == "__main__":
    main()
