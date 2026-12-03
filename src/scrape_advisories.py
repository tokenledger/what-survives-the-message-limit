#!/usr/bin/env python3
"""Build a corpus of government travel advisories for the 54 African countries,
current and historical (Internet Archive Wayback Machine), split into sections.

Sources: US State Dept, UK FCDO (GOV.UK content API + archived fco.gov.uk),
Canada (travel.gc.ca / voyage.gc.ca), Australia (smartraveller / dfat).

Phases (each is resumable; raw responses are cached under data/scraped/raw/):
  1. discover  - find per-country URLs for every historical URL pattern
                 (archived index pages + CDX prefix listings) and the
                 one-snapshot-per-year capture list (CDX collapse=timestamp:4)
  2. fetch     - priority queue: current pages first, then historical years in
                 strides (every 4th year, then every 2nd, then the rest), then
                 sub-pages of multi-part advisories; stops at --minutes deadline
  3. parse     - section splitting, boilerplate removal, section typing, dedup
                 -> data/scraped/advisories.jsonl + data/scraped/README.md stats

Usage:
  python3 src/scrape_advisories.py --minutes 70          # discover+fetch+parse
  python3 src/scrape_advisories.py --parse-only          # rebuild jsonl from cache

Politeness: descriptive User-Agent, robots.txt checked for live hosts,
<= 1 request/second per host, exponential backoff, a host is disabled after
repeated 403/429 responses.
"""
import argparse
import collections
import datetime as dt
import gzip
import hashlib
import heapq
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor

import requests
from bs4 import BeautifulSoup, Comment, NavigableString

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "scraped")
RAW = os.path.join(OUT, "raw")
MANIFEST = os.path.join(OUT, "fetch_manifest.jsonl")
LOG = os.path.join(OUT, "scrape_log.txt")
UA = ("AdvisoryCorpusResearchBot/1.0 (academic research corpus of public travel "
      "advisories; python-requests; 1 req/s)")
TODAY = dt.date.today().isoformat()

LICENSES = {
    "us_state": "Public domain (U.S. Government work, 17 U.S.C. 105)",
    "uk_fcdo": "Open Government Licence v3.0 (Crown copyright)",
    "canada": "Open Government Licence - Canada",
    "australia": "CC BY 4.0 (Commonwealth of Australia, Smartraveller)",
}

# name, iso2, FIPS 10-4 (used by old fco.gov.uk URLs), extra aliases
COUNTRIES = [
    ("Algeria", "DZ", "AG", []), ("Angola", "AO", "AO", []), ("Benin", "BJ", "BN", []),
    ("Botswana", "BW", "BC", []), ("Burkina Faso", "BF", "UV", []), ("Burundi", "BI", "BY", []),
    ("Cabo Verde", "CV", "CV", ["cape verde", "cape verde islands"]),
    ("Cameroon", "CM", "CM", []),
    ("Central African Republic", "CF", "CT", ["car"]), ("Chad", "TD", "CD", []),
    ("Comoros", "KM", "CN", ["comoro islands", "union of the comoros"]),
    ("Republic of the Congo", "CG", "CF", ["congo", "republic of congo", "congo republic",
                                           "congo republic of the", "congo republic of",
                                           "congo brazzaville", "republic of the congo brazzaville"]),
    ("Democratic Republic of the Congo", "CD", "CG", [
        "democratic republic of congo", "drc", "droc", "dr congo", "congo democratic republic",
        "congo democratic republic of the", "congo democratic republic of", "congo kinshasa",
        "zaire", "democratic republic of the congo drc", "congo dem rep"]),
    ("Djibouti", "DJ", "DJ", []), ("Egypt", "EG", "EG", []),
    ("Equatorial Guinea", "GQ", "EK", []), ("Eritrea", "ER", "ER", []),
    ("Eswatini", "SZ", "WZ", ["swaziland", "eswatini swaziland", "swaziland eswatini", "kingdom of eswatini"]),
    ("Ethiopia", "ET", "ET", []), ("Gabon", "GA", "GB", []),
    ("Gambia", "GM", "GA", ["the gambia", "gambia the"]), ("Ghana", "GH", "GH", []),
    ("Guinea", "GN", "GV", []), ("Guinea-Bissau", "GW", "PU", ["guinea bissau"]),
    ("Cote d'Ivoire", "CI", "IV", ["ivory coast", "cote d ivoire", "cote divoire ivory coast",
                                    "cote d ivoire ivory coast", "cote divoire"]),
    ("Kenya", "KE", "KE", []), ("Lesotho", "LS", "LT", []), ("Liberia", "LR", "LI", []),
    ("Libya", "LY", "LY", []), ("Madagascar", "MG", "MA", []), ("Malawi", "MW", "MI", []),
    ("Mali", "ML", "ML", []), ("Mauritania", "MR", "MR", []), ("Mauritius", "MU", "MP", []),
    ("Morocco", "MA", "MO", []), ("Mozambique", "MZ", "MZ", []), ("Namibia", "NA", "WA", []),
    ("Niger", "NE", "NG", []), ("Nigeria", "NG", "NI", []), ("Rwanda", "RW", "RW", []),
    ("Sao Tome and Principe", "ST", "TP", ["sao tome principe", "sao tome"]),
    ("Senegal", "SN", "SG", []), ("Seychelles", "SC", "SE", []),
    ("Sierra Leone", "SL", "SL", []), ("Somalia", "SO", "SO", []),
    ("South Africa", "ZA", "SF", []), ("South Sudan", "SS", "OD", []),
    ("Sudan", "SD", "SU", []), ("Tanzania", "TZ", "TZ", ["tanzania zanzibar", "united republic of tanzania"]),
    ("Togo", "TG", "TO", []), ("Tunisia", "TN", "TS", []), ("Uganda", "UG", "UG", []),
    ("Zambia", "ZM", "ZA", []), ("Zimbabwe", "ZW", "ZI", []),
]
ISO2NAME = {c[1]: c[0] for c in COUNTRIES}


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(\s*\d[\d/ ]*\)", " ", s)          # "(4/3/98)" dates in old indexes
    s = re.sub(r"\btravel advi[cs]e\b|\btravel advisory\b", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


ALIAS = {}
for _n, _iso, _f, _al in COUNTRIES:
    for a in [_n] + _al:
        ALIAS[norm(a)] = _iso


def match_country(text):
    """Map a link text or URL slug to an ISO2 code (exact alias match)."""
    raw = re.sub(r"\.(html?|aspx?)$", "", text.strip())
    for cand in (raw, re.sub(r"\([^)]*\)", " ", raw)):
        t = re.sub(r"^\d+", "", norm(cand))
        for t2 in (t, re.sub(r"^the", "", t)):
            if t2 in ALIAS:
                return ALIAS[t2]
    return None


# ----------------------------------------------------------------------------
# logging / http
_log_lock = threading.Lock()


def log(msg):
    line = f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}"
    with _log_lock:
        print(line, flush=True)
        with open(LOG, "a") as f:
            f.write(line + "\n")


