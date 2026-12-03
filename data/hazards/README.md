# African hazard warnings corpus (CAP alerts)

Real, human-written public warnings issued by African national meteorological/hydrological services,
collected as source material for the SMS-compression study (fit the action, place, time window,
condition and numbers into 160 GSM-7 chars). Built by `src/scrape_hazards.py`, collected 2026-10-02.

**Full count tables (source x kind x language x decade, by country, by feed with first/last date,
failure counters): [`stats.md`](stats.md)**. The script regenerates that file on every build.

## Headline numbers

| | |
|---|---|
| unique records (`warnings.jsonl`) | **4,115** (from 5,241 CAP `<info>` blocks; 1,126 exact duplicates removed) |
| records with a non-empty `instruction` | **3,975** (96.6%) |
| Swahili (`sw`) records | **391**, all with an instruction (Tanzania Meteorological Authority, 2021-07 to 2026-09) |
| other languages | en 1,682 · fr 1,371 · ar 426 · pt 236 · st (Sesotho) 9 |
| countries | 47 (largest: TZ 1,015, BJ 420, LY 397, MG 280, MZ 204, NG 184, DZ 162) |
| date range | **2018-10-19 to 2026-10-02**. Nothing before 2018 survived (see below). By year: 2018: 7, 2019: 26, 2020: 67, 2021: 158, 2022: 357, 2023: 591, 2024: 771, 2025: 1,086, 2026: 1,052 |
| topics | weather 3,019 · flood 1,021 · cyclone 58 · drought 13 · epidemic 4 · agriculture 0 |
| kinds | all `cap_alert`. There are no `met_warning`, `reliefweb_report` or `gdacs_event` records (see Failures) |

**Caveat on instruction diversity.** Many services reuse one stock `instruction` sentence. The 391
Swahili records contain only **7 distinct instructions** (for example "Wakazi wa maeneo hatarishi
wanashauriwa kuchukuwa hatua stahiki ..."), although they have 381 distinct descriptions. TMA puts
the specific facts (place, wave height, wind speed, likelihood, impact, "Zingatia na jiandae") in
`description`, and the time window in `onset`/`expires`. Across all languages there are 1,206
distinct instruction strings. For each training example, treat **description + instruction + area +
onset/expires** as the source text. Only 310 records have description+instruction of 160 chars or
fewer, so nearly all of them really need compressing.

## Files

- `warnings.jsonl`: one record per unique alert-language block. These are the fields you asked for:
  `source, kind, country, iso2, date, language, event, severity, area, headline, description,
  instruction, url, archived_url, license, topic`. Extra CAP fields that are useful for
  time-window and condition facts: `urgency, certainty, response_type, sent, onset, expires,
  sender_name, msg_type, identifier`, and `dup_count`, which counts how many identical copies were
  collapsed into the record (the earliest copy is kept).
- `events.jsonl`: GDACS event records, kept separate from the warnings. **It is currently empty**
  (see Failures).
- `stats.md`: auto-generated count tables.
- `raw/`: cache of everything fetched (about 220 MB: CAP XML, feeds, CDX results, the S3
  manifest, `failures_network.json`, run logs). Reruns use this cache and only fetch what is missing.

Fields: `date` is the CAP `sent` date (YYYY-MM-DD). `language` is the CAP `<info><language>`
value, falling back to the feed's language suffix. One record per `<info>` block, so a
multilingual alert produces one record per language. Placeholder instructions such as "No
additional information." or "N/A" are set to null. Only alerts with `status=Actual` are kept.
Dedup key: language + headline + description + instruction (case-insensitive).

`topic`: `epidemic` and `agriculture` are assigned only when the CAP event or headline names a
disease or farmers/crops/livestock. Heat-wave and rain alerts often mention these in the body, and
the body is ignored for these two topics. Other topics come from keywords in the event first, then
the body, in en/fr/sw/pt/ar. To exclude the two topics later, filter
`topic not in {"epidemic","agriculture"}`.
These are the 4 epidemic records: NiMet "Meningitis watch" x3, and one Zambia alert whose event
field says "Anthrax outbreak" although the headline is about wind. No record is tagged
agriculture under the strict rule.

## Sources

| source (`source` prefix) | what | worked? | records |
|---|---|---|---|
| `alert-hub CAP:<feed>` | **Complete archive of alert-hub.org CAP feeds** in the public S3 bucket `cap-sources.s3.amazonaws.com`, listed with ListObjectsV2. These feeds are the ones behind the WMO Alert Hub, the Filtered Alert Hub and Google Public Alerts. 300 African feed prefixes; 4,199 real alert files fetched. 18 returned HTTP 403. | yes | 2,878 |
| `Wayback CAP:<feed>` | Internet Archive CDX (`<host>/api/cap/*`) for the 30 African services that host their own CAP (WMO ClimWeb `api/cap/rss.xml` sites: KMD, GMet, Benin, Togo, Malawi, Mali, Ethiopia, ...). 973 archived alert URLs, one snapshot each; about 20 were GeoJSON, not CAP, and are skipped. | yes | 842 |
| `NMHS CAP feed:<feed>` | Live RSS from those self-hosted services plus each linked CAP XML, from the alert-hub source registry (`alert-hub-sources.s3.amazonaws.com/json`) | yes, 27 of 30 hosts | 395 |

Swahili and other African-language feeds: `tz-tma-sw` is the only one with real content (568
files, 391 unique). `ug-dms-sw`, `ug-dms-lg`, `ug-unma-sw`, `ke-kmd-sw`, `ke-ndma-sw`, `tz-dmd-sw`,
`ng-nimet-ha`, `cm-meteo-ha`, `zw-msd-sn` and the Amharic, Oromo and Somali Ethiopian feeds are
registered but hold only alert-hub's seed/template files. Those templates (6 filenames, including
a 2013 Rwanda test flood alert, copied into every new prefix) are excluded, which removes all
pre-2018 dates. `ls-lms-st` (Sesotho) gives 9 records.

