#!/usr/bin/env python3
"""Build a corpus of public hazard warnings for African countries.

Stages (all cached under data/hazards/raw/, so reruns are incremental):
  s3       - full CAP archive of alert-hub.org sources (cap-sources.s3.amazonaws.com),
             listed via the public S3 ListObjectsV2 API (manifest in raw/s3_manifest.json)
  climweb  - live CAP RSS feeds hosted by national met services (WMO ClimWeb "api/cap/rss.xml"
             etc.) taken from the alert-hub source registry, plus each linked CAP XML
  wayback  - Internet Archive CDX snapshots of those self-hosted CAP XMLs (older alerts no
             longer in the live RSS)
  gdacs    - GDACS event list (structured metadata only) for African countries -> events.jsonl
  build    - parse everything -> data/hazards/warnings.jsonl (+ events.jsonl), dedup, stats

Usage:  python3 src/scrape_hazards.py [--stages s3,climweb,wayback,gdacs,build] [--max-minutes N]
"""
import argparse, collections, hashlib, json, os, re, sys, threading, time, urllib.parse, urllib.robotparser
from concurrent.futures import ThreadPoolExecutor, as_completed
from xml.etree import ElementTree as ET
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data', 'hazards')
RAW = os.path.join(OUT, 'raw')
UA = 'hazard-corpus-research/0.1 (academic NLP research on SMS warning compression; python-requests)'
S3 = 'https://cap-sources.s3.amazonaws.com/'
SOURCES_JSON = 'https://alert-hub-sources.s3.amazonaws.com/json'

AFRICA = {  # iso2 -> name
 'dz':'Algeria','ao':'Angola','bj':'Benin','bw':'Botswana','bf':'Burkina Faso','bi':'Burundi','cv':'Cabo Verde',
 'cm':'Cameroon','cf':'Central African Republic','td':'Chad','km':'Comoros','cg':'Congo','cd':'DR Congo',
 'ci':"Cote d'Ivoire",'dj':'Djibouti','eg':'Egypt','gq':'Equatorial Guinea','er':'Eritrea','sz':'Eswatini',
 'et':'Ethiopia','ga':'Gabon','gm':'Gambia','gh':'Ghana','gn':'Guinea','gw':'Guinea-Bissau','ke':'Kenya',
 'ls':'Lesotho','lr':'Liberia','ly':'Libya','mg':'Madagascar','mw':'Malawi','ml':'Mali','mr':'Mauritania',
 'mu':'Mauritius','ma':'Morocco','mz':'Mozambique','na':'Namibia','ne':'Niger','ng':'Nigeria','rw':'Rwanda',
 'st':'Sao Tome and Principe','sn':'Senegal','sc':'Seychelles','sl':'Sierra Leone','so':'Somalia',
 'za':'South Africa','ss':'South Sudan','sd':'Sudan','tz':'Tanzania','tg':'Togo','tn':'Tunisia','ug':'Uganda',
 'zm':'Zambia','zw':'Zimbabwe','re':'Reunion','yt':'Mayotte','eh':'Western Sahara'}

RATE = {'cap-sources.s3.amazonaws.com': 0.6}   # seconds between requests; default 1.0
DEADLINE = [None]
_locks, _last, _robots = collections.defaultdict(threading.Lock), {}, {}
FAIL = collections.Counter()
session = requests.Session(); session.headers['User-Agent'] = UA


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def robots_ok(url):
    p = urllib.parse.urlparse(url); host = p.netloc
    if host.endswith('amazonaws.com') or host == 'web.archive.org':
        return True  # S3 has no robots.txt; Wayback CDX/id_ access is the documented API
    if host not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        try:
            r = session.get(f'{p.scheme}://{host}/robots.txt', timeout=15)
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except Exception:
            rp.parse([])
        _robots[host] = rp
    return _robots[host].can_fetch(UA, url)


