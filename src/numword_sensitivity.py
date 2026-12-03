"""Fairness sensitivity for number words: re-score free-form outputs with a LENIENT checker that is
identical to src/check.py except that, for Swahili and Luganda, cardinal number words are normalised
to digits before the lexical checks run. The main checker (src/check.py) is unchanged; its digits
requirement follows the prompt ("numbers as digits"), and this file only measures how much of a
model's lexical shortfall is number words rather than missing content.

Normalisation: whole-word (word-boundary), case-insensitive replacement of each form below by its
digit, longest forms first (so "amakumi abiri" -> 20 before "abiri" -> 2). Swahili cardinals agree
with noun class, so the common class-prefixed forms are listed explicitly (mmoja, wawili, mitatu,
...). Luganda cardinals 1-5 take class prefixes and consonant doubling varies in writing, so the
common surface forms are listed (emu/omu/kimu/gumu/kamu/lumu/limu/bumu = 1; bbiri/biri/ebiri/abiri
= 2; ...). Ordinals, "half", and "once/twice" are not normalised (check.py already handles
"once/twice" only when reading the English source). Anything not in the table stays as written.

usage: python src/numword_sensitivity.py   -> results/numword_sensitivity.txt
"""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
import check, sms
from run import truncate_to_budget

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "results")
ADV = {a["id"]: a for a in json.load(open(os.path.join(ROOT, "data", "advisories.json")))}

NUMWORDS = {
    "sw": {
        "1": ["moja", "mmoja", "mimoja", "kimoja", "limoja", "mojamoja"],
        "2": ["mbili", "wawili", "mawili", "viwili", "miwili", "vibili", "mbilimbili"],
        "3": ["tatu", "watatu", "matatu", "vitatu", "mitatu"],
        "4": ["nne", "wanne", "manne", "vinne", "minne"],
        "5": ["tano", "watano", "matano", "vitano", "mitano"],
        "6": ["sita"], "7": ["saba"], "8": ["nane"], "9": ["tisa"], "10": ["kumi"],
        "20": ["ishirini"], "30": ["thelathini"], "40": ["arobaini"], "50": ["hamsini"],
        "100": ["mia", "mia moja"],
    },
    "lg": {
        "1": ["emu", "omu", "limu", "kimu", "gumu", "kamu", "lumu", "bumu"],
        "2": ["bbiri", "biri", "ebbiri", "ebiri", "abiri", "bubiri", "zibiri", "bibiri"],
        "3": ["ssatu", "satu", "essatu", "esatu", "asatu", "busatu", "zisatu", "bisatu"],
        "4": ["nnya", "nya", "ennya", "enya", "anya", "zinnya", "bunnya", "binnya"],
        "5": ["ttaano", "taano", "ettaano", "etaano", "ataano", "butaano", "zitaano", "bitaano"],
        "6": ["mukaaga", "mukaga"], "7": ["musanvu"], "8": ["munaana", "munana"], "9": ["mwenda"],
        "10": ["kkumi", "kumi", "ekkumi"],
        "20": ["amakumi abiri", "makumi abiri"],
        "30": ["amakumi asatu", "makumi asatu"],
        "100": ["kikumi", "ekikumi"],
    },
}
_RES = {}


def _patterns(lang):
    if lang not in _RES:
        pairs = sorted(((w, d) for d, ws in NUMWORDS[lang].items() for w in ws), key=lambda p: -len(p[0]))
        _RES[lang] = [(re.compile(r"(?<![\w'])" + re.escape(w) + r"(?![\w'])", re.IGNORECASE), d, w) for w, d in pairs]
    return _RES[lang]


def normalise(text, lang):
    """Replace cardinal number words by digits (sw, lg only). Elided forms like "n'ekkumi" are split
    at the apostrophe boundary, so "ekkumi" still matches."""
    if lang not in NUMWORDS:
        return text
    for rx, d, _ in _patterns(lang):
        text = rx.sub(d, text)
    return text


def score(r, lenient):
    """complete (delivered, in language) and silent (fits, incomplete) for one record under the
    main checker (lenient=False, reproduces analyze.py's definitions) or the lenient one."""
    adv, lang, B, text = ADV[r["adv"]], r["lang"], r["B"], r["text"]
    wrong = check.wrong_language(text, lang)  # language check always on the original text
    fits = r["fits"]
    full = normalise(text, lang) if lenient else text
    deliv = normalise(truncate_to_budget(text, B), lang) if lenient else truncate_to_budget(text, B)
    comp_full = check.bundle_complete(full, adv, lang) and not wrong
    comp_del = check.bundle_complete(deliv, adv, lang) and not wrong
    return {"complete": comp_del, "silent": fits and not comp_full and not r.get("fallback"), "fits": fits,
            "changed": lenient and (normalise(text, lang) != text)}


