"""Build the 10-message practice/calibration workbook for native reviewers.

Messages come from the authors' audit (results/audit_*.json) and are NOT in the review sheets, so practice
does not leak into the real task. Reference answers are the authors' provisional, non-native labels: use them
to check that the reviewer understood the format, not to grade the reviewer's Luganda/Swahili.

  python expansion/step1_review/build_practice.py
Writes packet/practice_luganda.xlsx, packet/practice_swahili.xlsx and PRACTICE_KEY.md (coordinator only).
"""
import csv, json, os
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)   # repo root: review_protocol/ sits one level down
LNAME = {"lg": "Luganda", "sw": "Swahili"}
# (lang, adv, unit, label) picked for a mix of correct and wrong, none in the review sheets
PICK = [("lg", "A03", "u0", "checker_miss"), ("lg", "A14", "u1", "checker_miss"), ("lg", "A06", "u1", "correct_accept"),
        ("lg", "H08", "u3", "false_accept"), ("lg", "H23", "u1", "false_accept"),
        ("sw", "H19", "u1", "correct_accept"), ("sw", "H11", "u3", "correct_accept"), ("sw", "H08", "u3", "false_accept"),
        ("sw", "H20", "u0", "false_accept"), ("sw", "A30", "u1", "false_accept")]
EXPECT = {"checker_miss": "correct", "correct_accept": "correct", "false_accept": "wrong (or missing)",
          "true_error": "wrong (or missing)"}
YELLOW = PatternFill("solid", fgColor="FFF2CC")
HEAD = PatternFill("solid", fgColor="D9E1F2")


def main():
    audit = json.load(open(os.path.join(ROOT, "results", "audit_negatives.json"))) + \
        json.load(open(os.path.join(ROOT, "results", "audit_positives.json")))
    in_sheet = set()
    for L in LNAME.values():
        for r in list(csv.reader(open(os.path.join(ROOT, "review", f"review_{L.lower()}_messages.csv"), encoding="utf-8-sig")))[1:]:
            in_sheet.add(r[2])
    chosen = []
    for lang, adv, unit, label in PICK:
        x = next(x for x in audit if (x["lang"], x["adv"], x["unit"], x["label"]) == (lang, adv, unit, label))
        assert x["text"] not in in_sheet, (adv, "leaks into review set")
        chosen.append(x)
    key_lines = ["# Practice key (coordinator only: do not send to reviewers)", "",
                 "Reference = authors' provisional non-native audit label. A reviewer who disagrees may be right;",
                 "discuss, do not mark them wrong. Use practice to check the format and rubric are understood.", "",
                 "| ID | Lang | Fact | Reference verdict | Author note |", "|---|---|---|---|---|"]
    for lang in ("lg", "sw"):
        wb = Workbook(); ws = wb.active; ws.title = "Practice"
        hdr = ["ID", "Fact (English source)", f"SMS ({LNAME[lang]})", "Verdict", "Wrong word(s)", "Naturalness (1-5)", "Comment"]
        for j, (h, w) in enumerate(zip(hdr, [7, 45, 60, 12, 20, 16, 30]), 1):
            c = ws.cell(row=1, column=j, value=h); c.font = Font(bold=True); c.fill = HEAD
            ws.column_dimensions[c.column_letter].width = w
        dv = DataValidation(type="list", formula1='"correct,wrong,missing,unsure"', allow_blank=True); ws.add_data_validation(dv)
        r = 2
        for i, x in enumerate([x for x in chosen if x["lang"] == lang], 1):
            pid = f"P{lang.upper()}{i}"
            for j, v in enumerate([pid, x["unit_text"], x["text"], None, None, None, None], 1):
                c = ws.cell(row=r, column=j, value=v); c.alignment = Alignment(wrap_text=True, vertical="top")
                if j >= 4:
                    c.fill = YELLOW
            dv.add(f"D{r}")
            key_lines.append(f"| {pid} | {lang} | {x['unit_text']} | {EXPECT[x['label']]} | {x.get('note') or '-'} |")
            r += 1
        wb.save(os.path.join(HERE, "packet", f"practice_{LNAME[lang].lower()}.xlsx"))
    open(os.path.join(HERE, "PRACTICE_KEY.md"), "w").write("\n".join(key_lines) + "\n")
    print("practice workbooks + PRACTICE_KEY.md written")


if __name__ == "__main__":
    main()