## Licenses / terms

- CAP feeds: each alert-hub RSS feed declares `<copyright>public domain</copyright>`, and the
  ClimWeb feeds say "public domain" too. The content is still authored by the national met
  services, so **cite the issuing service** (`sender_name`) and treat the "public domain" label as
  the feed's own statement, not a legal guarantee. Records store this as `license`.
- Wayback copies: the content belongs to the original publisher. The Internet Archive only
  supplies access, so cite the `archived_url` together with the original `url`.
- None of the data is personal. Some instructions include public emergency phone numbers
  (for example Côte d'Ivoire civil protection).

## Failures / blocks

- **ReliefWeb API: blocked.** v1 is decommissioned (HTTP 410). v2 returns 403 "not using an
  approved appname", because appnames now need pre-approval at
  https://apidoc.reliefweb.int/parameters#appname. The website and RSS return an empty HTTP 202
  bot challenge to scripts. So there are no `reliefweb_report` records. To add them, request an
  appname and add a stage.
- **GDACS: not collected, by choice.** `gdacs.org/robots.txt` specifies `Request-rate: 1/60` and
  `Visit-time: 0400-0645` (UTC). The run happened outside that window, and the JRC firewall also
  rejected the first request (403 when `;` is percent-encoded). The `gdacs` stage now follows both
  robots rules and skips itself outside the window. Running `--stages gdacs,build` between 04:00
  and 06:45 UTC fills `events.jsonl` (about 30 requests, about 30 min).
- Live feeds that failed (timeouts or connection errors): `za-saws-en` (caps.weathersa.co.za; the
  Wayback copy holds only an empty 2020 RSS), `ml-meteo-fr` (malimeteo.ml), `cg-anac-fr`
  (dirmet.cg). Mali and Congo are still covered through S3 and Wayback.
- TMA HTML "Tahadhari" pages (pre-CAP, `meteo.go.tz/weatheralerts/<id>`): Wayback has only about 7
  captures, which mostly say "hakuna tahadhari" (no warning). Not worth collecting; not included.
- `parse:*` counters in `stats.md` are the GeoJSON files Wayback archived under `api/cap/` paths.
  They are harmless.

## Politeness

User-Agent `hazard-corpus-research/0.1 (academic NLP research ...)`. robots.txt is checked for every
non-API host. Every host has its own rate limit: 1 request/s by default, about 1.7 request/s for
the S3 static bucket (it has no robots.txt), and 1 request per 61 s for GDACS. Failed requests are
retried with exponential backoff on 429/5xx. Network stages for different hosts run concurrently.

## Rerun

```bash
cd /Users/avinash/Desktop/ai_stuff_to_do/stuff_to_do/message_limits
/opt/anaconda3/bin/python3 src/scrape_hazards.py                       # all stages (uses raw/ cache), then build
/opt/anaconda3/bin/python3 src/scrape_hazards.py --stages build        # re-parse the cache only (offline)
/opt/anaconda3/bin/python3 src/scrape_hazards.py --stages gdacs,build  # run between 04:00 and 06:45 UTC
```

To pick up alerts issued after 2026-10-02, delete `raw/s3_manifest.json` so the bucket is listed
again. Live feeds are cached per day.
