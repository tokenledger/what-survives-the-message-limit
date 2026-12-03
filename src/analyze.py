"""Tables (LaTeX) and figures for the paper, from results/*.jsonl."""
import glob, json, os, sys, collections
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "results")
FIG = os.path.join(ROOT, "paper", "figures")
TAB = os.path.join(ROOT, "paper", "tables")
os.makedirs(FIG, exist_ok=True); os.makedirs(TAB, exist_ok=True)
sys.path.insert(0, os.path.dirname(__file__))
import check
ADV = {a["id"]: a for a in json.load(open(os.path.join(ROOT, "data", "advisories.json")))}
LANGS = ["en", "sw", "lg"]
LNAME = {"en": "English", "sw": "Swahili", "lg": "Luganda", "fr": "French"}
# models in the main (Table 1) comparison; the base-vs-fine-tune pairs go to tables/basepairs.tex
MAIN_MODELS = ["gpt-6.1-sol", "gpt-6-astra", "gpt-6-sol", "gpt-6-luna", "gpt-5.5", "gpt-5.6-luna", "gemma3-4b", "qwen3.5-4b", "qwen3.5-9b", "sunflower-9b", "gemma4-e2b", "sunflower-gemma4-e2b", "sunflower-gemma4-e2b-sys"]
BASEPAIR_MODELS = ["qwen3.5-9b", "sunflower-9b", "gemma4-e2b", "sunflower-gemma4-e2b", "sunflower-gemma4-e2b-sys"]
MODEL_ORDER = list(MAIN_MODELS)
MNAME = {"qwen3.5-9b": "Qwen3.5 9B", "gemma4-e2b": "Gemma 4 E2B", "sunflower-gemma4-e2b": "Sunflower-Gemma4-E2B",
         "sunflower-gemma4-e2b-sys": "Sunflower-Gemma4-E2B (card system prompt)",
         "gpt-6.1-sol": "GPT-6.1-sol", "gpt-6-astra": "GPT-6-astra", "gpt-6-sol": "GPT-6-sol", "gpt-6-luna": "GPT-6-luna", "gpt-5.5": "GPT-5.5", "gpt-5.6-luna": "GPT-5.6-luna", "gemma3-4b": "Gemma 3 4B",
         "qwen3.5-4b": "Qwen3.5 4B", "abbrev": "GPT-5.5 + abbreviated", "union-gated": "semantic-filtered (pooled GPT-5.5 + GPT-6.1-sol, gated)", "sunflower-9b": "Sunflower 9B"}
# policy display names: the paper's vocabulary (one name per policy, used in every table and in Figure 1)
METH = {"prompt": "Prompt", "retry": "Length retry", "crit1st": "Critical-first",
        "exact": "Lexical assembly", "hybrid": "Lexical hybrid", "greedy": "Fluency-first greedy", "template": "Fixed template"}
# main-text cut of the main table: the twelve LLMs (the system-prompt variant of the twelfth stays in the full table)
SHORT_MODELS = [m for m in MAIN_MODELS if m != "sunflower-gemma4-e2b-sys"]
# reference categorical palette, fixed order
C = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#4a3aa7", "#e34948"]
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"


def load():
    recs = {}
    for f in glob.glob(os.path.join(RES, "*.jsonl")):
        if os.path.basename(f).startswith(("alerts_", "judge_")):
            continue
        for line in open(f):
            r = json.loads(line)
            r["unsupported_nums"] = check.unsupported_numbers(r["text"], ADV[r["adv"]], r["lang"])  # metric v2
            r["all_crit_checked"] = all(u["checks"] for u in ADV[r["adv"]]["units"] if u["critical"])
            r["wrong_lang"] = check.wrong_language(r["text"], r["lang"])
            # a bundle only counts as delivered if it is delivered in the requested language
            r["complete_full"] = r["complete_full"] and not r["wrong_lang"]
            r["complete_delivered"] = r["complete_delivered"] and not r["wrong_lang"]
            if r["wrong_lang"]:
                r["opt_cov_delivered"] = 0.0
            recs[(r["method"], r["model"], r["adv"], r["lang"], r["B"])] = r  # last wins
    # Hybrid (gate): send the LLM's free-form message only if the deterministic checks pass
    # (fits, complete, right language); otherwise send the exact solver's output (complete or fallback).
    for (me, mo, adv, l, B), r in list(recs.items()):
        if me != "prompt" or mo not in MAIN_MODELS:
            continue
        ex = recs.get(("exact", "-", adv, l, B))
        if ex is None:
            continue
        ok = r["fits"] and r["complete_full"] and not r["wrong_lang"]
        # both pass: keep the one covering more (checkable) optional content
        if ok and ex["complete_full"] and ex["opt_cov_delivered"] > r["opt_cov_delivered"]:
            ok = False
        h = dict(r if ok else ex)
        h.update({"method": "hybrid", "model": mo, "llm_calls": 1, "from_llm": ok})
        recs[("hybrid", mo, adv, l, B)] = h
    return list(recs.values())


