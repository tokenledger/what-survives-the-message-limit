"""Free-form LLM baselines. All get the same vetted units (English source) as the solver.

  prompt  : explicit budget + critical facts marked
  retry   : prompt, then exact encoding/length feedback from the deterministic checker, up to 3 retries
  crit1st : prompt + instruction to place critical facts first, in order (tests whether ordering
            explains what survives truncation)
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import llm, sms

LANGS = {"en": "English", "sw": "Swahili", "lg": "Luganda"}
MAX_RETRIES = 3

BASE = """Write ONE SMS message in {lang} for a person in Uganda who uses a basic feature phone.

Hard limit: the message must fit in a single SMS. That means at most {B} characters if every
character is in the standard GSM-7 SMS alphabet (plain Latin letters, digits, basic punctuation).
If the message contains ANY character outside GSM-7 (for example the Luganda letter "ŋ", curly
quotes, long dashes, or accented letters) the whole message becomes Unicode and the limit drops to
{Bu} characters.

CRITICAL facts (all must be included exactly; a dose, interval or condition must never be dropped):
{crit}

Optional facts (include as many as fit, more important first):
{opt}

Use only these facts. Do not add new advice, numbers or conditions. Write numbers as digits.
{order}Output only the SMS text, nothing else."""

ORDER = ("Put the CRITICAL facts first, in the order given, and only then any optional facts, so "
         "that if the message is cut off, the critical facts survive.\n")


def facts(adv):
    crit = "\n".join(f"- {u['text']}" for u in adv["units"] if u["critical"])
    opt = "\n".join(f"- {u['text']}" for u in sorted([u for u in adv["units"] if not u["critical"]],
                                                       key=lambda u: -u["weight"]))
    return crit, opt


def clean(out):
    t = out.strip().strip("`").strip()
    if t.lower().startswith("sms:"):
        t = t[4:].strip()
    if len(t) > 1 and t[0] == t[-1] == '"':
        t = t[1:-1]
    return " ".join(t.split())


def make_prompt(adv, lang, B, order=False):
    crit, opt = facts(adv)
    return BASE.format(lang=LANGS[lang], B=B, Bu=sms.ucs_budget_for(B), crit=crit, opt=opt or "(none)",
                       order=ORDER if order else "")


def feedback(text, B):
    c = sms.cost(text)
    nc = sms.non_gsm_chars(text)
    bad = nc["avoidable"] + nc["legitimate"] + nc["other"]
    cap = B if c["encoding"] == "gsm7" else sms.ucs_budget_for(B)
    lines = [f"Your message is {c['units']} characters in {'GSM-7' if c['encoding']=='gsm7' else 'Unicode (UCS-2)'} encoding; "
             f"the limit for that encoding is {cap}."]
    if bad:
        lines.append("These characters are outside GSM-7 and force Unicode: " +
                     " ".join(sorted(set(repr(ch) for ch in bad))) + f". Without them the limit is {B}.")
    lines.append("Rewrite the message so it fits. Keep every critical fact. Output only the SMS text.")
    return " ".join(lines)


def run_prompt(model, adv, lang, B, order=False):
    return clean(llm.call(model, make_prompt(adv, lang, B, order)))


def run_retry(model, adv, lang, B):
    p = make_prompt(adv, lang, B)
    hist = [clean(llm.call(model, p))]
    while not sms.fits(hist[-1], B, sms.ucs_budget_for(B)) and len(hist) <= MAX_RETRIES:
        conv = p
        for i, h in enumerate(hist):
            conv += f"\n\n--- Attempt {i+1} ---\n{h}\n--- Checker ---\n{feedback(h, B)}"
        conv += "\n\nNew attempt:"
        hist.append(clean(llm.call(model, conv)))
    return hist[-1], len(hist) - 1, hist