class Http:
    def __init__(self, min_interval=1.0):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        self.min_interval = min_interval
        self.next_ok = collections.defaultdict(float)
        self.lock = threading.Lock()
        self.blocks = collections.Counter()
        self.disabled = set()
        self.robots = {}
        self.nreq = collections.Counter()

    def _wait(self, host):
        while True:
            with self.lock:
                now = time.time()
                if now >= self.next_ok[host]:
                    self.next_ok[host] = now + self.min_interval
                    return
                delay = self.next_ok[host] - now
            time.sleep(delay)

    def allowed(self, url):
        p = urllib.parse.urlparse(url)
        if p.netloc == "web.archive.org":
            return True
        if p.netloc not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                self._wait(p.netloc)
                r = self.s.get(f"{p.scheme}://{p.netloc}/robots.txt", timeout=30)
                if r.status_code == 200 and "<html" not in r.text[:200].lower():
                    rp.parse(r.text.splitlines())
                elif r.status_code in (401, 403):
                    rp.disallow_all = True
                    log(f"robots.txt for {p.netloc} returned {r.status_code}; treating host as blocked")
                else:
                    rp.allow_all = True
            except Exception as e:
                log(f"robots.txt for {p.netloc} unreachable ({e.__class__.__name__}); host skipped")
                rp.disallow_all = True
            self.robots[p.netloc] = rp
        return self.robots[p.netloc].can_fetch(UA, url)

    def get(self, url, tries=4, timeout=60):
        host = urllib.parse.urlparse(url).netloc
        if host in self.disabled:
            return None, "host-disabled"
        if not self.allowed(url):
            return None, "robots-disallowed-or-unreachable"
        last = None
        for i in range(tries):
            self._wait(host)
            self.nreq[host] += 1
            try:
                r = self.s.get(url, timeout=timeout, allow_redirects=True)
            except Exception as e:
                last = e.__class__.__name__
                time.sleep(2 ** i * 2)
                continue
            if r.status_code == 200:
                self.blocks[host] = 0
                return r, "ok"
            last = str(r.status_code)
            if host == "web.archive.org" and r.headers.get("memento-datetime"):
                return None, "archived-" + last  # the capture itself is an error page; no retry
            if r.status_code in (403, 429):
                self.blocks[host] += 1
                if self.blocks[host] >= 8 and host != "web.archive.org" or self.blocks[host] >= 25:
                    self.disabled.add(host)
                    log(f"!! disabling host {host} after repeated {r.status_code}")
                    return None, last
                ra = r.headers.get("Retry-After")
                wait = int(ra) if ra and ra.isdigit() else 10 * 2 ** i
                if r.status_code == 403 and host != "web.archive.org":
                    return None, last  # a block, not a throttle; don't hammer
                time.sleep(min(wait, 120))
                continue
            if r.status_code in (404, 410):
                return None, last
            time.sleep(2 ** i * 3)  # 5xx / Wayback "temporarily offline"
        return None, last


HTTP = Http()


def cache_path(key, ext="html.gz"):
    h = hashlib.sha1(key.encode()).hexdigest()
    return os.path.join(RAW, h[:2], f"{h}.{ext}")


def cached_get(url, key=None):
    """GET with on-disk cache. Returns (bytes|None, final_url, status)."""
    key = key or url
    p = cache_path(key)
    meta = p + ".meta"
    if os.path.exists(p):
        with gzip.open(p) as f:
            data = f.read()
        final = json.load(open(meta))["final_url"] if os.path.exists(meta) else url
        return data, final, "cached"
    if os.path.exists(meta):
        m = json.load(open(meta))
        if m.get("status") in ("404", "410"):
            return None, url, m["status"]
    r, st = HTTP.get(url)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if r is None:
        if st in ("404", "410"):
            json.dump({"status": st, "final_url": url}, open(meta, "w"))
        return None, url, st
    with gzip.open(p, "wb") as f:
        f.write(r.content)
    json.dump({"status": "ok", "final_url": r.url}, open(meta, "w"))
    return r.content, r.url, "ok"


def cdx(params):
    q = dict(params)
    q.setdefault("output", "json")
    url = "http://web.archive.org/cdx/search/cdx?" + urllib.parse.urlencode(q)
    data, _, st = cached_get(url)
    if data is None:
        return None
    try:
        rows = json.loads(data.decode("utf-8", "ignore") or "[]")
    except Exception:
        # Wayback sometimes returns an HTML error page with status 200; uncache it
        try:
            os.remove(cache_path(url))
        except OSError:
            pass
        return None
    if not rows:
        return []
    head = rows[0]
    return [dict(zip(head, r)) for r in rows[1:]]


def wb_url(ts, original):
    return f"https://web.archive.org/web/{ts}id_/{original}"


def wb_ts_from(final_url, fallback):
    m = re.search(r"web\.archive\.org/web/(\d{8,14})", final_url or "")
    return m.group(1) if m else fallback


# ----------------------------------------------------------------------------
# discovery
def strip_url(u):
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r":80/", "/", u)
    u = re.sub(r";jsessionid=[^?]*", "", u)
    return u


def listing(prefix, extra=None):
    """Unique archived URLs under a prefix (CDX collapse=urlkey)."""
    p = {"url": prefix, "matchType": "prefix", "fl": "original", "collapse": "urlkey",
         "filter": "statuscode:200", "limit": "20000"}
    if extra:
        p.update(extra)
    rows = cdx(p)
    if rows is None:
        log(f"listing failed: {prefix}")
        return []
    return [r["original"] for r in rows]


def index_links(ts, url, href_re):
    """Country links from an archived index page: {iso2: href}."""
    data, final, st = cached_get(wb_url(ts, url))
    out = {}
    if not data:
        log(f"index fetch failed {url} @{ts}: {st}")
        return out
    soup = BeautifulSoup(data, "html.parser")
    for a in soup.find_all("a", href=True):
        if not re.search(href_re, a["href"]):
            continue
        txt = a.get_text(" ", strip=True)
        iso = match_country(txt) or match_country(a["href"].rsplit("/", 1)[-1].split("?")[0])
        if iso and iso not in out:
            out[iso] = urllib.parse.urljoin(url, a["href"])
    return out


