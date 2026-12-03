"""Second test set: real CAP weather alerts (Swahili originals from TMA; English from several NMHSs).

Units are derived deterministically from CAP fields; critical checks are exact-match, so no lexicon
is involved:
  event   (critical): the hazard nouns of the CAP event, e.g. MVUA / UPEPO / MAWIMBI
  magnitude (critical): every number stated in the first paragraph of the description
  area    (critical): every capitalised place name in areaDesc
  instruction (optional, weight 3), remaining description sentences (optional, weight 1)
Checks use the same "@concept"-free forms as the main set: numbers, plus literal "=token" checks
handled by check_alert().
"""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
import check

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "hazards", "warnings.jsonl")
OUT = os.path.join(ROOT, "data", "alerts.json")

ADJ = {  # words in CAP event names that are not the hazard noun
    "sw": set("kubwa mkali makubwa kali na ya la wa za unaofikia yanayofikia kwa saa kilomita mita "
              "angalizo tahadhari ushauri taarifa".split()),
    "en": set("moderate severe heavy strong high warning watch advisory and etc the of for wet spell "
              "lines rogue".split()),
}
FR_HAZ = {  # hazard -> (trigger keys in the alert, accepted French words in the SMS)
    "pluie": (["pluie", "rain", "wet", "averse", "pluvi"], ["pluie", "pluvi", "averse", "precipit"]),
    "orage": (["orag", "thunder", "squall", "grain"], ["orag", "grain", "foudre"]),
    "vent": (["vent", "wind", "rafale"], ["vent", "rafale"]),
    "inond": (["inond", "flood", "crue"], ["inond", "crue"]),
    "chaleur": (["chaleur", "canicule", "heat"], ["chaleur", "canicule", "chaud"]),
    "poussiere": (["poussi", "dust", "brume", "harmattan"], ["poussi", "brume", "harmattan"]),
    "houle": (["houle", "vague", "wave", "seas"], ["houle", "vague", "mer agit", "mer forte"]),
    "cyclone": (["cyclon", "tempete tropicale", "tempête tropicale", "tropical storm"], ["cyclon", "tempete", "depression"]),
    "secheresse": (["secheresse", "sécheresse", "drought"], ["secheresse"]),
}
PLACE_STOP_FR = {"Région", "Region", "Régions", "Départements", "Département", "Commune", "Communes", "Nord",
                 "Sud", "Est", "Ouest", "Centre", "Les", "La", "Le", "Des", "De", "Et", "Dans", "Partie",
                 "Pays", "Zone", "Zones", "L'ensemble", "Ensemble", "Tout", "Toute", "Toutes", "Tous", "Littoral", "Inondation", "Sud-est", "Sud-ouest", "Nord-est", "Nord-ouest"}
PLACE_STOP = {"Mikoa", "Mkoa", "Maeneo", "Ukanda", "Pwani", "Ziwa", "Bahari", "Visiwa", "Wilaya", "Baadhi",
              "Coastal", "Areas", "Area", "The", "Of", "And", "Region", "Regions", "Counties", "County",
              "Liberia", "Algeria", "Tanzania", "Kenya", "Gambia", "Ethiopia", "Zambia", "South", "Sudan",
              "North", "East", "West", "Central", "Upper", "Lower", "Hindi", "Viktoria", "Victoria",
              "Nyasa", "Tanganyika", "Kaskazini", "Kusini", "Mashariki", "Magharibi", "Kati", "Nyanda",
              "Juu", "Kanda", "Mwa", "Pamoja"}
LEVELS_SW = ["tahadhari", "angalizo", "ushauri"]  # TMA: warning > advisory-watch > advice


def norm(t):
    return re.sub(r"\s+", " ", (t or "")).strip()


def sentences(t):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n{2,}", t or "") if len(s.strip()) > 3]


def event_tokens(event, lang):
    toks = [w.lower() for w in re.findall(r"[A-Za-z']+", event)]
    keep = [w for w in toks if w not in ADJ.get(lang, set()) and len(w) > 2]
    return sorted(set(keep))[:3]