def agg(rs):
    n = len(rs)
    if not n:
        return None
    m = lambda k: sum(float(r[k]) for r in rs) / n
    return {"n": n, "fits": m("fits"), "comp_del": m("complete_delivered"), "comp_full": m("complete_full"),
            "rec_del": m("crit_recall_delivered"), "seg": m("segments"),
            "ucs": sum(r["enc"] == "ucs2" for r in rs) / n,
            "ucs_avoid": sum(r["enc"] == "ucs2" and r["n_legit"] == 0 and r["n_other"] == 0 for r in rs) / n,
            "unsup": sum(bool(r["unsupported_nums"]) for r in rs) / n,
            "opt": m("opt_cov_delivered"),
            "fb": sum(bool(r.get("fallback")) for r in rs) / n,
            "silent": sum(r["fits"] and not r["complete_full"] and not r.get("fallback") for r in rs) / n,
            "calls": m("llm_calls"), "wrong": m("wrong_lang"),
            "opt_sel": sum(float(r.get("opt_selected") or 0.0) for r in rs) / n,
            # strict sensitivity: a critical unit with no checks counts as UNVERIFIED, not passed
            "comp_strict": sum(r["complete_delivered"] and r["all_crit_checked"] for r in rs) / n,
            "silent_strict": sum(r["fits"] and not (r["complete_full"] and r["all_crit_checked"]) and not r.get("fallback") for r in rs) / n}


def rows_at(recs, B, methods=("prompt", "retry", "crit1st", "hybrid"), models=MAIN_MODELS):
    rows = []
    for mo in models:
        for me in methods:
            if any(r["model"] == mo and r["method"] == me and r["B"] == B for r in recs):
                rows.append((me, mo))
    for me in ["template", "greedy", "exact"]:
        rows.append((me, "-"))
    for g in ("union-gated", "abbrev", "qwen3.5-4b", "sunflower-9b"):
        if any(r["model"] == "alts:" + g for r in recs):
            rows.append(("exact", "alts:" + g))
    return rows


def label(me, mo):
    if mo == "alts:union-gated":
        return "Semantic-filtered assembly"
    if mo.startswith("alts:"):
        return f"Lexical assembly, {MNAME[mo[5:]]} wordings"
    return METH[me] if mo == "-" else f"{MNAME[mo].replace(' (card system prompt)', ' + sys.~prompt')} / {METH[me]}"


def pct(x):
    return f"{100*x:.0f}"


def fit_header():
    """Header of the Fit / Cmp / Sil tables (main, main120, crit1st, main_short)."""
    return [r"\begin{tabular}{l" + "rrr" * 3 + "}", r"\toprule",
            " & " + " & ".join(rf"\multicolumn{{3}}{{c}}{{{LNAME[l]}}}" for l in LANGS) + r" \\",
            " ".join(rf"\cmidrule(lr){{{2+3*i}-{4+3*i}}}" for i in range(3)),
            "Policy & " + " & ".join(["Fit", "Cmp", "Sil"] * 3) + r" \\", r"\midrule"]


def fit_cells(recs, me, mo, B):
    """Fit / Cmp / Sil per language for one (policy, model) at budget B, as printed."""
    cells = []
    for l in LANGS:
        a = agg([r for r in recs if r["method"] == me and r["model"] == mo and r["lang"] == l and r["B"] == B])
        cells += [pct(a["fits"]), pct(a["comp_del"]), pct(a["silent"])] if a else ["--"] * 3
    return " & ".join(cells) + r" \\"


