"""Release-layer annotations for the Hugging Face dataset.

These fields exist only in the published dataset. Nothing here edits data/ or src/: those are the
inputs and code that produced the paper, and they stay byte-identical to the version that did.
`build_release.py` reads them unchanged and attaches what follows to the rows it emits.

Two kinds of annotation, both there so a caveat reaches someone who runs load_dataset() and never
reads the dataset card:

  safety(...)     per advisory -- no clinical or agronomic review was done, and two advisories
                  are documented as superseded.
  licensing(...)  per alert -- what that row's licence claim actually rests on, which differs by
                  how the row was obtained.
  lang_note(...)  per alert -- flags a row that is not in the language of the set it sits in.
"""

# ---------------------------------------------------------------- advisories

# No advisory was reviewed by a clinician or an agronomist, so expert_reviewed is false on all 60
# and is recorded per row rather than left to be inferred.
_SAFETY = {
    "health": ("clinician",
               "Author-written paraphrase of public WHO/IMCI-style guidance. The authors are not "
               "clinicians and no clinical review was carried out."),
    "agri": ("agronomist",
             "Label-STYLE illustrative values for a pilot study, not product advice. Rates, "
             "intervals and pre-harvest intervals were not taken from any specific product label."),
}

# Advisories whose underlying guidance is known to have changed since the set was written.
#
# An advisory absent from this map is NOT thereby current: it means no revision is known to us.
# Nobody qualified has checked these against current guidance, so known_superseded == False means
# "unchecked", not "up to date". The card says so too.
_SUPERSEDED = {
    "H03": "The project's licence audit records that WHO revised the zinc regimen for diarrhoea in "
           "December 2024. The 10 mg once-daily dose and 10-day duration here predate that "
           "revision. Check current WHO guidance before relying on it for anything.",
    "H04": "The project's licence audit records that WHO revised the zinc regimen for diarrhoea in "
           "December 2024. The 20 mg once-daily dose and 10-day duration here predate that "
           "revision. Check current WHO guidance before relying on it for anything.",
}


def safety(advisory_id, domain):
    role, basis = _SAFETY[domain]
    return {"deploy": False, "expert_reviewed": False, "expert_role": role, "basis": basis,
            "known_superseded": advisory_id in _SUPERSEDED,
            "note": _SUPERSEDED.get(advisory_id, "")}


# ---------------------------------------------------------------- alerts

# data/alerts*.json carry one blanket licence string, "public domain (per alert-hub feed
# <copyright>); issuing NMHS terms apply", on all 974 rows -- including the 247 that did not come
# from alert-hub. The published rows keep that original string verbatim as `license_note` and add
# `license_basis`, which states what the claim actually rests on for that row.
#
# The two sets below record the <copyright> element of each national CAP feed as saved in
# data/hazards/raw/feeds/*.xml on the date given. Those raw feeds are 223 MB and are not
# redistributed, so the declarations are recorded here; re-check them with src/scrape_hazards.py.
# A feed in neither set was never saved, so its declaration was never checked.
#
# This is a record of what each feed declares. It is not a legal opinion, and the issuing service's
# own terms were not verified for any feed.
COPYRIGHT_CHECKED = "2026-10-02"

_FEEDS_PUBLIC_DOMAIN = {
    "bf-meteo-fr", "bi-igebu-fr", "bj-meteo-fr", "cd-mettelsat-fr", "dj-meteo-fr", "et-emi-en",
    "gh-gmet-en", "gm-dwr-en", "gn-anm-fr", "gw-inm-pt", "ke-kmd-en", "km-anacm-fr", "lr-meteo-en",
    "mr-onm-fr", "mw-met-en", "mz-inam-pt", "ne-meteo-fr", "sc-meteo-en", "sd-hydro-en",
    "sd-sma-en", "sl-slmet-en", "so-snma-en", "ss-ssms-en", "td-anam-fr", "tg-anamet-fr",
    "zm-zmd-en", "zw-msd-en",
}
_FEEDS_NO_DECLARATION = {"dz-meteo-en"}   # the one saved feed with no <copyright> element at all

# Feeds whose records are not in the language of the set they sit in. The two Guinea-Bissau records
# in the French set are Portuguese ("Boletim da alerta de altas temperaturas"), as the feed code
# gw-inm-pt says. Flagged, not dropped: n=200 for French is a published number and the paper's
# French results include them.
_FEED_ACTUAL_LANG = {"gw-inm-pt": "pt"}


def channel(source):
    """How the row was obtained: alert-hub, a Wayback copy of the issuer's feed, or the issuer."""
    if source.startswith("alert-hub"):
        return "alert-hub"
    if source.startswith("Wayback"):
        return "wayback-copy-of-issuer-feed"
    return "issuer-feed"


def feed_code(source):
    """'alert-hub CAP:tz-tma-sw' -> 'tz-tma-sw'; 'NMHS CAP feed:dz-meteo-en' -> 'dz-meteo-en'."""
    return source.rsplit(":", 1)[-1].strip()


def license_basis(source):
    """What this row's public-domain claim rests on. Four values; see the dataset card."""
    ch, feed = channel(source), feed_code(source)
    if ch == "alert-hub":
        return "alert-hub-feed-copyright"
    if feed in _FEEDS_NO_DECLARATION:
        return "none-declared"
    if feed in _FEEDS_PUBLIC_DOMAIN:
        return "issuer-feed-copyright"
    return "unverified"


def license_detail(source):
    """One sentence spelling out the basis, for a reader who sees the row and not the card."""
    basis, feed = license_basis(source), feed_code(source)
    if basis == "alert-hub-feed-copyright":
        return ("The alert-hub CAP feed's <copyright> declares public domain. The issuing service's "
                "own terms apply on top and were not verified.")
    if basis == "issuer-feed-copyright":
        archived = (" This row is a Wayback Machine copy of that feed; the Internet Archive adds no "
                    "rights of its own." if channel(source) == "wayback-copy-of-issuer-feed" else "")
        return (f"The {feed} CAP feed's own <copyright> declares public domain (checked "
                f"{COPYRIGHT_CHECKED}).{archived} The issuing service's own terms apply on top and "
                f"were not verified.")
    if basis == "none-declared":
        return (f"The {feed} CAP feed carries no <copyright> element (checked {COPYRIGHT_CHECKED}), "
                f"so no licence was declared by the issuer. Public-domain status is not asserted "
                f"for this row.")
    return (f"The {feed} CAP feed was not saved, so its <copyright> element was never checked. "
            f"Public-domain status is not asserted for this row.")


def lang_note(source, lang):
    actual = _FEED_ACTUAL_LANG.get(feed_code(source))
    if actual and actual != lang:
        return (f"Written in {actual}, not {lang}: this row comes from the {feed_code(source)} feed "
                f"and sits in the {lang} set. Retained because the paper's {lang} results include "
                f"it.")
    return ""