def recs(model, method="prompt", B=160):
    d = {}
    for line in open(os.path.join(RES, f"llm_{model}.jsonl")):
        r = json.loads(line)
        if r["method"] == method and r["B"] == B:
            d[(r["adv"], r["lang"])] = r  # last wins, as in analyze.load
    return list(d.values())


MODELS = [("sunflower-9b", "Sunflower 9B"), ("gpt-6.1-sol", "GPT-6.1-sol"), ("gpt-5.5", "GPT-5.5"),
          ("gemma3-4b", "Gemma 3 4B"), ("qwen3.5-4b", "Qwen3.5 4B")]
LANGS = ["en", "sw", "lg"]


def main():
    out = []
    P = lambda s="": out.append(s)
    P("Number-word sensitivity: free-form prompt outputs at B=160, 60 advisories per language.")
    P("main = src/check.py as used in the paper (digits required, as the prompt asks); lenient = identical except that")
    P("Swahili/Luganda cardinal number words (table in src/numword_sensitivity.py) are replaced by digits before checking.")
    P("Cmp = checked critical anchors in the delivered (truncated) text, in language; Sil = fits but incomplete (full text).")
    P("'words' = messages in which the normalisation changed the text (i.e. the model wrote at least one listed number word).")
    P("English is scored identically under both (no normalisation) and shown for completeness.")
    P()
    P(f"{'model':14s} {'lang':4s} {'n':>3s} | {'main Cmp':>9s} {'main Sil':>9s} | {'len. Cmp':>9s} {'len. Sil':>9s} | {'dCmp':>5s} {'dSil':>5s} | words")
    table = {}
    for model, name in MODELS:
        for l in LANGS:
            rs = [r for r in recs(model) if r["lang"] == l]
            m = [score(r, False) for r in rs]
            L = [score(r, True) for r in rs]
            n = len(rs)
            mc, ms = sum(x["complete"] for x in m), sum(x["silent"] for x in m)
            lc, ls = sum(x["complete"] for x in L), sum(x["silent"] for x in L)
            w = sum(x["changed"] for x in L)
            table[(model, l)] = (n, mc, ms, lc, ls, w)
            P(f"{name:14s} {l:4s} {n:3d} | {mc:3d} ({100*mc/n:3.0f}%) {ms:3d} ({100*ms/n:3.0f}%) | "
              f"{lc:3d} ({100*lc/n:3.0f}%) {ls:3d} ({100*ls/n:3.0f}%) | {lc-mc:+5d} {ls-ms:+5d} | {w:3d}")
    P()
    P("Sunflower 9B, other methods at B=160 (same columns):")
    for method in ("retry", "crit1st"):
        for l in ("sw", "lg"):
            rs = [r for r in recs("sunflower-9b", method) if r["lang"] == l]
            m = [score(r, False) for r in rs]; L = [score(r, True) for r in rs]; n = len(rs)
            mc, ms = sum(x["complete"] for x in m), sum(x["silent"] for x in m)
            lc, ls = sum(x["complete"] for x in L), sum(x["silent"] for x in L)
            P(f"  {method:8s} {l} n={n} main Cmp {mc} Sil {ms} | lenient Cmp {lc} Sil {ls} | words {sum(x['changed'] for x in L)}")
    P()
    P("Sunflower 9B at B=120 (prompt):")
    for l in ("sw", "lg"):
        rs = [r for r in recs("sunflower-9b", "prompt", 120) if r["lang"] == l]
        m = [score(r, False) for r in rs]; L = [score(r, True) for r in rs]; n = len(rs)
        P(f"  prompt {l} n={n} main Cmp {sum(x['complete'] for x in m)} Sil {sum(x['silent'] for x in m)} | "
          f"lenient Cmp {sum(x['complete'] for x in L)} Sil {sum(x['silent'] for x in L)} | words {sum(x['changed'] for x in L)}")
    P()
    P("Number words found (Sunflower 9B, prompt, B=160), by language: form -> count of messages containing it")
    import collections
    for l in ("sw", "lg"):
        c = collections.Counter()
        for r in recs("sunflower-9b"):
            if r["lang"] != l:
                continue
            for rx, d, w in _patterns(l):
                if rx.search(r["text"]):
                    c[f"{w}={d}"] += 1
        P(f"  {l}: " + ", ".join(f"{k} x{v}" for k, v in c.most_common()))
    txt = "\n".join(out)
    open(os.path.join(RES, "numword_sensitivity.txt"), "w").write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    main()