def main_tables(recs, B=160, methods=("prompt", "retry", "hybrid"), name="main", cost_name="cost", models=MAIN_MODELS):
    rows = rows_at(recs, B, methods, models)
    # Table: compliance and complete delivery per language
    L = fit_header()
    prev = None
    for me, mo in rows:
        if prev is not None and (mo != prev):
            L.append(r"\midrule")
        prev = mo
        L.append(label(me, mo) + " & " + fit_cells(recs, me, mo, B))
    L += [r"\bottomrule", r"\end{tabular}"]
    open(os.path.join(TAB, f"{name}.tex"), "w").write("\n".join(L))
    # Table: cost, encoding, additions, coverage (pooled sw+lg, and en)
    L = [r"\begin{tabular}{lrrrrrrr}", r"\toprule",
         r"Policy & Seg. & UCS-2 & Eng. & Decl. & Opt. (proxy) & Opt. (selected) & Calls \\", r"\midrule"]
    prev = None
    for me, mo in rows:
        if prev is not None and (mo != prev):
            L.append(r"\midrule")
        prev = mo
        a = agg([r for r in recs if r["method"] == me and r["model"] == mo and r["lang"] in ("sw", "lg") and r["B"] == B])
        sel = f"{a['opt_sel']:.2f}" if me in ("exact", "greedy") else "--"
        L.append(label(me, mo) + " & " + " & ".join([f"{a['seg']:.2f}", pct(a["ucs"]), pct(a["wrong"]),
                                                       pct(a["fb"]), f"{a['opt']:.2f}", sel, f"{a['calls']:.2f}"]) + r" \\")
    L += [r"\bottomrule", r"\end{tabular}"]
    open(os.path.join(TAB, f"{cost_name}.tex"), "w").write("\n".join(L))


def main_short_table(recs, B=160):
    """Main-text cut of main.tex (tables/main_short.tex): the Prompt row of each of the twelve models,
    then lexical assembly and semantic-filtered assembly. Rows come from fit_cells, as in main.tex."""
    L = fit_header()
    L.append(r"\multicolumn{10}{l}{\emph{Prompt, by model}} \\")
    for mo in SHORT_MODELS:
        L.append(r"\quad " + MNAME[mo] + " & " + fit_cells(recs, "prompt", mo, B))
    L.append(r"\midrule")
    for me, mo in (("exact", "-"), ("exact", "alts:union-gated")):
        L.append(label(me, mo) + " & " + fit_cells(recs, me, mo, B))
    L += [r"\bottomrule", r"\end{tabular}"]
    open(os.path.join(TAB, "main_short.tex"), "w").write("\n".join(L))


def basepairs_table(recs, B=160):
    """Base model vs. its Sunflower fine-tune, prompt baseline at B: Fit/Cmp/Sil per language and the
    wrong-language rate (Eng.) for Swahili and Luganda. Counts of 60 are printed for the text."""
    L = [r"\begin{tabular}{lrrrrrrrrrrr}", r"\toprule",
         r" & \multicolumn{3}{c}{English} & \multicolumn{4}{c}{Swahili} & \multicolumn{4}{c}{Luganda} \\",
         r"\cmidrule(lr){2-4} \cmidrule(lr){5-8} \cmidrule(lr){9-12}",
         r"Model & Fit & Cmp & Sil & Fit & Cmp & Sil & Eng. & Fit & Cmp & Sil & Eng. \\", r"\midrule"]
    print(f"== base pairs, prompt, B={B} (counts of n) ==")
    for i, mo in enumerate(BASEPAIR_MODELS):
        if i == 2:
            L.append(r"\midrule")
        cells, cnt = [], []
        for l in LANGS:
            rs = [r for r in recs if r["method"] == "prompt" and r["model"] == mo and r["lang"] == l and r["B"] == B]
            a = agg(rs)
            if a is None:
                cells += ["--"] * (3 if l == "en" else 4); continue
            cells += [pct(a["fits"]), pct(a["comp_del"]), pct(a["silent"])] + ([] if l == "en" else [pct(a["wrong"])])
            cnt.append(f"{l} n={a['n']} fit={round(a['fits']*a['n'])} cmp={round(a['comp_del']*a['n'])} "
                       f"sil={round(a['silent']*a['n'])} wl={round(a['wrong']*a['n'])} seg={a['seg']:.2f} "
                       f"chars={np.mean([len(r['text']) for r in rs]):.0f}")
        name = MNAME[mo].replace(" (card system prompt)", " + system prompt")
        L.append(name + " & " + " & ".join(cells) + r" \\")
        print(f"{MNAME[mo]:45s}", " | ".join(cnt))
    L += [r"\bottomrule", r"\end{tabular}"]
    open(os.path.join(TAB, "basepairs.tex"), "w").write("\n".join(L))