def fetch(url, cache=None, params=None, timeout=40, binary=False):
    """Polite GET with per-host rate limit, retries/backoff and on-disk cache."""
    if cache and os.path.exists(cache):
        return open(cache, 'rb').read()
    if DEADLINE[0] and time.time() > DEADLINE[0]:
        return None
    if not robots_ok(url):
        FAIL['robots:' + urllib.parse.urlparse(url).netloc] += 1; return None
    host = urllib.parse.urlparse(url).netloc
    for attempt in range(4):
        with _locks[host]:
            wait = RATE.get(host, 1.0) - (time.time() - _last.get(host, 0))
            if wait > 0: time.sleep(wait)
            _last[host] = time.time()
        try:
            r = session.get(url, params=params, timeout=timeout)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(5 * 2 ** attempt); continue
            if r.status_code != 200:
                FAIL[f'http{r.status_code}:{host}'] += 1; return None
            if cache:
                os.makedirs(os.path.dirname(cache), exist_ok=True)
                open(cache, 'wb').write(r.content)
            return r.content
        except Exception:
            time.sleep(3 * 2 ** attempt)
    FAIL['error:' + host] += 1
    return None


def safe(url):
    return hashlib.sha1(url.encode()).hexdigest()[:20]


# ---------------------------------------------------------------- stage: s3
def african_sources():
    p = os.path.join(RAW, 'alert_hub_sources.json')
    d = json.loads(fetch(SOURCES_JSON, cache=p))['sources']
    return [x['source'] for x in d if x['source'].get('authorityCountry') in AFRICA]


def s3_list(prefix):
    NS = '{http://s3.amazonaws.com/doc/2006-03-01/}'; keys, tok = [], None
    while True:
        params = {'list-type': 2, 'prefix': prefix}
        if tok: params['continuation-token'] = tok
        b = fetch(S3, params=params)
        if b is None: break
        root = ET.fromstring(b)
        keys += [c.find(NS + 'Key').text for c in root.iter(NS + 'Contents')]
        t = root.find(NS + 'NextContinuationToken'); tok = t.text if t is not None else None
        if not tok: break
    return keys


def template_names(man):
    # alert-hub seeds every newly registered source with the same sample alerts (e.g. a 2013
    # Rwanda flood test); any filename present under >20 prefixes is such a template -> skip.
    c = collections.Counter(k.split('/')[-1] for v in man.values() for k in v)
    return {n for n, x in c.items() if x > 20}


def stage_s3():
    man_p = os.path.join(RAW, 's3_manifest.json')
    if os.path.exists(man_p):
        man = json.load(open(man_p))
    else:
        NS = '{http://s3.amazonaws.com/doc/2006-03-01/}'
        root = ET.fromstring(fetch(S3, params={'list-type': 2, 'delimiter': '/'}))
        pre = [p.find(NS + 'Prefix').text for p in root.iter(NS + 'CommonPrefixes')]
        t = root.find(NS + 'NextContinuationToken')
        while t is not None:
            root = ET.fromstring(fetch(S3, params={'list-type': 2, 'delimiter': '/', 'continuation-token': t.text}))
            pre += [p.find(NS + 'Prefix').text for p in root.iter(NS + 'CommonPrefixes')]
            t = root.find(NS + 'NextContinuationToken')
        man = {p: [k for k in s3_list(p) if k.endswith('.xml') and not k.endswith('rss.xml')]
               for p in pre if p[:2] in AFRICA and p[2] == '-'}
        json.dump(man, open(man_p, 'w'))
    # drop the 2011-02-02 placeholder files every registered source got; prioritise African-language
    # and non-English feeds, then the rest; newest first within a prefix
    def prio(p):
        lang = p.rstrip('/').split('-')[-1]
        return (0 if lang in ('sw', 'lg', 'ha', 'st', 'sn', 'am', 'om', 'so') else 1 if lang != 'en' else 2, p)
    tmpl = template_names(man)
    jobs = []
    for p in sorted(man, key=prio):
        for k in sorted(man[p], reverse=True):
            if k.split('/')[-1] in tmpl: continue
            jobs.append(k)
    log(f's3: {len(jobs)} CAP files to fetch/cached')
    done = 0
    with ThreadPoolExecutor(3) as ex:
        for _ in ex.map(lambda k: fetch(S3 + k, cache=os.path.join(RAW, 'cap_s3', k)), jobs):
            done += 1
            if done % 250 == 0: log(f's3: {done}/{len(jobs)}')


