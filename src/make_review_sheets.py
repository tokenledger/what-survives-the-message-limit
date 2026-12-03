"""Blinded native-speaker review workbooks (Luganda, Swahili).

Rows are shuffled and carry no system names; the mapping row id -> source is written to
results/annotation_key.json (do not share it with reviewers).
"""
import json, os, random, sys
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.comments import Comment

sys.path.insert(0, os.path.dirname(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, "review")
os.makedirs(OUTDIR, exist_ok=True)
LNAME = {"lg": "Luganda", "sw": "Swahili"}
F = "Arial"
YELLOW = PatternFill("solid", fgColor="FFF2CC")
HEAD = PatternFill("solid", fgColor="D9E1F2")
thin = Side(style="thin", color="BFBFBF")


def _rows(path, pred):
    for line in open(os.path.join(ROOT, "results", path)):
        r = json.loads(line)
        if pred(r):
            yield r


def messages(lang):
    """Part A (core): semantically gated solver, GPT-6.1-sol free-form, and (Luganda) the undecided /
    suspected-error audit cases. Part B (optional): Luganda old solver; Swahili real weather alerts."""
    advs = {a["id"]: a for a in json.load(open(os.path.join(ROOT, "data", "advisories.json")))}
    crit = lambda aid: [u["text"] for u in advs[aid]["units"] if u["critical"]]
    out, seen = [], set()

    def add(text, facts, part, source):
        if text in seen:
            return
        seen.add(text)
        out.append({"text": text, "facts": facts, "part": part, "source": source})

    at160 = lambda me, mo: (lambda r: r["B"] == 160 and r["method"] == me and r["model"] == mo
                            and r["lang"] == lang and not r.get("fallback"))
    for r in _rows("solvers_union-gated.jsonl", at160("exact", "alts:union-gated")):
        add(r["text"], crit(r["adv"]), "A", {"system": "exact-gated", "adv": r["adv"]})
    for r in _rows("llm_gpt-6.1-sol.jsonl", at160("prompt", "gpt-6.1-sol")):
        add(r["text"], crit(r["adv"]), "A", {"system": "gpt-6.1-sol", "adv": r["adv"]})
    if lang == "lg":
        for x in json.load(open(os.path.join(ROOT, "results", "audit_negatives.json"))):
            if x["lang"] == "lg" and x["label"] in ("uncertain", "true_error"):
                add(x["text"], crit(x["adv"]), "A", {"system": "audit", "adv": x["adv"], "label": x["label"]})
        for r in _rows("solvers.jsonl", at160("exact", "-")):
            add(r["text"], crit(r["adv"]), "B", {"system": "exact-ungated", "adv": r["adv"]})
    else:
        alerts = {a["id"]: a for a in json.load(open(os.path.join(ROOT, "data", "alerts.json")))}
        recs = [r for r in _rows("alerts_solvers.jsonl", lambda r: r["method"] == "exact" and r["B"] == 160
                                 and r["lang"] == "sw" and not r.get("fallback"))]
        random.Random(1).shuffle(recs)
        for r in recs[:50]:
            add(r["text"], [u["text"] for u in alerts[r["adv"]]["units"] if u["critical"]], "B",
                {"system": "alert-exact", "alert": r["adv"]})
    return out


def build(lang):
    msgs = messages(lang)
    random.Random(7).shuffle(msgs)
    msgs = [m for m in msgs if m["part"] == "A"] + [m for m in msgs if m["part"] == "B"]
    key = {}
    wb = Workbook()
    ins = wb.active
    ins.title = "Instructions"
    L = LNAME[lang]
    lines = [
        (f"{L} SMS review", Font(name=F, bold=True, size=14)),
        ("", None),
        (f"Each SMS was written in {L} for people receiving health, farming or weather advice on a basic phone.", None),
        ("Sheet 'Facts': one row per fact the SMS must contain. Fill the YELLOW columns only:", None),
        ("   Verdict:  correct = the SMS says this fact with the right meaning", None),
        ("             wrong   = the fact is there but changed (wrong number/unit, or a word naming a different thing)", None),
        ("             missing = the fact is not in the SMS", None),
        ("             unsure  = you cannot tell", None),
        ("   Wrong word(s): any word that means something else than intended (e.g. 'table' used for 'tablet').", None),
        ("Sheet 'Messages': one row per SMS. Rate Naturalness 1 (not " + L + " / unintelligible) to 5 (natural), and add comments.", None),
        ("Abbreviations, digits and common English loanwords (ml, kg, ORS) are fine if a reader would understand them.", None),
        ("Row 2 of each sheet is a filled EXAMPLE (grey). Please do not change other columns.", None),
        ("", None),
        ("Progress (facts reviewed):", Font(name=F, bold=True)),
    ]
    for i, (t, font) in enumerate(lines, 1):
        c = ins.cell(row=i, column=1, value=t)
        c.font = font or Font(name=F, size=10)
    ins.column_dimensions["A"].width = 120

    fs = wb.create_sheet("Facts")
    hdr = ["Row", "Part", "Message ID", "Fact (English source)", f"SMS ({L})", "Verdict", "Wrong word(s)", "Comment"]
    widths = [7, 6, 11, 48, 60, 12, 22, 30]
    for j, (h, w) in enumerate(zip(hdr, widths), 1):
        c = fs.cell(row=1, column=j, value=h)
        c.font = Font(name=F, bold=True, size=10); c.fill = HEAD
        fs.column_dimensions[c.column_letter].width = w
    # Format example: a message NOT in the review set (GPT-5.5, paracetamol advisory), one fact shown
    ex_sms = {"lg": "Omukulu bwoba n'omusujja oba obulumi, nywa paracetamol: empeke 2 eza 500 mg buli mulundi. "
                    "Linda waakiri essaawa 6. Tosukka mirundi 4 mu ssaawa 24.",
              "sw": "Kwa homa/maumivu kwa watu wazima, tumia paracetamol. Meza vidonge 2 vya 500 mg kwa dozi. "
                    "Subiri saa 6 kati ya dozi. Usizidi dozi 4 kwa saa 24."}[lang]
    ex = ["ex", "-", "M000", "Take 2 tablets of 500 mg per dose.", ex_sms, "(your verdict)", "(any wrong word)",
          "example row - shows the format only"]
    grey = PatternFill("solid", fgColor="EDEDED")
    for j, v in enumerate(ex, 1):
        c = fs.cell(row=2, column=j, value=v); c.font = Font(name=F, size=10, italic=True); c.fill = grey
    dv = DataValidation(type="list", formula1='"correct,wrong,missing,unsure"', allow_blank=True)
    fs.add_data_validation(dv)
    r = 3
    ms = wb.create_sheet("Messages")
    mh = ["Part", "Message ID", f"SMS ({L})", "Naturalness (1-5)", "Comment"]
    for j, (h, w) in enumerate(zip(mh, [6, 11, 70, 18, 40]), 1):
        c = ms.cell(row=1, column=j, value=h)
        c.font = Font(name=F, bold=True, size=10); c.fill = HEAD
        ms.column_dimensions[c.column_letter].width = w
    for j, v in enumerate(["-", "M000", ex[4], "(1-5)", "example row - shows the format only"], 1):
        c = ms.cell(row=2, column=j, value=v); c.font = Font(name=F, size=10, italic=True); c.fill = grey
    dv2 = DataValidation(type="whole", operator="between", formula1="1", formula2="5", allow_blank=True)
    ms.add_data_validation(dv2)
    csv_facts, csv_msgs = [], []
    for mi, m in enumerate(msgs, 1):
        mid = f"M{mi:03d}"
        key[mid] = dict(m["source"], part=m["part"])
        mr = mi + 2
        for j, v in enumerate([m["part"], mid, m["text"], None, None], 1):
            c = ms.cell(row=mr, column=j, value=v)
            c.font = Font(name=F, size=10); c.alignment = Alignment(wrap_text=True, vertical="top")
            if j >= 4:
                c.fill = YELLOW
        dv2.add(f"D{mr}")
        csv_msgs.append([m["part"], mid, m["text"], "", ""])
        for fact in m["facts"]:
            vals = [r - 2, m["part"], mid, fact, m["text"], None, None, None]
            for j, v in enumerate(vals, 1):
                c = fs.cell(row=r, column=j, value=v)
                c.font = Font(name=F, size=10); c.alignment = Alignment(wrap_text=True, vertical="top")
                c.border = Border(bottom=thin)
                if j >= 6:
                    c.fill = YELLOW
            dv.add(f"F{r}")
            csv_facts.append(vals[:5] + ["", "", ""])
            r += 1
    last = r - 1
    fs.freeze_panes = "C3"; ms.freeze_panes = "B3"
    nA = sum(m["part"] == "A" for m in msgs); nB = len(msgs) - nA
    rowsA = sum(len(m["facts"]) for m in msgs if m["part"] == "A")
    ins.cell(row=13, column=1, value=f"Part A (please complete): {nA} messages, {rowsA} fact rows. "
             f"Part B (optional, if you have time): {nB} messages, {last - 2 - rowsA} fact rows.").font = Font(name=F, size=10, bold=True)
    c = ins.cell(row=15, column=1, value=f'=COUNTA(Facts!F3:F{last})&" of "&(ROWS(Facts!F3:F{last}))&" facts done"')
    c.font = Font(name=F, size=10)
    path = os.path.join(OUTDIR, f"review_{LNAME[lang].lower()}.xlsx")
    wb.save(path)
    import csv
    with open(path.replace(".xlsx", "_facts.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f); w.writerow(hdr); w.writerows(csv_facts)
    with open(path.replace(".xlsx", "_messages.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f); w.writerow(mh); w.writerows(csv_msgs)
    print(path, f"Part A {nA} msgs / {rowsA} rows; Part B {nB} msgs / {last - 2 - rowsA} rows")
    return key


if __name__ == "__main__":
    keys = {lang: build(lang) for lang in ("lg", "sw")}
    json.dump(keys, open(os.path.join(ROOT, "results", "annotation_key.json"), "w"), indent=1)
