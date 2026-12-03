"""Deterministic SMS cost model (3GPP TS 23.038 default alphabet, no national shift tables).

GSM-7 basic characters cost 1 septet, extension-table characters cost 2 (escape + char).
Any character outside both tables forces UCS-2 for the whole message.
Single segment: 160 septets (GSM-7) or 70 UTF-16 code units (UCS-2).
Concatenated segments: 153 septets or 67 code units each (UDH overhead).
"""

GSM7_BASIC = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
GSM7_EXT = set("^{}\\[~]|€\f")

# Characters an LLM commonly inserts that have an exact GSM-7 equivalent.
# Replacing them changes nothing a reader needs; keeping them flips the message to UCS-2.
AVOIDABLE_MAP = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "ʼ": "'", "′": "'",
    "“": '"', "”": '"', "„": '"', "″": '"',
    "–": "-", "—": "-", "‒": "-", "−": "-", "‐": "-", "‑": "-",
    "…": "...", " ": " ", " ": " ", " ": " ", "​": "",
    "·": ".", "•": "-", "×": "x", "→": "->", "°": " deg ",
    "½": "1/2", "¼": "1/4", "¾": "3/4", "≤": "<=", "≥": ">=",
    "â": "a", "ê": "e", "î": "i", "ô": "o", "û": "u",
    "á": "a", "í": "i", "ó": "o", "ú": "u",
}
# Characters that are part of a language's standard orthography (not avoidable without an
# orthographic decision). Luganda velar nasal; commonly written ng' in ASCII SMS.
LEGITIMATE = {"ŋ": "ng'", "Ŋ": "Ng'"}

SINGLE = {"gsm7": 160, "ucs2": 70}
MULTI = {"gsm7": 153, "ucs2": 67}


def is_gsm7(text: str) -> bool:
    return all(c in GSM7_BASIC or c in GSM7_EXT for c in text)


def encoding(text: str) -> str:
    return "gsm7" if is_gsm7(text) else "ucs2"


def gsm7_len(text: str) -> int:
    return sum(2 if c in GSM7_EXT else 1 for c in text)


def ucs2_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def length_in(text: str, enc: str) -> int:
    return gsm7_len(text) if enc == "gsm7" else ucs2_len(text)


def cost(text: str) -> dict:
    enc = encoding(text)
    n = length_in(text, enc)
    if n <= SINGLE[enc]:
        segs = 1 if n > 0 else 0
    else:
        segs = -(-n // MULTI[enc])
    return {"encoding": enc, "units": n, "segments": segs}


def non_gsm_chars(text: str) -> dict:
    """Classify each non-GSM-7 character as avoidable, legitimate, or other."""
    out = {"avoidable": [], "legitimate": [], "other": []}
    for c in text:
        if c in GSM7_BASIC or c in GSM7_EXT:
            continue
        if c in AVOIDABLE_MAP:
            out["avoidable"].append(c)
        elif c in LEGITIMATE:
            out["legitimate"].append(c)
        else:
            out["other"].append(c)
    return out


def normalize_avoidable(text: str) -> str:
    return "".join(AVOIDABLE_MAP.get(c, c) for c in text)


def asciify_legitimate(text: str) -> str:
    return "".join(LEGITIMATE.get(c, c) for c in text)


def fits(text: str, budget_gsm: int = 160, budget_ucs: int = 70) -> bool:
    enc = encoding(text)
    return length_in(text, enc) <= (budget_gsm if enc == "gsm7" else budget_ucs)


def ucs_budget_for(budget_gsm: int) -> int:
    """UCS-2 budget paired with a GSM-7 budget: same octet payload (7/16 ratio), so 160 -> 70."""
    return (budget_gsm * 7) // 16


def truncate_to_segment(text: str) -> str:
    """What a single-segment deployment delivers: the first 160 septets / 70 code units."""
    enc = encoding(text)
    cap = SINGLE[enc]
    if enc == "ucs2":
        out, n = [], 0
        for c in text:
            k = len(c.encode("utf-16-le")) // 2
            if n + k > cap:
                break
            out.append(c); n += k
        return "".join(out)
    out, n = [], 0
    for c in text:
        k = 2 if c in GSM7_EXT else 1
        if n + k > cap:
            break
        out.append(c); n += k
    return "".join(out)


if __name__ == "__main__":
    for t in ["Give 2 tablets twice a day.", "Muwe empeke 2 emirundi 2 olunaku — ennaku 3.",
              "Abaana abali wansi w'emyaka 5", "Okunywa amazzi amaŋi", "Price [5] €"]:
        print(repr(t), cost(t), non_gsm_chars(t))
    assert cost("a" * 160)["segments"] == 1 and cost("a" * 161)["segments"] == 2
    assert cost("ŋ" * 70)["segments"] == 1 and cost("ŋ" * 71)["segments"] == 2
    assert gsm7_len("[]") == 4
    assert ucs_budget_for(160) == 70
    print("ok")