# ---------------------------------------------------------------- stage: climweb (self-hosted feeds)
def selfhosted_feeds():
    return [(s['sourceId'], s['capAlertFeed']) for s in african_sources()
            if s.get('capAlertFeed') and 'cap-sources.s3' not in s['capAlertFeed']]


def rss_links(b):
    try:
        root = ET.fromstring(b)
    except ET.ParseError:
        return []
    links = [e.text.strip() for e in root.iter() if e.tag.split('}')[-1] == 'link' and e.text]
    links += [e.get('href') for e in root.iter() if e.tag.split('}')[-1] == 'link' and e.get('href')]
    return [l for l in links if l and (l.endswith('.xml') or 'cap' in l.lower()) and 'rss' not in l.lower()]


def stage_climweb():
    def one(src):
        sid, feed = src
        b = fetch(feed, cache=os.path.join(RAW, 'feeds', sid + '.' + time.strftime('%Y%m%d') + '.xml'), timeout=60)
        if not b:
            log(f'climweb: {sid} feed failed'); return sid, 0
        links = list(dict.fromkeys(rss_links(b)))
        idx_p = os.path.join(RAW, 'cap_live', sid + '.index.json')
        idx = json.load(open(idx_p)) if os.path.exists(idx_p) else {}
        idx.update({safe(u if not u.startswith('//') else 'https:' + u) + '.xml': (u if not u.startswith('//') else 'https:' + u) for u in links})
        os.makedirs(os.path.dirname(idx_p), exist_ok=True); json.dump(idx, open(idx_p, 'w'))
        n = 0
        for u in links:
            if u.startswith('//'): u = 'https:' + u
            if fetch(u, cache=os.path.join(RAW, 'cap_live', sid, safe(u) + '.xml')): n += 1
        log(f'climweb: {sid} {n}/{len(links)} alerts'); return sid, n
    with ThreadPoolExecutor(12) as ex:   # one worker per host; per-host limiter keeps 1 req/s
        list(ex.map(one, selfhosted_feeds()))


# ---------------------------------------------------------------- stage: wayback
def stage_wayback():
    hosts = sorted({(sid, urllib.parse.urlparse(f).netloc.replace('www.', ''), f) for sid, f in selfhosted_feeds()})
    jobs = []
    for sid, host, feed in hosts:
        pat = feed.rsplit('/', 1)[0] + '/*'
        pat = re.sub(r'^https?://(www\.)?', '', pat)
        b = fetch('http://web.archive.org/cdx/search/cdx', cache=os.path.join(RAW, 'cdx', sid + '.json'),
                  params={'url': pat, 'output': 'json', 'filter': 'statuscode:200', 'collapse': 'digest',
                          'limit': 5000}, timeout=90)
        rows = json.loads(b)[1:] if b and b.strip() else []
        seen = set()
        for urlkey, ts, orig, mime, st, dig, ln in rows:
            if orig.endswith('rss.xml') or not ('.xml' in orig or 'cap' in orig) or urlkey in seen: continue
            seen.add(urlkey)  # one snapshot per alert URL (CAP alerts are immutable)
            jobs.append((sid, ts, orig))
        log(f'wayback: {sid} {pat} -> {len(seen)} archived alerts ({len(rows)} captures)')
    for i, (sid, ts, orig) in enumerate(jobs):
        fetch(f'http://web.archive.org/web/{ts}id_/{orig}', cache=os.path.join(RAW, 'cap_wayback', sid, f'{ts}_{safe(orig)}.xml'), timeout=60)
        if i % 100 == 0: log(f'wayback: {i}/{len(jobs)}')
    json.dump(jobs, open(os.path.join(RAW, 'wayback_jobs.json'), 'w'))