def discover():
    """Return list of pattern dicts: {source, pattern, iso2, url}."""
    pats = []

    def add(source, pattern, iso, url):
        pats.append({"source": source, "pattern": pattern, "iso2": iso, "url": url})

    # --- US State ---------------------------------------------------------
    for ts in ("19980601", "20010601"):
        for iso, u in index_links(ts, "http://travel.state.gov/travel_warnings.html",
                                  r"^[a-z_'\-]+\.html$").items():
            if "warning" in u:
                continue
            if not any(p["pattern"] == "us_cis_1990s" and p["iso2"] == iso for p in pats):
                add("us_state", "us_cis_1990s", iso, strip_url(u))
    for iso, u in index_links("20080601", "http://travel.state.gov/travel/cis_pa_tw/cis/cis_1765.html",
                              r"cis_\d+\.html").items():
        add("us_state", "us_cis_2003_2013", iso, strip_url(u))
    for pattern, prefix, rx in [
        ("us_passports_english", "travel.state.gov/content/passports/english/country/", r"/country/([a-z\-]+)\.html$"),
        ("us_passports_en", "travel.state.gov/content/passports/en/country/", r"/country/([a-z\-]+)\.html$"),
        ("us_country_info", "travel.state.gov/content/travel/en/international-travel/International-Travel-Country-Information-Pages/",
         r"/International-Travel-Country-Information-Pages/([^/?]+)\.html$"),
        ("us_travel_advisory", "travel.state.gov/content/travel/en/traveladvisories/traveladvisories/",
         r"/traveladvisories/([a-z\-]+)-travel-advisory\.html$"),
    ]:
        seen = set()
        for u in listing(prefix):
            m = re.search(rx, strip_url(u), re.I)
            if not m:
                continue
            iso = match_country(urllib.parse.unquote(m.group(1)))
            if iso and iso not in seen:
                seen.add(iso)
                add("us_state", pattern, iso, strip_url(u).split("?")[0])

    # --- UK ---------------------------------------------------------------
    for _n, iso, fips, _a in COUNTRIES:
        add("uk_fcdo", "uk_fco_countryadvice_asp", iso, f"www.fco.gov.uk/travel/countryadvice.asp?{fips}")
    seen = set()
    for u in listing("www.fco.gov.uk/en/travel-and-living-abroad/travel-advice-by-country/"):
        m = re.search(r"travel-advice-by-country/([a-z\-]+)/([^/?;]+)/?$", strip_url(u))
        if not m or m.group(1) not in ("sub-saharan-africa", "middle-east-north-africa"):
            continue
        iso = match_country(urllib.parse.unquote(m.group(2)))
        if iso and iso not in seen:
            seen.add(iso)
            add("uk_fcdo", "uk_fco_2007_2012", iso, strip_url(u).rstrip("/"))
    govuk = govuk_slugs()
    for iso, slug in govuk.items():
        add("uk_fcdo", "uk_govuk_html", iso, f"www.gov.uk/foreign-travel-advice/{slug}")

    # --- Canada -----------------------------------------------------------
    ca_ids = index_links("20100601", "http://www.voyage.gc.ca/countries_pays/menu-eng.asp", r"id=\d+")
    for iso, u in ca_ids.items():
        cid = re.search(r"id=(\d+)", u).group(1)
        add("canada", "ca_voyage_2007_2012", iso, f"www.voyage.gc.ca/countries_pays/report_rapport-eng.asp?id={cid}")
        add("canada", "ca_voyage_2002_2006", iso, f"www.voyage.gc.ca/dest/report-en.asp?country={cid}")
    seen = set()
    for u in listing("travel.gc.ca/destinations/"):
        m = re.search(r"travel\.gc\.ca/destinations/([a-z\-]+)/?$", strip_url(u))
        if m:
            iso = match_country(m.group(1))
            if iso and iso not in seen:
                seen.add(iso)
                add("canada", "ca_travel_gc_ca", iso, f"travel.gc.ca/destinations/{m.group(1)}")

    # --- Australia --------------------------------------------------------
    for pattern, prefix, rx in [
        ("au_dfat_consular", "www.dfat.gov.au/consular/advice/", r"/consular/advice/([a-z_\-]+)\.html$"),
        ("au_zwcgi", "www.smartraveller.gov.au/zw-cgi/view/Advice/", r"/Advice/([A-Za-z_%\-]+)$"),
        ("au_pages_aspx", "smartraveller.gov.au/Countries/africa/", r"/Pages/([a-z_\-]+)\.aspx$"),
        ("au_destinations", "www.smartraveller.gov.au/destinations/africa/", r"/destinations/africa/([a-z\-]+)/?$"),
    ]:
        seen = set()
        for u in listing(prefix):
            m = re.search(rx, strip_url(u), re.I)
            if not m:
                continue
            iso = match_country(urllib.parse.unquote(m.group(1)).replace("_", " "))
            if iso and iso not in seen:
                seen.add(iso)
                add("australia", pattern, iso, strip_url(u).rstrip("/"))
    return pats


def govuk_slugs():
    data, _, st = cached_get("https://www.gov.uk/api/content/foreign-travel-advice", key="govuk-index-" + TODAY)
    out = {}
    if not data:
        log(f"gov.uk index failed: {st}")
        return out
    for c in json.loads(data)["links"]["children"]:
        iso = match_country(c["title"])
        if iso:
            out[iso] = c["base_path"].rsplit("/", 1)[-1]
    return out


ERAS = {
    "us_cis_1990s": (1996, 2004), "us_cis_2003_2013": (2003, 2013),
    "us_passports_english": (2013, 2015), "us_passports_en": (2015, 2018),
    "us_country_info": (2017, 2026), "us_travel_advisory": (2018, 2026),
    "uk_fco_countryadvice_asp": (1997, 2003), "uk_fco_2007_2012": (2007, 2012),
    "uk_govuk_html": (2013, 2025),
    "ca_voyage_2002_2006": (2002, 2006), "ca_voyage_2007_2012": (2007, 2012),
    "ca_travel_gc_ca": (2013, 2025),
    "au_dfat_consular": (1997, 2004), "au_zwcgi": (2003, 2013),
    "au_pages_aspx": (2013, 2019), "au_destinations": (2019, 2026),
}