def fr_hazards(ev, head):
    """Checks of the form '=a|b|c' (any accepted word for that hazard)."""
    t = fold((ev or "") + " " + (head or ""))
    hz = [h for h, (keys, _) in FR_HAZ.items() if any(fold(k) in t for k in keys)][:3]
    return ["|".join(FR_HAZ[h][1]) for h in hz]


def place_names(area, stop_extra=()):
    names = re.findall(r"\b([A-Z][a-zA-Z'\-]{2,}(?:[ \-][A-Z][a-zA-Z'\-]{2,})?)\b", area or "")
    out = []
    for n in names:
        if n.split()[0] in PLACE_STOP or n.split()[0] in stop_extra or n.upper() == n and len(n) > 3 and n.isalpha() and n in PLACE_STOP:
            continue
        if n not in out:
            out.append(n)
    if not out and area and area.isupper():  # e.g. "EL-TARF"
        out = [area.strip()]
    return out


def build():
    rows = [json.loads(l) for l in open(SRC)]
    seen, alerts = set(), []
    for r in rows:
        lang = r.get("language")
        if lang not in ("sw", "en") or r.get("kind") != "cap_alert":
            continue
        desc, area, ev = norm(r.get("description")), norm(r.get("area")), norm(r.get("event"))
        instr, head = norm(r.get("instruction")), norm(r.get("headline"))
        key = (lang, desc, area)
        if key in seen or not (desc or instr):
            continue
        seen.add(key)
        sents = sentences(r.get("description") or "")
        first = sents[0] if sents else head
        nums = sorted({v for v, _, _ in check.numbers(first, lang)})
        places = place_names(area)
        evt = event_tokens(ev or head, lang)
        units = []
        if lang == "sw":
            lv = next((w for w in LEVELS_SW if w in (desc + " " + head).lower()[:80]), None)
            u0 = (f"{lv.upper()}: " if lv else "") + (ev or head)
            c0 = (["=" + lv] if lv else []) + ["=" + t for t in evt]
        else:
            sev = norm(r.get("severity"))
            lv = sev.lower() if sev.lower() in ("minor", "moderate", "severe", "extreme") else None
            u0 = (f"{sev} " if lv else "") + (ev or head) + " warning"
            c0 = (["=" + lv] if lv else []) + ["=" + t for t in evt]
        units.append({"id": "u0", "text": u0.rstrip(".") + ".", "critical": True, "weight": 0, "checks": c0})
        if nums:  # magnitudes / dates; the area list is a separate unit
            units.append({"id": "u1", "text": first, "critical": True, "weight": 0, "checks": nums})
        if places:
            units.append({"id": "u2", "text": area, "critical": True, "weight": 0, "checks": ["=" + p for p in places]})
        if instr:
            units.append({"id": "u3", "text": instr, "critical": False, "weight": 3, "checks": []})
        for i, s in enumerate(sents[1:4]):
            units.append({"id": f"u{4+i}", "text": s, "critical": False, "weight": 1, "checks": []})
        aid = f"W{len(alerts):04d}"
        alerts.append({"id": aid, "domain": "weather", "lang_src": lang, "country": r.get("country"),
                       "date": r.get("date"), "source": r.get("source"), "url": r.get("url"),
                       "license": r.get("license"), "title": head or ev, "units": units,
                       "fallback": {"sw": "Fuatilia taarifa za hali ya hewa kutoka TMA.",
                                    "en": "Follow official weather updates."}})
    # English: keep at most EN_MAX distinct alerts, at most EN_PER_COUNTRY per country (diversity)
    import random
    random.seed(0)
    en = [x for x in alerts if x["lang_src"] == "en"]
    random.shuffle(en)
    per, keep = {}, []
    for x in en:
        c = x["country"]
        if per.get(c, 0) < EN_PER_COUNTRY and len(keep) < EN_MAX:
            per[c] = per.get(c, 0) + 1
            keep.append(x)
    alerts = [x for x in alerts if x["lang_src"] == "sw"] + sorted(keep, key=lambda x: x["date"] or "")
    for i, x in enumerate(alerts):
        x["id"] = f"W{i:04d}"
    return alerts