# ---------------------------------------------------------------- stage: gdacs
def stage_gdacs():
    # gdacs.org/robots.txt: "Request-rate: 1/60" and "Visit-time: 0400-0645" (UTC) -> honour both.
    RATE['www.gdacs.org'] = 61.0
    for year in range(2000, int(time.strftime('%Y')) + 1):
        page = 1
        while True:
            p = os.path.join(RAW, 'gdacs', f'{year}_{page}.json')
            hh = time.gmtime().tm_hour * 100 + time.gmtime().tm_min
            if not os.path.exists(p) and not (400 <= hh <= 645):
                log('gdacs: outside robots.txt Visit-time 04:00-06:45 UTC; skipping remaining years'); FAIL['gdacs:visit-time'] += 1
                return
            url = ('https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH?eventlist=FL;TC;DR;EQ;VO;WF'
                   f'&fromDate={year}-01-01&toDate={year}-12-31&pagesize=100&pagenumber={page}')  # literal ';' (WAF rejects %3B)
            b = fetch(url, cache=p, timeout=90)
            try:
                feats = json.loads(b)['features'] if b else []
            except Exception:
                feats = []
            if len(feats) < 100: break
            page += 1
        log(f'gdacs: {year} pages={page}')


# ---------------------------------------------------------------- parsing
def norm(s):
    if s is None: return None
    s = re.sub(r'[ \t\r\f\v]+', ' ', s); s = re.sub(r' ?\n ?', '\n', s); s = re.sub(r'\n{3,}', '\n\n', s)
    return s.strip() or None


TOPIC_RULES = [
    ('epidemic', r'\b(cholera|ebola|outbreak|epidemic|malaria|measles|mpox|monkeypox|covid|meningitis|marburg|lassa|dengue|yellow fever|disease|kipindupindu|ugonjwa|homa ya|maladie|épidémie|epidemie)\b'),
    ('agriculture', r'\b(farmers?|planting|livestock|crops?|agro|agricultur\w*|pastoralists?|wakulima|kilimo|mifugo|mazao|agriculteurs?|cultures|bétail|semis|agrometeorolog\w*)\b'),
    ('cyclone', r'\b(cyclone|cyclonic|tropical storm|tropical depression|kimbunga|dépression tropicale|tempête tropicale|ciclone|ciclone tropical)\b'),
    ('flood', r'\b(flood\w*|inondation\w*|mafuriko|cheias?|inunda\w*|crue\w*|فيضان\w*|سيول)\b'),
    ('drought', r'\b(drought|sécheresse|ukame|seca|جفاف)\b'),
]
WEATHER = r'(rain|wind|wave|storm|thunder|heat|temperature|dust|fog|cold|frost|hail|weather|mvua|upepo|mawimbi|joto|pluie|vent|orage|chaleur|houle|poussi|chuva|vento|onda|tempestade|calor|amahlonzi|أمطار|رياح|حرارة|عاصفة|ضباب|غبار|طقس)'


def topic_of(event, text, category=''):
    """event = CAP event + headline; text = description + instruction.
    epidemic/agriculture are decided on event/headline only (bodies of heat-wave or rain alerts often
    mention diseases or farmers in passing); hazard topics fall back to the body text."""
    blob = f'{event or ""} \n{text or ""}'.lower()
    ev = (event or '').lower()
    for t, rx in TOPIC_RULES:
        if re.search(rx, ev): return t
    for t, rx in TOPIC_RULES:
        if t not in ('agriculture', 'epidemic') and re.search(rx, blob): return t
    if category.lower() in ('met',) or re.search(WEATHER, blob): return 'weather'
    if category.lower() == 'health': return 'epidemic'
    return 'other'


PLACEHOLDER = re.compile(r'^\W*(no additional information|none|n/?a|nil|null|-+|\.|aucune?( information)?( supplémentaire)?|sans objet|rien|test)\W*$', re.I)


def strip_ns(root):
    for e in root.iter():
        if isinstance(e.tag, str) and '}' in e.tag: e.tag = e.tag.split('}', 1)[1]
    return root


def txt(el, tag):
    x = el.find(tag)
    return norm(x.text) if x is not None and x.text else None


