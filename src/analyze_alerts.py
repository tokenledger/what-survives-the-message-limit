"""Tables for the real-alert test set (results/alerts_*.jsonl)."""
import glob, json, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(__file__))
import analyze

RES = analyze.RES
MODELS = ["gpt-6.1-sol", "gpt-5.5", "gemma3-4b", "qwen3.5-4b", "sunflower-9b"]
LANGS = ["sw", "en", "fr"]
rng = np.random.default_rng(0)


def load():
    recs = {}
    for f in glob.glob(os.path.join(RES, "alerts_*.jsonl")):
        for line in open(f):
            r = json.loads(line)
            recs[(r["method"], r["model"], r["adv"], r["lang"], r["B"])] = r
    for (me, mo, adv, l, B), r in list(recs.items()):
        if me != "prompt":
            continue
        ex = recs.get(("exact", "-", adv, l, B))
        if ex is None:
            continue
        ok = r["fits"] and r["complete_full"]
        h = dict(r if ok else ex)
        h.update({"method": "hybrid", "model": mo})
        recs[("hybrid", mo, adv, l, B)] = h
    return list(recs.values())


def agg(rs):
    n = len(rs)
    if not n:
        return None
    m = lambda f: sum(f(r) for r in rs) / n
    return {"n": n, "fits": m(lambda r: r["fits"]), "comp": m(lambda r: r["complete_delivered"]),
            "sil": m(lambda r: r["fits"] and not r["complete_full"] and not r.get("fallback")),
            "fb": m(lambda r: bool(r.get("fallback"))), "wrong": m(lambda r: r["wrong_lang"]),
            "place": m(lambda r: r["places_recall"]), "seg": m(lambda r: r["segments"]),
            "ucs": m(lambda r: r["enc"] == "ucs2")}


def ci(rs, key):
    f = {"comp": lambda r: r["complete_delivered"],
         "sil": lambda r: r["fits"] and not r["complete_full"] and not r.get("fallback")}[key]
    x = np.array([float(f(r)) for r in rs])
    bs = x[rng.integers(0, len(x), size=(5000, len(x)))].mean(1)
    return np.percentile(bs, 2.5), np.percentile(bs, 97.5)


def rows(recs, B=None):
    out = []
    for mo in MODELS:
        for me in ("prompt", "hybrid"):
            if any(r["model"] == mo and r["method"] == me and (B is None or r["B"] == B) for r in recs):
                out.append((me, mo))
    for me in ("template", "greedy", "exact"):
        out.append((me, "-"))
    return out


# main-text cut of alerts160.tex: the two strong GPT models under Prompt and Lexical hybrid, then lexical assembly
SHORT_ROWS = [("prompt", "gpt-6.1-sol"), ("hybrid", "gpt-6.1-sol"), ("prompt", "gpt-5.5"), ("hybrid", "gpt-5.5"), ("exact", "-")]


def table(recs, B, name=None, keep=None):
    """Full table alerts{B}.tex; with keep (a list of (method, model)), the same rows filtered, written to name."""
    langs = [l for l in LANGS if any(r["lang"] == l and r["B"] == B for r in recs)]
    L = [r"\begin{tabular}{l" + "rrrrr" * len(langs) + "}", r"\toprule",
         " & " + " & ".join(rf"\multicolumn{{5}}{{c}}{{{analyze.LNAME[l]} (n={sum(1 for r in recs if r['method']=='exact' and r['lang']==l and r['B']==B)})}}" for l in langs) + r" \\",
         " ".join(rf"\cmidrule(lr){{{2+5*i}-{6+5*i}}}" for i in range(len(langs))),
         "Policy & " + " & ".join(["Fit", "Cmp", "Sil", "Decl", "Place"] * len(langs)) + r" \\", r"\midrule"]
    prev = None
    for me, mo in [x for x in rows(recs, B) if keep is None or x in keep]:
        if prev is not None and mo != prev:
            L.append(r"\midrule")
        prev = mo
        cells = []
        for l in langs:
            a = agg([r for r in recs if r["method"] == me and r["model"] == mo and r["lang"] == l and r["B"] == B])
            cells += [f"{100*a[k]:.0f}" for k in ("fits", "comp", "sil", "fb", "place")] if a else ["--"] * 5
        L.append(analyze.label(me, mo) + " & " + " & ".join(cells) + r" \\")
    L += [r"\bottomrule", r"\end{tabular}"]
    open(os.path.join(analyze.TAB, f"{name or f'alerts{B}'}.tex"), "w").write("\n".join(L))


def summary(recs):
    for B in (160, 120):
        print(f"== alerts B={B} ==")
        for me, mo in rows(recs, B):
            s = []
            for l in LANGS:
                rs = [r for r in recs if r["method"] == me and r["model"] == mo and r["lang"] == l and r["B"] == B]
                a = agg(rs)
                if a:
                    lo, hi = ci(rs, "sil")
                    s.append(f"{l} n={a['n']} fit={a['fits']:.2f} cmp={a['comp']:.2f} sil={a['sil']:.2f}[{lo:.2f},{hi:.2f}] "
                             f"fb={a['fb']:.2f} place={a['place']:.2f} ucs2={a['ucs']:.2f}")
            print(f"{analyze.label(me, mo):36s}", " | ".join(s))


if __name__ == "__main__":
    recs = load()
    for B in (160, 120):
        table(recs, B)
    table(recs, 160, name="alerts160_short", keep=SHORT_ROWS)
    summary(recs)
