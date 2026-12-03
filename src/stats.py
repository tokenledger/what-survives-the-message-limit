"""Bootstrap confidence intervals over advisories (the unit of sampling).

Cell CIs: percentile bootstrap of a rate for one (method, model, language, B).
Paired differences: resample advisories once and compute both systems on the same draw,
so the CI reflects the paired design.
"""
import json, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(__file__))
import analyze

N_BOOT = 10000
rng = np.random.default_rng(0)


def vec(recs, me, mo, l, B, key):
    rs = {r["adv"]: r for r in recs if r["method"] == me and r["model"] == mo and r["lang"] == l and r["B"] == B}
    return rs


def metric(r, key):
    if key == "complete":
        return float(r["complete_delivered"])
    if key == "silent":
        return float(r["fits"] and not r["complete_full"] and not r.get("fallback"))
    if key == "opt":
        return float(r["opt_cov_delivered"])
    if key == "fits":
        return float(r["fits"])
    raise KeyError(key)


def cell_ci(recs, me, mo, l, B, key):
    rs = vec(recs, me, mo, l, B, key)
    if not rs:
        return None
    x = np.array([metric(r, key) for r in rs.values()])
    idx = rng.integers(0, len(x), size=(N_BOOT, len(x)))
    bs = x[idx].mean(1)
    return x.mean(), np.percentile(bs, 2.5), np.percentile(bs, 97.5), len(x)


def paired_ci(recs, a, b, l, B, key):
    """a, b: (method, model). Returns mean(a-b) and 95% CI over advisories both have."""
    ra, rb = vec(recs, *a, l, B, key), vec(recs, *b, l, B, key)
    common = sorted(set(ra) & set(rb))
    d = np.array([metric(ra[k], key) - metric(rb[k], key) for k in common])
    idx = rng.integers(0, len(d), size=(N_BOOT, len(d)))
    bs = d[idx].mean(1)
    return d.mean(), np.percentile(bs, 2.5), np.percentile(bs, 97.5), len(d)


COMPARISONS = [
    # (label, system A, system B, metric); labels use the paper's policy names
    ("Lexical assembly vs Prompt, GPT-6.1-sol", ("exact", "-"), ("prompt", "gpt-6.1-sol"), "silent"),
    ("Lexical assembly vs Prompt, GPT-5.5", ("exact", "-"), ("prompt", "gpt-5.5"), "silent"),
    ("Lexical assembly vs Prompt, Gemma 3 4B", ("exact", "-"), ("prompt", "gemma3-4b"), "silent"),
    ("Lexical assembly vs Prompt, Qwen3.5 4B", ("exact", "-"), ("prompt", "qwen3.5-4b"), "silent"),
    ("Length retry vs Prompt, GPT-6-luna", ("retry", "gpt-6-luna"), ("prompt", "gpt-6-luna"), "silent"),
    ("Lexical assembly vs Fluency-first greedy", ("exact", "-"), ("greedy", "-"), "opt"),
    ("Lexical assembly vs Prompt, GPT-6.1-sol", ("exact", "-"), ("prompt", "gpt-6.1-sol"), "opt"),
    ("GPT-6.1-sol vs GPT-5.5, Prompt", ("prompt", "gpt-6.1-sol"), ("prompt", "gpt-5.5"), "complete"),
    ("GPT-6-astra vs GPT-6.1-sol, Prompt", ("prompt", "gpt-6-astra"), ("prompt", "gpt-6.1-sol"), "complete"),
]
COMPARISONS_120 = [
    ("Lexical hybrid vs Prompt, GPT-5.5", ("hybrid", "gpt-5.5"), ("prompt", "gpt-5.5"), "silent"),
    ("Lexical hybrid vs Prompt, GPT-5.5", ("hybrid", "gpt-5.5"), ("prompt", "gpt-5.5"), "complete"),
    ("Lexical hybrid vs Lexical assembly, GPT-5.5", ("hybrid", "gpt-5.5"), ("exact", "-"), "complete"),
]

MLAB = {"silent": "silent failure", "opt": "optional coverage", "complete": "anchor-complete"}


def fmt(m, lo, hi, pct=True):
    if pct:
        return f"{100*m:+.0f} [{100*lo:+.0f}, {100*hi:+.0f}]"
    return f"{m:+.2f} [{lo:+.2f}, {hi:+.2f}]"


def mcnemar_exact(recs, a, b, l, B, key):
    """Two-sided exact (binomial) McNemar test on the paired discordant advisories."""
    from math import comb
    ra, rb = vec(recs, *a, l, B, key), vec(recs, *b, l, B, key)
    common = sorted(set(ra) & set(rb))
    n01 = sum(metric(ra[k], key) < metric(rb[k], key) for k in common)
    n10 = sum(metric(ra[k], key) > metric(rb[k], key) for k in common)
    n = n01 + n10
    if n == 0:
        return n01, n10, 1.0
    k = min(n01, n10)
    p = sum(comb(n, i) for i in range(0, k + 1)) / 2 ** n * 2
    return n01, n10, min(1.0, p)


def binom_upper(n, alpha=0.05):
    """Exact (Clopper-Pearson) two-sided 95% upper bound on a rate with 0 events in n."""
    return 1 - (alpha / 2) ** (1 / n)


def main():
    recs = analyze.load()
    rows = []
    for B, comps in ((160, COMPARISONS), (120, COMPARISONS_120)):
        for lab, a, b, key in comps:
            cells = []
            for l in analyze.LANGS:
                m, lo, hi, n = paired_ci(recs, a, b, l, B, key)
                cells.append(fmt(m, lo, hi, key != "opt"))
                sig = (lo > 0) or (hi < 0)
                cells[-1] += "" if sig else r"$^{\circ}$"
            rows.append((B, lab, MLAB[key], cells))
    L = [r"\begin{tabular}{rllccc}", r"\toprule",
         r"$B$ & Comparison (A $-$ B) & Metric & English & Swahili & Luganda \\", r"\midrule"]
    for B, lab, mlab, cells in rows:
        L.append(f"{B} & {lab} & {mlab} & " + " & ".join(cells) + r" \\")
    L += [r"\bottomrule", r"\end{tabular}"]
    open(os.path.join(analyze.TAB, "ci.tex"), "w").write("\n".join(L))
    for B, lab, mlab, cells in rows:
        print(B, f"{lab:44s} {mlab:18s}", " | ".join(c.replace(r'$^{\circ}$', ' (n.s.)') for c in cells))
    # cell CI half-widths for the main table, to quote in text
    hw = []
    for me, mo in analyze.rows_at(recs, 160, ("prompt", "retry", "hybrid")):
        for l in analyze.LANGS:
            c = cell_ci(recs, me, mo, l, 160, "complete")
            if c:
                hw.append((c[2] - c[1]) / 2)
    print(f"main-table 'complete' 95% CI half-width: median {100*np.median(hw):.1f} pts, max {100*max(hw):.1f} pts")
    for lab, a, b, key in COMPARISONS[:2]:
        for l in analyze.LANGS:
            n01, n10, p = mcnemar_exact(recs, a, b, l, 160, key)
            print(f"McNemar exact, 160, {lab}, {key}, {l}: A<B on {n01}, A>B on {n10} advisories, p={p:.4f}")
    print(f"exact binomial 95% upper bound for 0/60: {100*binom_upper(60):.2f}%; for 0/57: {100*binom_upper(57):.2f}%; 0/59: {100*binom_upper(59):.2f}%")


if __name__ == "__main__":
    main()