def parse_cap(b, src_id, url, archived=None, license_='public domain (per alert-hub feed <copyright>); issuing NMHS terms apply'):
    try:
        root = strip_ns(ET.fromstring(b))
    except ET.ParseError:
        # some feeds prepend junk; try from first '<'
        try:
            root = strip_ns(ET.fromstring(b[b.find(b'<alert') if b.find(b'<alert') >= 0 else 0:]))
        except Exception:
            FAIL['parse:' + src_id] += 1; return []
    if root.tag != 'alert':
        root = root.find('.//alert')
        if root is None: FAIL['notcap:' + src_id] += 1; return []
    status = txt(root, 'status') or ''
    if status.lower() not in ('actual', ''): return []
    sent = txt(root, 'sent') or ''
    iso2 = src_id[:2]
    feed_lang = src_id.rstrip('/').split('-')[-1]
    recs = []
    for info in root.findall('info'):
        lang = (txt(info, 'language') or feed_lang or 'en').lower().split('-')[0]
        if lang == 'fr' and feed_lang == 'en' and not txt(info, 'language'): lang = 'en'
        areas = [txt(a, 'areaDesc') for a in info.findall('area')]
        areas = list(dict.fromkeys(a for a in areas if a))
        event, head, desc, instr = txt(info, 'event'), txt(info, 'headline'), txt(info, 'description'), txt(info, 'instruction')
        if instr and PLACEHOLDER.match(instr): instr = None
        if desc and PLACEHOLDER.match(desc): desc = None
        if not (head or desc or instr): continue
        date = (sent or txt(info, 'onset') or txt(info, 'effective') or '')[:10]
        recs.append({
            'source': f'alert-hub CAP:{src_id.rstrip("/")}', 'kind': 'cap_alert', 'country': AFRICA.get(iso2, iso2), 'iso2': iso2.upper(),
            'date': date or None, 'language': lang, 'event': event, 'severity': txt(info, 'severity'),
            'area': '; '.join(a for a in areas if a) or None, 'headline': head, 'description': desc,
            'instruction': instr, 'url': url, 'archived_url': archived, 'license': license_,
            'topic': topic_of(f'{event or ""} {head or ""}', f'{desc or ""} {instr or ""}', txt(info, 'category') or ''),
            # extra CAP fields useful for the time-window / condition facts
            'urgency': txt(info, 'urgency'), 'certainty': txt(info, 'certainty'), 'response_type': txt(info, 'responseType'),
            'sent': sent or None, 'onset': txt(info, 'onset'), 'expires': txt(info, 'expires'),
            'sender_name': txt(info, 'senderName'), 'msg_type': txt(root, 'msgType'), 'identifier': txt(root, 'identifier'),
        })
    return recs