EN_MAX, EN_PER_COUNTRY = 400, 40
FR_MAX, FR_PER_COUNTRY = 200, 25


def build_fr():
    import random
    rows = [json.loads(l) for l in open(SRC)]
    seen, out = set(), []
    for r in rows:
        if r.get("language") != "fr" or r.get("kind") != "cap_alert":
            continue
        desc, area, ev = norm(r.get("description")), norm(r.get("area")), norm(r.get("event"))
        instr, head = norm(r.get("instruction")), norm(r.get("headline"))
        key = (desc, area)
        if key in seen or not (desc or instr):
            continue
        seen.add(key)
        sents = sentences(r.get("description") or "")
        first = sents[0] if sents else head
        nums = sorted({v for v, _, _ in check.numbers(first, "fr")})
        places = place_names(area, PLACE_STOP_FR)
        haz = fr_hazards(ev, head)
        sev = norm(r.get("severity"))
        lvmap = {"minor": "mineur", "moderate": "modéré", "severe": "sévère", "extreme": "extrême"}
        lv = lvmap.get(sev.lower())
        units = [{"id": "u0", "text": (f"Vigilance {lv} : " if lv else "") + (head or ev) + ".",
                  "critical": True, "weight": 0, "checks": ["=" + h for h in haz]}]
        if nums:
            units.append({"id": "u1", "text": first, "critical": True, "weight": 0, "checks": nums})
        if places:
            units.append({"id": "u2", "text": area, "critical": True, "weight": 0, "checks": ["=" + p for p in places]})
        if instr:
            units.append({"id": "u3", "text": instr, "critical": False, "weight": 3, "checks": []})
        for i, sx in enumerate(sents[1:4]):
            units.append({"id": f"u{4+i}", "text": sx, "critical": False, "weight": 1, "checks": []})
        if not any(u["checks"] for u in units if u["critical"]):
            continue
        out.append({"id": "", "domain": "weather", "lang_src": "fr", "country": r.get("country"),
                    "date": r.get("date"), "source": r.get("source"), "url": r.get("url"),
                    "license": r.get("license"), "title": head or ev, "units": units,
                    "fallback": {"fr": "Suivez les bulletins météo officiels."}})
    random.seed(0); random.shuffle(out)
    per, keep = {}, []
    for x in out:
        if per.get(x["country"], 0) < FR_PER_COUNTRY and len(keep) < FR_MAX:
            per[x["country"]] = per.get(x["country"], 0) + 1
            keep.append(x)
    for i, x in enumerate(keep):
        x["id"] = f"F{i:04d}"
    return keep


def fold(t):
    import unicodedata
    return "".join(ch for ch in unicodedata.normalize("NFKD", t.lower()) if not unicodedata.combining(ch))


def check_alert_unit(text, unit, lang=None):
    """lang is passed to check.numbers (French reads "2,5" as 2.5)."""
    low = fold(text)
    for c in unit["checks"]:
        if c.startswith("="):
            if not any(fold(alt) in low for alt in c[1:].split("|")):
                return False
        elif not any(v == c for v, _, _ in check.numbers(text, lang)):
            return False
    return True


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "fr":
        a = build_fr()
        json.dump(a, open(os.path.join(ROOT, "data", "alerts_fr.json"), "w"), ensure_ascii=False, indent=1)
        import collections
        print(len(a), "French alerts;", len({x["country"] for x in a}), "countries")
        for x in a[:3]:
            print(x["id"], x["country"], [(u["id"], u["checks"]) for u in x["units"] if u["critical"]])
        sys.exit()
    a = build()
    json.dump(a, open(OUT, "w"), ensure_ascii=False, indent=1)
    import collections
    print(len(a), collections.Counter(x["lang_src"] for x in a))
    nchk = [sum(len(u["checks"]) for u in x["units"] if u["critical"]) for x in a]
    print("critical checks per alert: median", sorted(nchk)[len(nchk)//2], "zero-check alerts", sum(n == 0 for n in nchk))
    for x in a[:2] + a[-2:]:
        print(x["id"], x["lang_src"], [(u["id"], u["checks"]) for u in x["units"] if u["critical"]])
