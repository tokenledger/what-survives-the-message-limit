"""Step 4-5: select wording alternatives under a single-segment budget, then assemble.

Exact solver: the 0/1 program (a multiple-choice knapsack) solved exactly by dynamic programming. The encoding indicator y is global:
y = 1 iff any chosen alternative is outside GSM-7, and the budget is B(1-y) + B_ucs*y.
Because y is a single binary, we solve the two cases y=0 / y=1 exactly and keep the better one;
this is equivalent to the joint program with y as a decision variable.
Hard: every critical unit gets exactly one VERIFIED alternative (the bundle is complete).
Soft: optional units, weighted; ties broken toward fluent (lower-rank) wordings.
"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import sms, check

SEP = " "
W_SCALE = 1000  # coverage dominates fluency


def eligible(adv, alts, lang):
    """Alternatives the solver may use. Units with checks must pass them in the target language."""
    el = {}
    for u in adv["units"]:
        cand = [a for a in alts[u["id"]] if (a["verified"] or not u["checks"]) and a.get("sem_ok", True)]
        el[u["id"]] = cand
    return el


def assemble(adv, choice):
    """Deterministic assembly: canonical unit order, fixed separator."""
    parts = []
    for u in adv["units"]:
        if u["id"] in choice:
            t = choice[u["id"]]["text"].strip()
            if t and t[-1] not in ".!?:,;":
                t += "."
            parts.append(t)
    return SEP.join(parts)


def _plen(a, enc):
    t = a["text"].strip()
    extra = 0 if (t and t[-1] in ".!?:,;") else 1
    return (a["len_gsm"] if enc == "gsm7" else a["len_ucs"]) + extra + len(SEP)


def _solve_case(adv, el, enc, cap):
    """Exact multiple-choice knapsack by dynamic programming over used length.
    Critical units: exactly one alternative. Optional units: at most one.
    Objective: W_SCALE * optional weight covered - sum of wording ranks (fluency tie-break)."""
    cap = cap + len(SEP)  # last separator is not emitted
    # dp: used length -> (objective, choice tuple)
    dp = {0: (0, ())}
    for u in adv["units"]:
        cands = [a for a in el[u["id"]] if enc == "ucs2" or a["gsm7"]]
        if u["critical"] and not cands:
            return None
        nxt = {} if u["critical"] else dict(dp)
        for used, (obj, ch) in dp.items():
            for a in cands:
                n = used + _plen(a, enc)
                if n > cap:
                    continue
                o = obj - a["rank"] + (0 if u["critical"] else W_SCALE * u["weight"])
                if n not in nxt or o > nxt[n][0]:
                    nxt[n] = (o, ch + ((u["id"], a),))
        dp = nxt
        if not dp:
            return None
    obj, ch = max(dp.values(), key=lambda v: v[0])
    return obj, dict(ch)


def solve_brute(adv, alts, lang, B):
    """Exhaustive search over all selections; used only to validate the DP on the real data."""
    import itertools
    el = eligible(adv, alts, lang)
    best = None
    opts = []
    for u in adv["units"]:
        c = [(u["id"], a) for a in el[u["id"]]]
        opts.append(c if u["critical"] else c + [None])
    for combo in itertools.product(*opts):
        ch = {k: a for k, a in (x for x in combo if x)}
        if not all(u["id"] in ch for u in adv["units"] if u["critical"]):
            continue
        t = assemble(adv, ch)
        if not sms.fits(t, B, sms.ucs_budget_for(B)):
            continue
        o = sum((0 if u["critical"] else W_SCALE * u["weight"]) - ch[u["id"]]["rank"]
                for u in adv["units"] if u["id"] in ch)
        if best is None or o > best:
            best = o
    return best


def solve_exact(adv, alts, lang, B):
    el = eligible(adv, alts, lang)
    best = None
    for enc, cap in (("gsm7", B), ("ucs2", sms.ucs_budget_for(B))):
        r = _solve_case(adv, el, enc, cap)
        if r and (best is None or r[0] > best[0]):
            best = r
    r = finish(adv, lang, B, best[1] if best else None)
    r["obj"] = best[0] if best else None
    return r


def solve_greedy(adv, alts, lang, B):
    """Greedy packing over the same eligible alternatives: start fluent, shorten the critical unit
    with the largest saving until the message fits its encoding's budget, then add optional units
    by weight per character, most fluent wording that still fits."""
    el = eligible(adv, alts, lang)
    crit = [u for u in adv["units"] if u["critical"]]
    if any(not el[u["id"]] for u in crit):
        return finish(adv, lang, B, None)
    choice = {u["id"]: min(el[u["id"]], key=lambda a: a["rank"]) for u in crit}

    def over(ch):
        t = assemble(adv, ch)
        enc = sms.encoding(t)
        return sms.length_in(t, enc) - (B if enc == "gsm7" else sms.ucs_budget_for(B))

    while over(choice) > 0:
        cur = over(choice)
        best = None
        for u in crit:
            for a in el[u["id"]]:
                if a is choice[u["id"]]:
                    continue
                ch = dict(choice); ch[u["id"]] = a
                gain = cur - over(ch)
                if gain > 0 and (best is None or gain > best[0]):
                    best = (gain, u["id"], a)
        if best is None:
            return finish(adv, lang, B, None)
        choice[best[1]] = best[2]
    opt = sorted([u for u in adv["units"] if not u["critical"] and el[u["id"]]],
                 key=lambda u: -u["weight"] / min(a["len_ucs"] for a in el[u["id"]]))
    for u in opt:
        for a in sorted(el[u["id"]], key=lambda a: a["rank"]):
            ch = dict(choice); ch[u["id"]] = a
            if over(ch) <= 0:
                choice = ch
                break
    return finish(adv, lang, B, choice)


def template(adv, alts, lang, B):
    """Vetted fixed template: the most fluent verified wording of each critical unit, nothing
    optional, written once and sent regardless of budget."""
    el = eligible(adv, alts, lang)
    crit = [u for u in adv["units"] if u["critical"]]
    if any(not el[u["id"]] for u in crit):
        return {"text": "", "feasible": False, "fallback": False}
    choice = {u["id"]: min(el[u["id"]], key=lambda a: a["rank"]) for u in crit}
    return {"text": assemble(adv, choice), "feasible": True, "fallback": False}


# Send-time verifier for the assembled message: (text, adv, lang) -> bool. Default: the lexical
# bundle check of the advisory set; run_alerts.py installs the alert checker.
BUNDLE_CHECK = check.bundle_complete


def _fallback(adv, lang, reason):
    # declared infeasible / verification failed: send the approved referral line, never a partial
    # instruction. 'reason' makes the refusal diagnosable.
    return {"text": adv["fallback"][lang], "feasible": False, "fallback": True, "reason": reason}


def selected_optional_weight(adv, choice):
    """The solver's own objective: fraction of optional weight whose unit was selected."""
    opt = [u for u in adv["units"] if not u["critical"]]
    w = sum(u["weight"] for u in opt) or 1
    return sum(u["weight"] for u in opt if u["id"] in choice) / w


def finish(adv, lang, B, choice):
    if choice is None:
        return _fallback(adv, lang, "no_eligible_assembly_fits")
    t = assemble(adv, choice)
    enc = sms.encoding(t)
    if sms.length_in(t, enc) > (B if enc == "gsm7" else sms.ucs_budget_for(B)):
        return _fallback(adv, lang, "assembled_message_over_budget")
    # final send-time re-check of the assembled text (lexical bundle completeness and language);
    # a failure produces the controlled referral, not an assertion
    if not BUNDLE_CHECK(t, adv, lang) or check.wrong_language(t, lang):
        return _fallback(adv, lang, "final_verification_failed")
    return {"text": t, "feasible": True, "fallback": False,
            "kinds": sorted({a["kind"] for a in choice.values()}),
            "opt_selected": selected_optional_weight(adv, choice)}