def stage_build():
    recs = []
    # S3 archive
    base = os.path.join(RAW, 'cap_s3')
    tmpl = template_names(json.load(open(os.path.join(RAW, 's3_manifest.json')))) if os.path.exists(os.path.join(RAW, 's3_manifest.json')) else set()
    for pre in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        for fn in sorted(os.listdir(os.path.join(base, pre))):
            if fn in tmpl: continue
            recs += parse_cap(open(os.path.join(base, pre, fn), 'rb').read(), pre, S3 + pre + '/' + fn)
    # live self-hosted feeds
    srcmap = dict(selfhosted_feeds()) if os.path.exists(os.path.join(RAW, 'alert_hub_sources.json')) else {}
    for kind, d in (('live', 'cap_live'), ('wb', 'cap_wayback')):
        base = os.path.join(RAW, d)
        if not os.path.isdir(base): continue
        urlmap = {}
        if kind == 'wb' and os.path.exists(os.path.join(RAW, 'wayback_jobs.json')):
            for sid, ts, orig in json.load(open(os.path.join(RAW, 'wayback_jobs.json'))):
                urlmap[f'{ts}_{safe(orig)}.xml'] = (orig, f'http://web.archive.org/web/{ts}/{orig}')
        for sid in sorted(x for x in os.listdir(base) if os.path.isdir(os.path.join(base, x))):
            for fn in sorted(os.listdir(os.path.join(base, sid))):
                b = open(os.path.join(base, sid, fn), 'rb').read()
                if kind == 'wb':
                    orig, arch = urlmap.get(fn, (None, None))
                    rs = parse_cap(b, sid, orig, arch)
                    for r in rs: r['source'] = r['source'].replace('alert-hub CAP', 'Wayback CAP')
                else:
                    idx_p = os.path.join(base, sid + '.index.json')
                    idx = json.load(open(idx_p)) if os.path.exists(idx_p) else {}
                    rs = parse_cap(b, sid, idx.get(fn) or srcmap.get(sid))
                    for r in rs: r['source'] = r['source'].replace('alert-hub CAP', 'NMHS CAP feed')
                recs += rs
    # dedup identical texts (language + headline + description + instruction), keep earliest
    recs.sort(key=lambda r: (r['date'] or '9999', r['source']))
    seen, out = {}, []
    for r in recs:
        k = hashlib.sha1('\x1f'.join([r['language'] or '', (r['headline'] or '').lower(), (r['description'] or '').lower(),
                                      (r['instruction'] or '').lower()]).encode()).hexdigest()
        if k in seen:
            seen[k]['dup_count'] += 1; continue
        r['dup_count'] = 1; seen[k] = r; out.append(r)
    with open(os.path.join(OUT, 'warnings.jsonl'), 'w') as f:
        for r in out: f.write(json.dumps(r, ensure_ascii=False) + '\n')
    log(f'build: {len(recs)} CAP info blocks -> {len(out)} unique records')
    # GDACS events (separate file; structured metadata only)
    ev, seen_ev = [], set()
    gd = os.path.join(RAW, 'gdacs')
    for fn in sorted(os.listdir(gd)) if os.path.isdir(gd) else []:
        try:
            feats = json.load(open(os.path.join(gd, fn)))['features']
        except Exception:
            continue
        for ft in feats:
            p = ft['properties']
            afr = [c for c in p.get('affectedcountries') or [] if (c.get('iso2') or '').lower() in AFRICA]
            if not afr: continue
            key = (p['eventtype'], p['eventid'], p.get('episodeid'))
            if key in seen_ev: continue
            seen_ev.add(key)
            tmap = {'TC': 'cyclone', 'FL': 'flood', 'DR': 'drought'}
            ev.append({'source': 'GDACS', 'kind': 'gdacs_event', 'country': ', '.join(c['countryname'] for c in afr),
                       'iso2': ','.join(c['iso2'] for c in afr), 'date': (p.get('fromdate') or '')[:10], 'language': 'en',
                       'event': p.get('eventtype'), 'severity': p.get('alertlevel'), 'area': p.get('eventname', '').strip() or p.get('country'),
                       'headline': p.get('name'), 'description': re.sub('<[^>]+>', '', p.get('htmldescription') or '') + (
                           ' ' + p['severitydata']['severitytext'] if p.get('severitydata') else ''),
                       'instruction': None, 'url': (p.get('url') or {}).get('report'), 'archived_url': None,
                       'license': 'GDACS (EC JRC/UN OCHA) - free use with attribution', 'topic': tmap.get(p['eventtype'], 'other'),
                       'todate': (p.get('todate') or '')[:10], 'episodeid': p.get('episodeid'), 'eventid': p.get('eventid')})
    with open(os.path.join(OUT, 'events.jsonl'), 'w') as f:
        for r in ev: f.write(json.dumps(r, ensure_ascii=False) + '\n')
    log(f'build: {len(ev)} GDACS African event episodes')
    json.dump(dict(FAIL), open(os.path.join(RAW, 'failures.json'), 'w'), indent=1)
    write_stats(out, ev)