STRICT_ROWS = [("prompt", "gpt-6.1-sol"), ("prompt", "gpt-5.5"), ("prompt", "gemma3-4b"), ("prompt", "qwen3.5-4b"), ("prompt", "sunflower-9b"),
               ("hybrid", "gpt-6.1-sol"), ("exact", "-"), ("exact", "alts:union-gated"), ("greedy", "-"), ("template", "-")]


def strict_table(recs, B=160):
    """Sensitivity: Cmp and Sil under the current definition (unchecked critical units pass) and under
    the strict definition (a critical unit without checks is unverified, so the 6 advisories that
    contain one can never be complete)."""
    L = [r"\begin{tabular}{l" + "rrrr" * 3 + "}", r"\toprule",
         " & " + " & ".join(rf"\multicolumn{{4}}{{c}}{{{LNAME[l]}}}" for l in LANGS) + r" \\",
         " ".join(rf"\cmidrule(lr){{{2+4*i}-{5+4*i}}}" for i in range(3)),
         "Policy & " + " & ".join(["Cmp", "Cmp$^s$", "Sil", "Sil$^s$"] * 3) + r" \\", r"\midrule"]
    for me, mo in STRICT_ROWS:
        cells = []
        for l in LANGS:
            a = agg([r for r in recs if r["method"] == me and r["model"] == mo and r["lang"] == l and r["B"] == B])
            cells += [pct(a["comp_del"]), pct(a["comp_strict"]), pct(a["silent"]), pct(a["silent_strict"])] if a else ["--"] * 4
        L.append(label(me, mo) + " & " + " & ".join(cells) + r" \\")
    L += [r"\bottomrule", r"\end{tabular}"]
    open(os.path.join(TAB, "strict.tex"), "w").write("\n".join(L))
    n_unchecked = sum(1 for a in ADV.values() if any(u["critical"] and not u["checks"] for u in a["units"]))
    print(f"advisories with an unchecked critical unit: {n_unchecked}/{len(ADV)}")


