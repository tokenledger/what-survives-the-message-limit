"""Budget sweep of lexical assembly (exact solver, GPT-5.5 bank): anchor-complete count and optional
coverage per language. Uses load() and agg() of src/analyze.py on results/*.jsonl; no model calls."""
import os, sys, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze
recs = analyze.load()
d = collections.defaultdict(list)
for r in recs:
    if r["method"] == "exact" and r["model"] == "-":
        d[(r["B"], r["lang"])].append(r)
for B in (80, 100, 120, 140, 160, 182, 200, 240):
    cells = []
    for l in ("en", "sw", "lg"):
        a = analyze.agg(d[(B, l)])
        assert a["n"] == 60 and a["silent"] == 0
        ncmp = round(a["comp_del"] * 60); ndecl = round(a["fb"] * 60)
        assert ncmp + ndecl == 60
        cells.append(f"{ncmp} & {a['opt']:.2f} & {a['opt_sel']:.2f}")
    print(f"{B} & " + " & ".join(cells) + r" \\")