def write_stats(recs, ev):
    """Machine-generated count tables -> data/hazards/stats.md (README.md links to it)."""
    def dec(d): return (d[:3] + '0s') if d else 'unknown'
    L = ['# Hazard corpus statistics (auto-generated by src/scrape_hazards.py --stages build)', '']
    L += [f'- warnings.jsonl records (unique texts): **{len(recs)}**',
          f'- with non-empty `instruction`: **{sum(1 for r in recs if r["instruction"])}**',
          f'- Swahili (sw) records: **{sum(1 for r in recs if r["language"] == "sw")}** '
          f'(with instruction: {sum(1 for r in recs if r["language"] == "sw" and r["instruction"])})',
          f'- distinct instruction strings: {len({r["instruction"] for r in recs if r["instruction"]})}',
          f'- date range: {min((r["date"] for r in recs if r["date"]), default=None)} .. {max((r["date"] for r in recs if r["date"]), default=None)}',
          f'- countries: {len({r["iso2"] for r in recs})}',
          f'- events.jsonl (GDACS, structured only): {len(ev)}', '',
          '## Text diversity per language (instructions are often templated)', '',
          '| lang | records | distinct instructions | distinct descriptions |', '|---|---:|---:|---:|']
    for lg, n in collections.Counter(r['language'] for r in recs).most_common():
        S = [r for r in recs if r['language'] == lg]
        L.append(f'| {lg} | {n} | {len({r["instruction"] for r in S if r["instruction"]})} | {len({r["description"] for r in S if r["description"]})} |')
    L += ['']
    for title, keyf in [('By language', lambda r: (r['language'],)),
                        ('By topic', lambda r: (r['topic'],)),
                        ('By country', lambda r: (r['iso2'], r['country'])),
                        ('By source x kind x language x decade', lambda r: (r['source'].split(':')[0], r['kind'], r['language'], dec(r['date'])))]:
        c = collections.Counter(keyf(r) for r in recs); ci = collections.Counter(keyf(r) for r in recs if r['instruction'])
        L += [f'## {title}', '', '| key | records | with instruction |', '|---|---:|---:|']
        L += [f'| {" / ".join(map(str, k))} | {n} | {ci[k]} |' for k, n in sorted(c.items(), key=lambda x: (-x[1], x[0]))] + ['']
    c = collections.Counter((r['source'], r['language']) for r in recs); ci = collections.Counter((r['source'], r['language']) for r in recs if r['instruction'])
    dm = {}
    for r in recs:
        k = (r['source'], r['language']); dm.setdefault(k, [r['date'] or '', r['date'] or ''])
        if r['date']: dm[k] = [min(dm[k][0] or r['date'], r['date']), max(dm[k][1], r['date'])]
    L += ['## By feed (source id x language)', '', '| feed | lang | records | with instruction | first | last |', '|---|---|---:|---:|---|---|']
    L += [f'| {k[0]} | {k[1]} | {n} | {ci[k]} | {dm[k][0]} | {dm[k][1]} |' for k, n in sorted(c.items())] + ['']
    L += ['## Failures / blocks (request-level counters from the last run)', '', '```', open(os.path.join(RAW, 'failures_network.json')).read() if os.path.exists(os.path.join(RAW, 'failures_network.json')) else '{}', '```']
    open(os.path.join(OUT, 'stats.md'), 'w').write('\n'.join(L) + '\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stages', default='s3,climweb,wayback,gdacs,build')
    ap.add_argument('--max-minutes', type=float, default=0, help='stop network fetching after N minutes (0 = no limit)')
    a = ap.parse_args()
    os.makedirs(RAW, exist_ok=True)
    if a.max_minutes: DEADLINE[0] = time.time() + 60 * a.max_minutes
    st = a.stages.split(',')
    net = [s for s in ('s3', 'climweb', 'wayback', 'gdacs') if s in st]
    fns = {'s3': stage_s3, 'climweb': stage_climweb, 'wayback': stage_wayback, 'gdacs': stage_gdacs}
    # different hosts -> run network stages concurrently (each host still rate-limited)
    with ThreadPoolExecutor(len(net) or 1) as ex:
        futs = {ex.submit(fns[s]): s for s in net}
        for f in as_completed(futs):
            try:
                f.result(); log(f'stage {futs[f]} done')
            except Exception as e:
                log(f'stage {futs[f]} FAILED: {e!r}'); FAIL['stage:' + futs[f]] += 1
    if net:
        fp = os.path.join(RAW, 'failures_network.json')
        prev = json.load(open(fp)) if os.path.exists(fp) else {}
        prev[time.strftime('%Y-%m-%d %H:%M') + ' ' + ','.join(net)] = dict(FAIL)
        json.dump(prev, open(fp, 'w'), indent=1)
    if 'build' in st: stage_build()
    log('failures:', dict(FAIL))


if __name__ == '__main__':
    main()