def spread(years):
    """Order years so that any prefix is spread over the whole range (middle, ends, bisections)."""
    if len(years) <= 2:
        return years
    out, segs = [years[len(years) // 2], years[0], years[-1]], [(0, len(years) // 2), (len(years) // 2, len(years) - 1)]
    while segs:
        nxt = []
        for a, b in segs:
            if b - a > 1:
                m = (a + b) // 2
                out.append(years[m])
                nxt += [(a, m), (m, b)]
        segs = nxt
    return [y for i, y in enumerate(out) if y not in out[:i]]


def yearly_captures(url):
    rows = cdx({"url": url, "fl": "timestamp,original,statuscode", "filter": "statuscode:200",
                "collapse": "timestamp:4"})
    return rows or []


# ----------------------------------------------------------------------------
# fetch
MANI_LOCK = threading.Lock()


def manifest_write(rec):
    with MANI_LOCK:
        with open(MANIFEST, "a") as f:
            f.write(json.dumps(rec) + "\n")


def load_manifest():
    out = {}
    if os.path.exists(MANIFEST):
        for line in open(MANIFEST):
            r = json.loads(line)
            out[r["key"]] = r
    return out


PART_RES = {
    "uk_govuk_html": r"^/foreign-travel-advice/{slug}/[a-z0-9\-]+$",
    "uk_fco_2007_2012": r"\?ta=[A-Za-z]+&pg=\d+$",
}


def find_parts(pattern, html, page_url):
    if pattern not in PART_RES:
        return []
    soup = BeautifulSoup(html, "html.parser")
    out = []
    if pattern == "uk_govuk_html":
        slug = page_url.rstrip("/").rsplit("/", 1)[-1]
        rx = PART_RES[pattern].format(slug=re.escape(slug))
    else:
        rx = PART_RES[pattern]
    for a in soup.find_all("a", href=True):
        href = a["href"]
        href = re.sub(r"^(https?://web\.archive\.org)?/web/\d+(id_)?/", "", href)
        path = urllib.parse.urlparse(href if "://" in href else "http://x" + href).path
        q = urllib.parse.urlparse(href).query
        cand = path if pattern == "uk_govuk_html" else ("?" + q if q else "")
        if re.search(rx, cand):
            full = urllib.parse.urljoin("http://" + page_url, href if "://" in href else href)
            full = strip_url(full)
            if full not in out:
                out.append(full)
    out = [u for u in out if not re.search(r"money|help|getting-help|support|contact|general&|travel-advice-help", u, re.I)]
    return out[:8]


def run_fetch(minutes):
    deadline = time.time() + minutes * 60
    done = load_manifest()
    t0 = time.time()

    # ---- current pages (tier 0) -------------------------------------------
    log("== current: UK GOV.UK content API")
    govuk = govuk_slugs()
    for iso, slug in govuk.items():
        key = f"uk_fcdo|current|{iso}|{TODAY[:7]}"
        if key in done:
            continue
        api = f"https://www.gov.uk/api/content/foreign-travel-advice/{slug}"
        data, final, st = cached_get(api, key="api-" + api + TODAY[:7])
        manifest_write({"key": key, "source": "uk_fcdo", "pattern": "uk_govuk_api", "iso2": iso,
                        "snapshot": TODAY, "url": f"https://www.gov.uk/foreign-travel-advice/{slug}",
                        "archived_url": None, "fetch_key": "api-" + api + TODAY[:7],
                        "status": st, "kind": "api"})
    log("== current: Canada travel.gc.ca (live)")
    ca_live = {}
    data, _, st = cached_get("https://travel.gc.ca/travelling/advisories", key="ca-index-" + TODAY[:7])
    if data:
        soup = BeautifulSoup(data, "html.parser")
        for a in soup.find_all("a", href=True):
            m = re.search(r"/destinations/([a-z\-]+)$", a["href"])
            if m:
                iso = match_country(a.get_text(" ", strip=True)) or match_country(m.group(1))
                if iso:
                    ca_live[iso] = "https://travel.gc.ca/destinations/" + m.group(1)
    for iso, u in ca_live.items():
        key = f"canada|current|{iso}|{TODAY[:7]}"
        if key in done:
            continue
        data, final, st = cached_get(u, key=u + "#" + TODAY[:7])
        manifest_write({"key": key, "source": "canada", "pattern": "ca_travel_gc_ca", "iso2": iso,
                        "snapshot": TODAY, "url": u, "archived_url": None,
                        "fetch_key": u + "#" + TODAY[:7], "status": st, "kind": "html"})
    live_status = {}
    for src, probe in [("us_state", "https://travel.state.gov/content/travel/en/traveladvisories/traveladvisories/kenya-travel-advisory.html"),
                       ("australia", "https://www.smartraveller.gov.au/destinations/africa/kenya")]:
        data, _, st = cached_get(probe, key=probe + "#" + TODAY[:7])
        live_status[src] = st
        log(f"live probe {src}: {st}")

    # ---- discovery ----------------------------------------------------------
    log("== discovery")
    pats = discover()
    log(f"discovered {len(pats)} (source, pattern, country) URLs")
    json.dump(pats, open(os.path.join(OUT, "discovered_patterns.json"), "w"), indent=0)

    # ---- build task queue ---------------------------------------------------
    # Per-URL CDX year queries proved too slow/flaky (503s, ~7 s each), so each
    # year is requested directly as https://web.archive.org/web/<YYYY>0701id_/<url>;
    # the Wayback Machine redirects to the nearest capture, whose real timestamp
    # is recorded (duplicate captures are skipped). Years are limited to the era
    # in which each URL pattern was live, and ordered breadth-first across eras.
    heap = []
    cnt = 0
    latest_pats = {"us_state": ("us_travel_advisory", "us_country_info"), "australia": ("au_destinations",)}
    for p in pats:
        y0, y1 = ERAS[p["pattern"]]
        if p["source"] in latest_pats and p["pattern"] in latest_pats[p["source"]] \
                and live_status.get(p["source"]) not in ("ok", "cached"):
            # newest capture that is a real page: try today, then step back (recent
            # captures of travel.state.gov are often Cloudflare 403 pages)
            fallbacks = ["20260101", "20250701", "20250101", "20240701"]
            heapq.heappush(heap, (0, cnt, dict(p, ts=TODAY.replace("-", ""), original=p["url"], latest=True,
                                               fallbacks=fallbacks)))
            cnt += 1
        for rank, y in enumerate(spread(list(range(y0, y1 + 1)))):
            heapq.heappush(heap, (1 + rank, cnt, dict(p, ts=f"{y}0701", original=p["url"])))
            cnt += 1
    log(f"{len(heap)} snapshot tasks queued; deadline in {(deadline - time.time()) / 60:.1f} min")
    seen_caps = set()
    for r in done.values():
        if r.get("final_ts"):
            seen_caps.add((r["pattern"], r["iso2"], r.get("part", ""), r["final_ts"]))

    hlock = threading.Lock()

    def worker():
        nonlocal cnt
        while time.time() < deadline:
            with hlock:
                if not heap:
                    return
                prio, _, t = heapq.heappop(heap)
            key = f"{t['source']}|{t['pattern']}|{t['iso2']}|{'latest' if t.get('latest') else t['ts'][:4]}|{t.get('part', '')}"
            if key in done:
                continue
            arch = wb_url(t["ts"], "http://" + t["original"])
            data, final, st = cached_get(arch)
            if data is None and t.get("fallbacks"):
                with hlock:
                    heapq.heappush(heap, (prio, cnt, dict(t, ts=t["fallbacks"][0], fallbacks=t["fallbacks"][1:])))
                    cnt += 1
                continue
            ts = wb_ts_from(final, t["ts"])
            cap = (t["pattern"], t["iso2"], t.get("part", ""), ts)
            with hlock:
                dup = cap in seen_caps
                seen_caps.add(cap)
            if data and dup:
                st = "dup-capture"
            scheme = "https://" if ts[:4] >= "2014" else "http://"
            rec = {"key": key, "source": t["source"], "pattern": t["pattern"], "iso2": t["iso2"],
                   "snapshot": f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}", "url": scheme + strip_url(t["original"]),
                   "archived_url": f"https://web.archive.org/web/{ts}/{scheme}{strip_url(t['original'])}",
                   "fetch_key": arch, "status": st, "kind": "html", "part": t.get("part", ""), "final_ts": ts}
            manifest_write(rec)
            done[key] = rec
            if data and not dup and not t.get("part"):
                for i, pu in enumerate(find_parts(t["pattern"], data, strip_url(t["original"]))):
                    with hlock:
                        heapq.heappush(heap, (prio + 1.5, cnt, dict(t, original=pu, part=pu, ts=ts)))
                        cnt += 1

    with ThreadPoolExecutor(3) as ex:
        futs = [ex.submit(worker) for _ in range(3)]
        last_report = time.time()
        while any(not f.done() for f in futs):
            time.sleep(5)
            if time.time() - last_report > 120:
                last_report = time.time()
                log(f"progress: {len(done)} manifest entries, {len(heap)} queued, requests {dict(HTTP.nreq)}")
        for f in futs:
            f.result()
    log(f"fetch phase finished: {len(heap)} tasks left unfetched; requests {dict(HTTP.nreq)}; disabled {HTTP.disabled}")
    json.dump({"unfetched": len(heap), "unfetched_by_tier": dict(collections.Counter(h[0] for h in heap)),
               "live_status": live_status, "disabled_hosts": sorted(HTTP.disabled),
               "requests": dict(HTTP.nreq)},
              open(os.path.join(OUT, "fetch_status.json"), "w"), indent=1)


# ----------------------------------------------------------------------------
# parsing
HEALTH_RE = re.compile(r"health|vaccin|immuni[sz]|malaria|disease|medical|medicine|medication|yellow fever|"
                       r"hospital|cholera|ebola|covid|coronavirus|\bhiv\b|aids|polio|mpox|monkeypox|dengue|zika|"
                       r"rabies|epidemic|pandemic|outbreak|insect|food and water|water and food|pharmac|"
                       r"infection|virus|meningitis|typhoid|hepatitis|tuberculosis|bilharzia|schistosom|"
                       r"lassa|marburg|plague|altitude sickness|doctor", re.I)
TYPE_RULES = [
    ("entry", r"entry|exit|visa|passport|immigration|border crossing|customs regulation|currency|"
              r"travel documents|dual (national|citizen)|registration|arrival|departure|"
              r"children and travel|travel with children|work permit|requirements"),
    ("local_travel", r"transport|road|driving|drive|traffic|air travel|aviation|flight|airline|rail|"
                     r"train|taxi|ferr(y|ies)|getting around|local travel|travel and transport|"
                     r"sea travel|boat|bus\b|car hire|motorcycl"),
    ("laws", r"\blaws?\b|legal|penalt|drug|photograph|lgbt|2slgbtqi|sexual orientation|homosexual|"
             r"same-sex|dress|religio|alcohol|culture|customs|smuggl|identification|marriage|"
             r"ramadan|smoking|illegal|restricted items|prohibited|antiquities|wildlife product|"
             r"child abduction|arrest"),
    ("safety", r"safety|security|crime|criminal|terror|kidnap|piracy|demonstration|protest|unrest|"
               r"political|landmine|mine|regional risk|natural disaster|climate|weather|earthquake|"
               r"flood|scam|fraud|violence|women|curfew|armed|conflict|banditry|insecurity|"
               r"robbery|theft|swimming|water activit|wildlife|safari|hiking|adventure|cyclone|"
               r"rainy season|power outage|spiked|instability|threat|danger"),
    ("summary", r"summary|overview|advice level|risk level|level \d|travel advisory|advisory|"
                r"warnings?\b|latest update|at a glance|still current|^travel advice|"
                r"description|overall|exercise|reconsider|do not travel|avoid|intro"),
]


def section_type(title, parent=""):
    """Type from the heading; fall back to ancestor headings, nearest first."""
    chain = [title] + [x for x in reversed((parent or "").split(" > ")) if x]
    for t in chain:
        if HEALTH_RE.search(t):
            return "health"
        for name, rx in TYPE_RULES:
            if re.search(rx, t, re.I):
                return name
    return "other"


JUNK_RE = re.compile(r"nav|menu|breadcrumb|footer|header|banner|share|social|skip|sidebar|cookie|"
                     r"search|feedback|related|subscribe|signup|sign-up|print|toolbar|langu|"
                     r"pagination|wb-sec|gc-main-footer|tabs|tablist|back-to-top|survey", re.I)
CONTENT_SELECTORS = [".govuk-govspeak", ".govspeak", "#travel-advice-body", ".travel-advice",
                     "#cont", "main", "[role=main]", "#wb-main", "#content", "#mainContent",
                     "#main-content", "#main", "article", ".content", "#contentArea", "body"]
BLOCK_TAGS = {"p", "div", "li", "ul", "ol", "table", "tr", "td", "th", "section", "article", "br",
              "dd", "dt", "dl", "blockquote", "pre", "main", "header", "footer", "aside", "form",
              "h1", "h2", "h3", "h4", "h5", "h6", "hr", "center", "font"}
MARK = "§§H"


def clean_soup(soup):
    for t in soup(["script", "style", "noscript", "iframe", "nav", "footer", "header",
                   "aside", "button", "select", "svg", "img", "map", "object"]):
        t.decompose()
    for t in soup("form"):  # ASP.NET pages wrap the whole page in one <form>
        if len(t.get_text(" ", strip=True)) < 2000:
            t.decompose()
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for el in soup.find_all(True):
        if el.attrs is None:
            continue
        ident = " ".join([el.get("id") or ""] + (el.get("class") or []))
        if ident and JUNK_RE.search(ident) and el.name not in ("body", "html", "main"):
            if len(el.get_text(" ", strip=True)) < 3000:
                el.decompose()
    # Wayback toolbar remnants (should not be present with id_, but be safe)
    for el in soup.select("#wm-ipp-base, #wm-ipp, #donato"):
        el.decompose()
    return soup


def pick_root(soup):
    for sel in CONTENT_SELECTORS:
        try:
            el = soup.select_one(sel)
        except Exception:
            el = None
        if el is not None and len(el.get_text(" ", strip=True)) > 400:
            return el
    return soup


def html_to_lines(root):
    for lvl in range(1, 6):
        for h in root.find_all(f"h{lvl}"):
            txt = h.get_text(" ", strip=True)
            h.replace_with(NavigableString(f"\n{MARK}{lvl} {txt}\n"))
    # bold lead-ins acting as headings: <p><b>SAFETY AND SECURITY:</b> text</p> or <p><strong>Crime</strong></p>
    for b in root.find_all(["b", "strong"]):
        txt = b.get_text(" ", strip=True)
        if not txt or len(txt) > 90:
            continue
        parent = b.parent
        ptxt = parent.get_text(" ", strip=True) if parent is not None else ""
        prev = b.previous_sibling
        while prev is not None and isinstance(prev, NavigableString) and not prev.strip():
            prev = prev.previous_sibling
        is_lead = prev is None or (getattr(prev, "name", None) in ("br", "p", "hr"))
        whole = ptxt == txt
        if is_lead and (whole or txt.endswith(":") or (txt.isupper() and len(txt) > 3)):
            if whole and len(txt.split()) > 12:
                continue
            b.replace_with(NavigableString(f"\n{MARK}4 {txt.rstrip(':').strip()}\n"))
    for el in root.find_all(BLOCK_TAGS):
        el.insert_after(NavigableString("\n"))
        if el.name == "li":
            el.insert_before(NavigableString("\n- "))
    text = root.get_text("")
    lines = []
    for ln in text.split("\n"):
        ln = re.sub(r"[ \t\r\f\v ]+", " ", ln).strip()
        if ln and ln != "-":
            lines.append(ln)
    return lines


CAPS_HEAD = re.compile(r"^([A-Z][A-Z0-9 ,/&'\-()]{3,70}):\s*(.*)$")


def lines_to_sections(lines, page_title=""):
    sections = []
    cur = {"title": page_title or "(intro)", "parent": "", "lines": []}
    stack = {}
    for ln in lines:
        m = re.match(re.escape(MARK) + r"(\d) (.*)$", ln)
        cm = CAPS_HEAD.match(ln) if not m else None
        if m and BOILER_LINE.match(m.group(2).strip()):
            continue  # e.g. "BACK TO TOP" links styled as headings in old voyage.gc.ca pages
        if m or (cm and not cm.group(1).strip().isdigit()):
            sections.append(cur)
            if m:
                lvl, title = int(m.group(1)), m.group(2).strip()
                rest = ""
            else:
                lvl, title, rest = 4, cm.group(1).title(), cm.group(2)
            stack = {k: v for k, v in stack.items() if k < lvl}
            parent = " > ".join(stack[k] for k in sorted(stack) if k > 1)
            stack[lvl] = title
            cur = {"title": title, "parent": parent, "lines": [rest] if rest else []}
        else:
            cur["lines"].append(ln)
    sections.append(cur)
    out = []
    for s in sections:
        txt = "\n".join(s["lines"]).strip()
        if s["title"] in ("", None):
            s["title"] = "(untitled)"
        out.append({"title": s["title"], "parent": s["parent"], "text": txt})
    return out


SKIP_TITLES = re.compile(r"^(on this page|contents|related (content|links|travel advice)|share|"
                         r"print|feedback|help us improve|subscribe|email alerts|get email alerts|"
                         r"explore the topic|page details|is this page useful|report a problem|"
                         r"date modified|about this|follow us|connect with us|in this section|"
                         r"related information|travel advisories|stay connected|footer|external link|english$)", re.I)
BOILER_LINE = re.compile(r"^(skip to|jump to|back to top|top of page|print this page|share this|"
                         r"javascript|loading|close|menu|home|search|english|fran[cç]ais|"
                         r"sign up|subscribe|you are here|last updated|date modified|"
                         r"\[?\s*back to top\s*\]?|return to top)\b", re.I)


def parse_doc(rec, data):
    """Return list of (section_title, parent, text) for one fetched document."""
    if rec.get("kind") == "api":
        d = json.loads(data)
        secs = []
        for part in d["details"].get("parts", []):
            soup = BeautifulSoup(part.get("body", ""), "html.parser")
            lines = html_to_lines(soup)
            for s in lines_to_sections(lines, page_title=part["title"]):
                if s["title"] != part["title"]:
                    s["parent"] = " > ".join(x for x in (part["title"], s["parent"]) if x)
                secs.append(s)
        return secs
    soup = BeautifulSoup(data, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    soup = clean_soup(soup)
    root = pick_root(soup)
    return lines_to_sections(html_to_lines(root), page_title="(intro)")


def intro_type(r):
    """Text before the first heading: a summary, unless it is a sub-page (e.g. /health)."""
    if r.get("part"):
        slug = re.sub(r"[-_=&]|pg\d+|ta=", " ", r["part"].rsplit("/", 1)[-1].split("?")[-1])
        slug = re.sub(r"([a-z])([A-Z])", r"\1 \2", slug)
        t = section_type(slug)
        return "summary" if t == "other" else t
    return "summary"


def run_parse():
    mani = load_manifest()
    recs = [r for r in mani.values() if r["status"] in ("ok", "cached")]
    log(f"parsing {len(recs)} fetched documents")
    docs = []
    for r in recs:
        p = cache_path(r["fetch_key"])
        if not os.path.exists(p):
            continue
        try:
            data = gzip.open(p).read()
            secs = parse_doc(r, data)
        except Exception as e:
            log(f"parse error {r['key']}: {e}")
            continue
        docs.append((r, secs))

    # cross-document boilerplate: lines that occur in pages of many different countries
    # for the same URL pattern (navigation, disclaimers) are removed when short.
    line_countries = collections.defaultdict(set)
    pat_countries = collections.defaultdict(set)
    for r, secs in docs:
        pat_countries[r["pattern"]].add(r["iso2"])
        for s in secs:
            for ln in s["text"].split("\n"):
                line_countries[(r["pattern"], ln)].add(r["iso2"])

    def is_boiler(pattern, ln):
        n = len(pat_countries[pattern])
        if BOILER_LINE.match(ln) and len(ln) < 80:
            return True
        if n >= 6 and len(ln) < 160 and len(line_countries[(pattern, ln)]) >= max(5, 0.4 * n):
            return True
        return False

    title_countries = collections.defaultdict(set)
    for r, secs in docs:
        for s in secs:
            title_countries[(r["pattern"], s["title"])].add(r["iso2"])

    records = []
    for r, secs in docs:
        name = ISO2NAME[r["iso2"]]
        for s in secs:
            title = s["title"]
            if SKIP_TITLES.match(title):
                continue
            s["parent"] = " > ".join(x for x in (s.get("parent") or "").split(" > ")
                                     if x and not SKIP_TITLES.match(x) and not re.match(r"^[A-Z][a-z]+ \d{1,2}, \d{4}$", x))
            lines = [ln for ln in s["text"].split("\n") if not is_boiler(r["pattern"], ln)]
            text = "\n".join(lines).strip()
            text = re.sub(r"\n{2,}", "\n", text)
            if len(text) < 40 or len(text.split()) < 8:
                continue
            # pure link lists (A-Z country menus etc.)
            if text.count("\n- ") > 15 and len(text) / (text.count("\n") + 1) < 30:
                continue
            ttl = f"{s['parent']} > {title}" if s.get("parent") and s["parent"] != title else title
            if title == "(intro)" and r.get("part"):
                ttl = "(intro: " + r["part"].rsplit("/", 1)[-1].split("?")[-1] + ")"
            records.append({
                "source": r["source"], "country": name, "iso2": r["iso2"],
                "snapshot_date": r["snapshot"], "url": r["url"], "archived_url": r["archived_url"],
                "license": LICENSES[r["source"]], "section_title": ttl[:200],
                "section_type": intro_type(r) if title == "(intro)" else section_type(title, s.get("parent", "")),
                "text": text, "_pattern": r["pattern"],
            })
    # dedup identical texts, keep earliest snapshot
    records.sort(key=lambda x: (x["snapshot_date"], x["source"], x["iso2"]))
    seen = set()
    final = []
    for rec in records:
        h = hashlib.sha1(re.sub(r"\s+", " ", rec["text"]).strip().lower().encode()).hexdigest()
        if h in seen:
            continue
        seen.add(h)
        final.append(rec)
    with open(os.path.join(OUT, "advisories.jsonl"), "w") as f:
        for rec in final:
            rec = dict(rec)
            rec.pop("_pattern")
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    log(f"wrote {len(final)} section records ({len(records) - len(final)} duplicates dropped)")
    stats(final, len(records))


def stats(final, n_before):
    by_src = collections.Counter(r["source"] for r in final)
    by_dec = collections.Counter((r["source"], r["snapshot_date"][:3] + "0s", r["section_type"]) for r in final)
    words = sum(len(r["text"].split()) for r in final)
    s = {"records": len(final), "before_dedup": n_before, "words": words,
         "by_source": dict(by_src),
         "by_source_decade_type": {"|".join(k): v for k, v in sorted(by_dec.items())},
         "by_source_year": {f"{k[0]}|{k[1]}": v for k, v in sorted(collections.Counter(
             (r["source"], r["snapshot_date"][:4]) for r in final).items())},
         "by_pattern": dict(collections.Counter(r["_pattern"] for r in final)),
         "countries_by_source": {src: len({r["iso2"] for r in final if r["source"] == src}) for src in by_src},
         "missing_countries_by_source": {src: sorted(set(ISO2NAME) - {r["iso2"] for r in final if r["source"] == src}) for src in LICENSES},
         "date_range": [min(r["snapshot_date"] for r in final), max(r["snapshot_date"] for r in final)] if final else None,
         "date_range_by_source": {src: [min(r["snapshot_date"] for r in final if r["source"] == src),
                                        max(r["snapshot_date"] for r in final if r["source"] == src)] for src in by_src},
         "section_type": dict(collections.Counter(r["section_type"] for r in final))}
    json.dump(s, open(os.path.join(OUT, "stats.json"), "w"), indent=1)
    write_readme(s)
    log(json.dumps({k: s[k] for k in ("records", "words", "by_source", "date_range", "section_type")}))

PATTERN_DOC = [
    ("us_state", "us_cis_1990s", "travel.state.gov/<country>.html (Consular Information Sheets, 1996-2004; slugs from archived travel_warnings.html index)"),
    ("us_state", "us_cis_2003_2013", "travel.state.gov/travel/cis_pa_tw/cis/cis_<id>.html (ids from archived 2008 A-Z index cis_1765.html)"),
    ("us_state", "us_passports_english", "travel.state.gov/content/passports/english/country/<slug>.html (2013-2015)"),
    ("us_state", "us_passports_en", "travel.state.gov/content/passports/en/country/<slug>.html (2015-2018)"),
    ("us_state", "us_country_info", "travel.state.gov/content/travel/en/international-travel/International-Travel-Country-Information-Pages/<Name>.html (2017-)"),
    ("us_state", "us_travel_advisory", "travel.state.gov/content/travel/en/traveladvisories/traveladvisories/<slug>-travel-advisory.html (2018-)"),
    ("uk_fcdo", "uk_fco_countryadvice_asp", "www.fco.gov.uk/travel/countryadvice.asp?<FIPS code> (1997-2003)"),
    ("uk_fcdo", "uk_fco_2007_2012", "www.fco.gov.uk/en/travel-and-living-abroad/travel-advice-by-country/<region>/<slug> (+ ?ta=<part>&pg=N sub-pages)"),
    ("uk_fcdo", "uk_govuk_html", "www.gov.uk/foreign-travel-advice/<slug> (+ /<part> sub-pages), archived HTML 2013-"),
    ("uk_fcdo", "uk_govuk_api", "https://www.gov.uk/api/content/foreign-travel-advice/<slug> (current, live content API)"),
    ("canada", "ca_voyage_2002_2006", "www.voyage.gc.ca/dest/report-en.asp?country=<id>"),
    ("canada", "ca_voyage_2007_2012", "www.voyage.gc.ca/countries_pays/report_rapport-eng.asp?id=<id> (ids from archived 2010 menu-eng.asp)"),
    ("canada", "ca_travel_gc_ca", "travel.gc.ca/destinations/<slug> (2013-; current fetched live)"),
    ("australia", "au_dfat_consular", "www.dfat.gov.au/consular/advice/<slug>.html (1997-2004)"),
    ("australia", "au_zwcgi", "www.smartraveller.gov.au/zw-cgi/view/Advice/<Name> (2003-2013)"),
    ("australia", "au_pages_aspx", "smartraveller.gov.au/Countries/africa/<region>/Pages/<slug>.aspx (2013-2019)"),
    ("australia", "au_destinations", "www.smartraveller.gov.au/destinations/africa/<slug> (2019-)"),
]


def write_readme(st):
    fs = {}
    fp = os.path.join(OUT, "fetch_status.json")
    if os.path.exists(fp):
        fs = json.load(open(fp))
    pats = []
    pp = os.path.join(OUT, "discovered_patterns.json")
    if os.path.exists(pp):
        pats = json.load(open(pp))
    disc = collections.Counter(p["pattern"] for p in pats)
    mani = load_manifest()
    fstat = collections.Counter((r["pattern"], "ok" if r["status"] in ("ok", "cached") else "fail") for r in mani.values())
    L = []
    w = L.append
    w("# African travel advisories corpus (scraped)\n")
    w("Section-level corpus of government travel advice for the 54 African countries, current and historical "
      "(Internet Archive Wayback Machine). Built by `src/scrape_advisories.py` for transfer-learning experiments "
      "on instruction compression into SMS. Health content is tagged `section_type = \"health\"` so it can be "
      "excluded from training (test domain is health/agriculture).\n")
    w("## Files\n")
    w("- `advisories.jsonl` - one record per advisory section: source, country, iso2, snapshot_date, url, archived_url, license, section_title, section_type, text")
    w("- `stats.json` - counts (source x year, source x decade x section_type, pattern, missing countries)")
    w("- `fetch_manifest.jsonl` - every fetch attempted (pattern, snapshot, status, cache key)")
    w("- `discovered_patterns.json` - per-country URL for each historical URL pattern")
    w("- `fetch_status.json`, `scrape_log.txt`, `run_stdout.txt` - run diagnostics")
    w("- `raw/` - gzip cache of every HTTP response (CDX + pages); reruns reuse it\n")
    w("## Sources and licenses\n")
    w("| source | publisher | license recorded |")
    w("|---|---|---|")
    pubs = {"us_state": "U.S. Department of State, travel.state.gov", "uk_fcdo": "UK FCDO (formerly FCO), GOV.UK / fco.gov.uk",
            "canada": "Global Affairs Canada, travel.gc.ca / voyage.gc.ca", "australia": "DFAT Smartraveller / dfat.gov.au"}
    for k, v in LICENSES.items():
        w(f"| {k} | {pubs[k]} | {v} |")
    w("\nLicense caveats:")
    w("- UK: OGL v3 applies to Crown-copyright material; attribution required: \"Contains public sector information licensed under the Open Government Licence v3.0.\" "
      "Pre-2010 fco.gov.uk pages pre-date the OGL (they were Crown copyright under the PSI Click-Use licence); The National Archives treats Crown copyright information as now available under OGL, but check if redistributing.")
    w("- Australia: CC BY 4.0 is the current Smartraveller licence; archived dfat.gov.au (1997-2004) and early smartraveller pages were published under Commonwealth copyright before CC licensing was adopted. Attribute \"Commonwealth of Australia (DFAT, Smartraveller)\" and verify before redistributing old snapshots.")
    w("- Canada: travel.gc.ca content is recorded as Open Government Licence - Canada as instructed; the site's own terms/'Important notices' should be checked, older voyage.gc.ca pages carried Crown copyright (non-commercial reproduction permitted).")
    w("- US: federal government works are public domain; some pages embed third-party material (rare in advisories).")
    w("- Wayback Machine copies add no rights; `archived_url` is given for provenance.\n")
    w("## URL patterns used\n")
    w("| source | pattern id | URL pattern | countries discovered | snapshots fetched ok / failed |")
    w("|---|---|---|---|---|")
    for src, pid, doc in PATTERN_DOC:
        w(f"| {src} | {pid} | `{doc}` | {disc.get(pid, '-' if pid != 'uk_govuk_api' else 54)} | {fstat.get((pid, 'ok'), 0)} / {fstat.get((pid, 'fail'), 0)} |")
    w("\nCountry -> URL discovery: archived index pages (travel_warnings.html 1998/2001, cis_1765.html 2008, voyage.gc.ca menu-eng.asp 2010), "
      "the live GOV.UK index API, and CDX prefix listings (`http://web.archive.org/cdx/search/cdx?url=<prefix>&matchType=prefix&collapse=urlkey&filter=statuscode:200`), "
      "matched to countries by name/alias. Per-URL CDX year listings (`collapse=timestamp:4`) were too slow and returned frequent 503s, so each sampled year is "
      "requested directly as `https://web.archive.org/web/<YYYY>0701id_/<url>` (raw page, no Wayback toolbar); the Wayback Machine redirects to the nearest capture, "
      "whose real timestamp becomes `snapshot_date` (repeat captures are skipped, archived error pages are discarded). "
      "Years are restricted to the era each URL pattern was live and ordered breadth-first (era midpoint, then ends, then bisections), so tier 1 = one year per pattern per country. "
      "Sub-pages of multi-page advisories (GOV.UK /<part>, fco.gov.uk ?ta=<part>) are queued at the parent's timestamp with priority tier + 1.5. "
      "Current US and Australian advice = newest archived capture (fallback timestamps 2026-01, 2025-07, 2025-01, 2024-07 if the newest capture is an error page).\n")
    w("## Counts\n")
    w(f"- Records (after dedup): **{st['records']}** (before dedup {st['before_dedup']}); words: **{st['words']:,}**")
    w(f"- Date range: {st['date_range'][0]} to {st['date_range'][1]}")
    for src, rng in st["date_range_by_source"].items():
        w(f"  - {src}: {rng[0]} to {rng[1]}, {st['countries_by_source'][src]} countries")
    w(f"- section_type: {st['section_type']}\n")
    types = ["summary", "safety", "entry", "health", "laws", "local_travel", "other"]
    w("### source x decade x section_type\n")
    w("| source | decade | " + " | ".join(types) + " | total |")
    w("|---|---|" + "---|" * (len(types) + 1))
    d = collections.defaultdict(collections.Counter)
    for k, v in st["by_source_decade_type"].items():
        src, dec, t = k.split("|")
        d[(src, dec)][t] += v
    for (src, dec), c in sorted(d.items()):
        w(f"| {src} | {dec} | " + " | ".join(str(c.get(t, 0)) for t in types) + f" | {sum(c.values())} |")
    w("\n### records by source x year\n")
    years = sorted({k.split("|")[1] for k in st["by_source_year"]})
    w("| year | " + " | ".join(LICENSES) + " |")
    w("|---|" + "---|" * len(LICENSES))
    for y in years:
        w(f"| {y} | " + " | ".join(str(st["by_source_year"].get(f"{s}|{y}", 0)) for s in LICENSES) + " |")
    w("\n## Known gaps and failures\n")
    w(f"- Live-site status at run time: {fs.get('live_status', {})}. travel.state.gov answers non-browser clients with a Cloudflare 403 (including robots.txt) and www.smartraveller.gov.au reset/timed out connections, so neither was scraped live; their current advice is the most recent Wayback capture.")
    w(f"- Hosts disabled during the run: {fs.get('disabled_hosts', [])}; requests per host: {fs.get('requests', {})}")
    w(f"- Snapshot tasks left unfetched at the time budget: {fs.get('unfetched', 'n/a')} by priority tier {fs.get('unfetched_by_tier', {})} (tier n = n-th year sampled per URL pattern era; x.5 = sub-pages).")
    w(f"- Countries with no records, per source: {st['missing_countries_by_source']}")
    w("- Not covered: fco.gov.uk 2003-2007 (`servlet/Front?...&cid=<id>` URLs, not mapped to countries); US travel warnings/public announcements as separate pages before 2018 (only consular information sheets); French-language pages.")
    w("- Countries that did not exist / renamed: South Sudan only from 2011; Eswatini appears as Swaziland before 2018; DRC as Zaire in the 1990s (mapped by alias).")
    w("- Section splitting is heuristic (HTML headings, bold lead-ins, ALL-CAPS `HEADING:` lines in old pages). Short lines that recur on pages of >=40% of countries for the same URL pattern are removed as navigation boilerplate; a few menu fragments may remain in very old table-layout pages.")
    w("- Old voyage.gc.ca (2002-2012) pages mark headings with images/anchors rather than HTML headings, so many of their sections are coarse (long `(intro)` blocks typed `summary`); likewise some 1990s/2000s pages.")
    w("- Only the first priority tier (about one year per URL-pattern era per country) plus part of the second was fetched within the ~90 min budget; GOV.UK archived sub-pages (2013-2025 /<part> pages) were mostly not reached, so archived UK 2013-2025 text is mostly the summary page. Rerun the command below to continue filling years.")
    w("- section_type is keyword-based on the heading (falling back to ancestor headings). Anything mentioning vaccines, malaria, disease, medical care, yellow fever, etc. is `health`, even inside entry-requirement sections.")
    w("- Dedup: identical section texts (whitespace/case-normalised) are kept once, at the earliest snapshot, so unchanged sections in later years are dropped.\n")
    w("## Rerun\n")
    w("```bash\ncd /Users/avinash/Desktop/ai_stuff_to_do/stuff_to_do/message_limits\n"
      "/opt/anaconda3/bin/python3 src/scrape_advisories.py --minutes 52      # discover + fetch (resumes from raw/ cache) + parse\n"
      "/opt/anaconda3/bin/python3 src/scrape_advisories.py --parse-only      # rebuild advisories.jsonl/README from cache only\n```")
    w("Rerunning continues where the time budget stopped (cached responses are not refetched).")
    open(os.path.join(OUT, "README.md"), "w").write("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=70, help="wall-clock budget for the fetch phase")
    ap.add_argument("--parse-only", action="store_true")
    a = ap.parse_args()
    os.makedirs(RAW, exist_ok=True)
    if not a.parse_only:
        run_fetch(a.minutes)
    run_parse()


if __name__ == "__main__":
    main()