def style(ax):
    for s in ["top", "right"]:
        ax.spines[s].set_visible(False)
    for s in ["left", "bottom"]:
        ax.spines[s].set_color(INK2); ax.spines[s].set_linewidth(0.6)
    ax.tick_params(colors=INK2, labelsize=7, width=0.6)
    ax.grid(axis="y", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def headline(recs):
    # Sized for the printed width (the 6 in line width of the single-column JMLR page), so font sizes are
    # the printed sizes; TrueType (Type 42) fonts so the PDF embeds no Type 3 font.
    plt.rcParams.update({"font.family": "serif", "font.size": 8, "pdf.fonttype": 42, "ps.fonttype": 42})
    fig, axes = plt.subplots(2, 3, figsize=(6.0, 4.3), sharex=True, sharey="row")
    series = [  # (method, model, color, marker); legend names are the table row labels
        ("exact", "-", C[0], None),
        ("hybrid", "gpt-6.1-sol", C[2], "s"),
        ("prompt", "gpt-6.1-sol", C[1], "o"),
        ("prompt", "gpt-5.5", C[4], "o"),
        ("prompt", "gemma3-4b", C[3], "^"),
        ("prompt", "qwen3.5-4b", C[6], "^"),
    ]
    for col, l in enumerate(LANGS):
        for row, key in enumerate(("comp_del", "silent")):
            ax = axes[row, col]
            style(ax)
            # one marker per budget: B=160 is one SMS segment (160 GSM-7 septets or 70 UCS-2 units);
            # 182 is an experimental budget point above one segment, not a channel claim
            for x, t, ha, dx in ((160, "one segment", "right", -3), (182, "182", "left", 3)):
                ax.axvline(x, color=INK2, lw=0.6, ls=":", zorder=1)
                if row == 0:
                    ax.text(x + dx, 104, t, fontsize=7, color=INK2, ha=ha)
            if row == 0:
                Bs = sorted({r["B"] for r in recs if r["method"] == "exact" and r["model"] == "-"})
                fb = [agg([r for r in recs if r["method"] == "exact" and r["model"] == "-" and r["lang"] == l and r["B"] == B])["fb"] for B in Bs]
                ax.fill_between(Bs, 100 * (1 - np.array(fb)), 100, color="#d6d5d0", lw=0, zorder=1,
                                label="Lexical assembly: declared")
            for me, mo, colr, mk in series:
                bs = sorted({r["B"] for r in recs if r["method"] == me and r["model"] == mo and r["lang"] == l})
                if not bs:
                    continue
                ys = [100 * agg([r for r in recs if r["method"] == me and r["model"] == mo and r["lang"] == l and r["B"] == B])[key] for B in bs]
                ax.plot(bs, ys, color=colr, lw=2 if me != "prompt" else 1.2, marker=mk, ms=3.5,
                        markeredgecolor="white", markeredgewidth=0.6, zorder=3 if me != "prompt" else 2, label=label(me, mo))
            if row == 0:
                ax.set_title(LNAME[l], fontsize=8, color=INK, pad=12)
            elif col == 1:
                ax.set_xlabel("Budget B (GSM-7 septets; UCS-2 units = 7B/16)", fontsize=7, color=INK2)
            ax.set_xlim(60, 250)
            ax.set_ylim(0, 100)
            ax.set_yticks([0, 20, 40, 60, 80, 100])
            ax.spines["left"].set_bounds(0, 100)
    axes[0, 0].set_ylim(0, 102)  # room for the line at 100
    axes[0, 0].set_ylabel("Anchor-complete\n(% of advisories)", fontsize=7, color=INK2)
    axes[1, 0].set_ylabel("Silent failure\n(% of advisories)", fontsize=7, color=INK2)
    h, lab = axes[0, 0].get_legend_handles_labels()
    fig.legend(h, lab, loc="lower center", ncol=3, fontsize=7, frameon=False, bbox_to_anchor=(0.5, -0.02))
    fig.tight_layout(rect=(0, 0.12, 1, 1))
    fig.savefig(os.path.join(FIG, "headline.pdf"), bbox_inches="tight")
    fig.savefig(os.path.join(FIG, "headline.png"), dpi=200, bbox_inches="tight")


def compression(recs):
    """Telegraphic vs fluent register: length ratio of rank-3 to rank-0 wordings, by language."""
    alts = json.load(open(os.path.join(ROOT, "data", "alternatives.json")))
    out = {}
    for l in LANGS:
        ratios, fl = [], []
        for d in alts.values():
            for us in d[l]["alts"].values():
                r0 = [a for a in us if a["rank"] == 0 and a["kind"] != "ascii_ng"]
                r3 = [a for a in us if a["rank"] == 3 and a["kind"] != "ascii_ng"]
                if r0 and r3:
                    ratios.append(r3[0]["len_ucs"] / r0[0]["len_ucs"]); fl.append(r0[0]["len_ucs"])
        out[l] = (np.mean(fl), np.mean(ratios))
    return out


def summary(recs):
    print("== B=160 ==")
    for me, mo in rows_at(recs, 160):
        s = []
        for l in LANGS:
            a = agg([r for r in recs if r["method"] == me and r["model"] == mo and r["lang"] == l and r["B"] == 160])
            if a:
                s.append(f"{l} n={a['n']} fit={a['fits']:.2f} cmpD={a['comp_del']:.2f} cmpS={a['comp_strict']:.2f} cmpF={a['comp_full']:.2f} sil={a['silent']:.2f} silS={a['silent_strict']:.2f} seg={a['seg']:.2f} ucs={a['ucs']:.2f} unsup={a['unsup']:.2f} opt={a['opt']:.2f} optsel={a['opt_sel']:.2f}")
        print(f"{label(me, mo):40s}", " | ".join(s))
    print("compression (mean fluent length, telegraphic/fluent ratio):", compression(recs))


if __name__ == "__main__":
    recs = load()
    main_tables(recs)
    main_short_table(recs)
    main_tables(recs, methods=("crit1st",), name="crit1st", cost_name="cost_crit1st", models=MODEL_ORDER)
    main_tables(recs, B=120, methods=("prompt", "retry", "hybrid"), name="main120", cost_name="cost120", models=MODEL_ORDER)
    basepairs_table(recs)
    strict_table(recs)
    headline(recs)
    summary(recs)
