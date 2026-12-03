"""Deterministic unit verification: does a text carry a unit's critical content?

A check "N@concept" passes if the number N occurs within WINDOW characters of a word matching
the concept's pattern in the target language; "@concept" needs only the concept; "N" only the
number. Numbers are matched as whole tokens after removing thousands separators; decimals are
distinct values ("2.5" never matches "2"); see parse_number_token for the separator rule.
The lexicon was built from the English source and extended (before any baseline was run) using
the wording alternatives generated for the solver; it is frozen thereafter.
"""
import re

WINDOW = 40

# concept -> {lang: regex}. Patterns are matched case-insensitively against word-ish spans.
L = {
 # units of time
 "hours":   {"en": r"hours?|hrs?|h\b", "sw": r"saa", "lg": r"s+aawa|esaawa"},
 "minutes": {"en": r"min(ute)?s?", "sw": r"dakika", "lg": r"d+akiika|d+akika|edakiika|min"},
 "seconds": {"en": r"sec(ond)?s?", "sw": r"sekunde|sekondi", "lg": r"s[ie]kond[ia]|sekunde|sikonda|sec"},
 "days":    {"en": r"days?|daily", "sw": r"siku|kila siku", "lg": r"n+aku|lunaku|olunaku|bulijjo|buli lunaku"},
 "weeks":   {"en": r"weeks?|wks?|weekly", "sw": r"wiki", "lg": r"w+iiki|wiki|s+abbiiti|sabiiti|wiiki"},
 "months":  {"en": r"months?|mo\b|monthly", "sw": r"mwezi|miezi", "lg": r"m[wy]ezi"},
 "years":   {"en": r"years?|yrs?|y\b|yr", "sw": r"mwaka|miaka", "lg": r"m[wy]aka"},
 "times":   {"en": r"times?|twice|x\b|doses?", "sw": r"mara|dozi", "lg": r"[mn]?[iu]lundi|[mn]?[iu]rundi|mirundi|mulundi|dozi|ddoozi|doozi"},
 # quantities
 "ml":      {"en": r"ml|millilit", "sw": r"ml|milili", "lg": r"ml|milili"},
 "litre":   {"en": r"lit(re|er)s?|l\b|ltr", "sw": r"lita|l\b|ltr", "lg": r"l+iita|lita|l\b|ltr|liita"},
 "mg":      {"en": r"mg", "sw": r"mg", "lg": r"mg"},
 "g":       {"en": r"g\b|grams?|gm", "sw": r"g\b|gramu|gm", "lg": r"g\b|g+r?aamu|gramu|gm|ggulaamu|gulaamu"},
 "kg":      {"en": r"kg|kilo", "sw": r"kg|kilo", "lg": r"kg|kilo|kkiro|kiro"},
 "cm":      {"en": r"cm|centimet", "sw": r"cm|sentimita", "lg": r"cm|sentimita|sentimiita"},
 "m":       {"en": r"m\b|met(re|er)s?", "sw": r"m\b|mita", "lg": r"m\b|mita|m+iita|mmita"},
 "percent": {"en": r"%|percent|per cent", "sw": r"%|asilimia", "lg": r"%|ebitundu|kikumi|bitundu"},
 "tablet":  {"en": r"tab(let)?s?|pills?", "sw": r"vidonge|kidonge|tembe", "lg": r"[mn]?peke|mpeke|empeke|buweke|kaweke|kkerere|tab"},
 "sachet":  {"en": r"sachets?|packets?|pack", "sw": r"pakiti|sacheti|kifurushi", "lg": r"pak[ie]ti|kapakiti|sacheti|kaveera|akapaketi|paketi|kasawo|akasawo"},
 "drop":    {"en": r"drops?", "sw": r"tone|matone", "lg": r"[ae]?ttondo|tondo|kattondo|ttonnyeze|matondo"},
 "bottletop": {"en": r"bottle ?(top|cap)|caps?|lids?", "sw": r"kifuniko|vifuniko", "lg": r"kisaanikira|kisanikira|kifundikwa|kifuniko|kkoolera|akasaanikira|kasaanikira"},
 "seed":    {"en": r"seeds?", "sw": r"mbegu", "lg": r"[mn]?siga|ensigo|nsigo|mbegu|ensiigo|siigo"},
 "half":    {"en": r"half|1/2", "sw": r"nusu|1/2", "lg": r"kitundu|kimu kya kubiri|1/2|kitundu kya"},
 # products
 "ors":     {"en": r"ors\b|oral rehydration", "sw": r"ors\b|maji ya chumvi", "lg": r"ors\b"},
 "zinc":    {"en": r"zinc", "sw": r"zinki|zinc", "lg": r"zinki|zinc|zinka"},
 "act":     {"en": r"act\b|artemether|lumefantrine|coartem|\bal\b", "sw": r"act\b|artemether|lumefantrine|coartem|\bal\b|alu\b", "lg": r"act\b|artemether|lumefantrine|coartem|\bal\b|alu\b"},
 "amoxicillin": {"en": r"amox", "sw": r"amox|amoks", "lg": r"amox|amoks"},
 "paracetamol": {"en": r"paracetamol|panadol", "sw": r"paracetamol|parasetamol|panadol", "lg": r"paracetamol|parasetamol|panadol|paraseetamolo"},
 "iron":    {"en": r"iron|ferrous|ifa\b", "sw": r"chuma|madini ya chuma|iron|ifa\b|ferrous", "lg": r"kyuma|iron|ayoni|ayini|ifa\b|ferrous|ekyuma"},
 "vitamina": {"en": r"vitamin ?a\b|vit ?a\b", "sw": r"vitamini ?a\b|vitamin ?a\b|vit ?a\b", "lg": r"vitamini ?a\b|vitamin ?a\b|vit ?a\b|vitamiini ?a\b"},
 "albendazole": {"en": r"albendazol", "sw": r"albendazol", "lg": r"albendazol"},
 "sp":      {"en": r"\bsp\b|fansidar|sulfadoxine", "sw": r"\bsp\b|fansidar|sulfadoxine", "lg": r"\bsp\b|fansidar|sulfadoxine"},
 "chlorine": {"en": r"chlorine|waterguard|jik", "sw": r"klorini|chlorine|waterguard|jik", "lg": r"kiloriini|kilolini|chlorine|klorini|waterguard|kloriini|kiloliini|jik"},
 "chlorhexidine": {"en": r"chlorhex", "sw": r"chlorhex|klorhek|klorheksidini", "lg": r"chlorhex|klorhek|kulolekisidiini|kilorekisidini"},
 "tetanus": {"en": r"tetanus|\btd\b|\btt\b", "sw": r"pepopunda|tetanasi|tetanus|\btd\b|\btt\b", "lg": r"tetanasi|tetanus|\btd\b|\btt\b|kalogojjo|tetano"},
 "measles": {"en": r"measles|\bmr\b", "sw": r"surua|measles|\bmr\b", "lg": r"[mn]?se+ru|measles|\bmr\b|lukusense|olukusense"},
 "polio":   {"en": r"polio|penta", "sw": r"polio|penta", "lg": r"polio|penta|poliyo"},
 "mancozeb": {"en": r"mancozeb", "sw": r"mancozeb|mankozebu", "lg": r"mancozeb|mankozebu"},
 "metalaxyl": {"en": r"metalaxyl|ridomil", "sw": r"metalaxyl|metalaksil|ridomil", "lg": r"metalaxyl|metalaksil|ridomil"},
 "lambda":  {"en": r"lambda|cyhalothrin|karate", "sw": r"lambda|cyhalothrin|karate", "lg": r"lambda|cyhalothrin|karate"},
 "cypermethrin": {"en": r"cypermethrin", "sw": r"cypermethrin|saipamethrin|cypermetrin", "lg": r"cypermethrin|saipamethrin|cypermetrin"},
 "emamectin": {"en": r"emamectin", "sw": r"emamectin|emamektin", "lg": r"emamectin|emamektin"},
 "glyphosate": {"en": r"glyphosate|roundup", "sw": r"glyphosate|glifosate|glyphosat|roundup", "lg": r"glyphosate|glifosate|glyphosat|roundup|gulaifosati|gilayifosati"},
 "amitraz":  {"en": r"amitraz", "sw": r"amitraz|amitrazi", "lg": r"amitraz|amitrazi"},
 "copper":   {"en": r"copper", "sw": r"copper|shaba|kopa", "lg": r"copper|kikomo|kopa|copa|kikopa"},
 "dap":      {"en": r"\bdap\b", "sw": r"\bdap\b", "lg": r"\bdap\b"},
 "urea":     {"en": r"urea", "sw": r"urea|yuria", "lg": r"urea|yuria|yuriya|yuuriya"},
 "pics":     {"en": r"pics|hermetic|airtight", "sw": r"pics|hermetic|isiyopitisha hewa", "lg": r"pics|hermetic|tezziyingiza mpewo|tezziyingiza mukka|tezikkiriza mpewo"},
 "newcastle": {"en": r"newcastle", "sw": r"newcastle|mdondo|kideri", "lg": r"newcastle|nyuukaasoli|nyukasoli|mutyaba"},
 # people, places, crops, animals, conditions
 "pregnant": {"en": r"pregnan", "sw": r"mjamzito|wajawazito|ujauzito|mimba|mja mzito|wajawazito", "lg": r"lubuto|olubuto|ab+a?kyala ab+ali b+?andu|bali bbanda|b+ali b+ali b+andu|mbuto|mbuto|bazito|olubuto|lubuto"},
 "children": {"en": r"child|kid", "sw": r"watoto|mtoto", "lg": r"baana|omwana|abaana|mwana|baato"},
 "birth":    {"en": r"birth|born|deliver", "sw": r"kuzaliwa|kujifungua|azaliwe|kuzaa|ujifungue|kujifungu", "lg": r"zaal|kuzaala|azaalibwa|ozaala|ozaale|kuzaalibwa|okuzaala"},
 "facility": {"en": r"facility|clinic|hospital|health cent(re|er)|health worker|health care", "sw": r"kituo|hospitali|zahanati|kliniki|kituo cha afya", "lg": r"d+waa?lir|kalwaliro|kiraliro|kilinik|kliniki|omusawo|byobulamu"},
 "clinic":   {"en": r"facility|clinic|hospital|health cent(re|er)|health worker", "sw": r"kituo|hospitali|zahanati|kliniki", "lg": r"d+waa?lir|kalwaliro|kiraliro|kilinik|kliniki|omusawo|byobulamu"},
 "bleeding": {"en": r"bleed|blood", "sw": r"damu|kuvuja", "lg": r"musaayi|omusaayi|kuvaamu omusaayi"},
 "headache": {"en": r"headache|head", "sw": r"kichwa", "lg": r"mutwe|omutwe"},
 "fever":    {"en": r"fever|temperature|hot", "sw": r"homa", "lg": r"musujja|omusujja|lusujja"},
 "swelling": {"en": r"swell|swoll", "sw": r"kuvimba|uvimbe|kuvimba", "lg": r"kuzimba|okuzimba|kuzimbye|zimba"},
 "transport": {"en": r"transport", "sw": r"usafiri", "lg": r"ntambula|entambula|transport"},
 "card":     {"en": r"card|book", "sw": r"kadi", "lg": r"kaadi|kadi"},
 "hiv":      {"en": r"hiv|arv|\bart\b", "sw": r"vvu|hiv|arv|ukimwi", "lg": r"siriimu|hiv|arv|mukenenya|akawuka"},
 "tb":       {"en": r"\btb\b|tuberculosis", "sw": r"\btb\b|kifua kikuu", "lg": r"\btb\b|kafuba|akafuba|lufuba"},
 "stool":    {"en": r"stools?|poo|diarrh", "sw": r"kinyesi|choo|kuhara", "lg": r"mbiro|bbiro|kubiibwa|biibwa|kalimbwe|kunyaala|bwen|nyaala|kuddukana|kiddukano|ekiddukano|ddukan|kubiiro|kwenyaala"},
 "toilet":   {"en": r"toilet|latrine", "sw": r"choo", "lg": r"kabuyonjo|kaabuyonjo|kabuyonyo|toyireeti|kaabuyonjo"},
 "breastfeed": {"en": r"breast", "sw": r"nyonyesh|maziwa ya mama|ya mama", "lg": r"bbeere|mabeere|kuyonsa|yonsa|nnyonsa|enyonsa|kwonsa"},
 "breathing": {"en": r"breath", "sw": r"pumu|kupumua|pumzi", "lg": r"kussa|okussa|\bassa|omukka"},
 "drink":    {"en": r"drink", "sw": r"kunywa|kunyw", "lg": r"nywa|kunywa|okunywa"},
 "food":     {"en": r"food|meal|eat|milk", "sw": r"chakula|vyakula|kula|maziwa", "lg": r"mmere|emmere|kulya|lya|mata|amata"},
 "water":    {"en": r"water", "sw": r"maji", "lg": r"mazzi|amazzi"},
 "boil":     {"en": r"boil", "sw": r"chems?h|chemka", "lg": r"[fv]umb|kufumba|okufumba|bugumu|kuvumba|esebe|kweseza|eseza|kusaanuusa|kukaza|kukaza|seddemu|esedde|kusegula|segudde|kweseza|bugumya|bbugumu"},
 "cup":      {"en": r"cups?|mug", "sw": r"kikombe|vikombe", "lg": r"kikopo|bikopo|kikompe|bikompe"},
 "cloth":    {"en": r"cloth", "sw": r"kitambaa|nguo", "lg": r"lugoye|olugoye|kitambaala|ekitambaala|lugoye"},
 "soap":     {"en": r"soap", "sw": r"sabuni", "lg": r"ssabuuni|sabuuni|ssabbuuni|sabuni"},
 "hands":    {"en": r"hands?", "sw": r"mikono|mkono", "lg": r"ngalo|engalo|mikono|emikono"},
 "cough":    {"en": r"cough", "sw": r"kikohozi|kohoa", "lg": r"kkolola|kukolola|okukolola|kolola"},
 "gloves":   {"en": r"gloves?", "sw": r"gl[ao]vu|gloves?", "lg": r"g+a+l[ao]+vu|giraavu|gloves?"},
 "mask":     {"en": r"mask", "sw": r"barakoa|mask|maski", "lg": r"masiki|maaski|mask|kikoozi|kibikka"},
 "boots":    {"en": r"boots?", "sw": r"buti|viatu", "lg": r"buutu|bbuutu|buuti|bbuuti|ngatto|bbuuti"},
 "container": {"en": r"containers?|bottles?|tins?", "sw": r"chombo|vyombo|chupa|kopo|madumu|dumu", "lg": r"kyombo|bibya|ekibya|kibya|bidomola|kidomola|cupa|eccupa|bupa|bucupa|ccupa|katani|bikebe|ekikebe|kikebe|bikopo"},
 "tarpaulin": {"en": r"tarp|raised|rack|mat", "sw": r"turubai|tarpaulin|kichanja|mkeka", "lg": r"t+undubaali|turubali|tando|tarpaulin|kitanda|kalandaalo|mukeeka|katandaala"},
 "rain":     {"en": r"rain", "sw": r"mvua", "lg": r"nkuba|enkuba"},
 "wind":     {"en": r"wind", "sw": r"upepo", "lg": r"mpewo|empewo|kibuyaga|mbuyaga"},
 "field":    {"en": r"field|garden|farm", "sw": r"shamba|shambani", "lg": r"nnimiro|ennimiro|nimiro|lusuku|olusuku"},
 "funnel":   {"en": r"funnel|whorl", "sw": r"kitovu|katikati|funnel|faneli|moyo", "lg": r"mutima|omutima|wakati|mumutwe|munda|ensonda|kikonde|matumbi|kuntikko|ntikko|kifunfugu"},
 "stick":    {"en": r"stick", "sw": r"fimbo|kijiti|uma|panda", "lg": r"muggo|omuggo|kati|akati|lubaawo|kayinja|kiti|ekiti"},
 "milk":     {"en": r"milk", "sw": r"maziwa", "lg": r"mata|amata"},
 "slaughter": {"en": r"slaughter|kill|meat", "sw": r"chinja|kuchinja|nyama", "lg": r"tta|kutta|okusala|sala|nnyama|ennyama|kusala"},
 "harvest":  {"en": r"harvest|pick", "sw": r"vun[ae]|kuvuna|mavuno", "lg": r"kungula|kukungula|okukungula|makungula|nogola|kunoga|noga|kunogola"},
 "maize":    {"en": r"maize|corn", "sw": r"mahindi", "lg": r"kasooli|kasoli|kasooli"},
 "beans":    {"en": r"beans?", "sw": r"maharage|maharagwe", "lg": r"bijanjaalo|ebijanjaalo|ebinyebwa|binyebwa|bijanjalo"},
 "tomato":   {"en": r"tomato", "sw": r"nyanya", "lg": r"nnyaanya|nyaanya|ennyaanya|nyanya"},
 "potato":   {"en": r"potato", "sw": r"viazi", "lg": r"lumonde|bijjanjaalo|monde|obumonde|lumonde|mmonde|kaamonde|ndaazi|lumoonde"},
 "cabbage":  {"en": r"cabbage", "sw": r"kabichi|kabeji", "lg": r"kabbeeji|kabbagi|kabichi|kabeji|ekabbeeji|kabbeegi"},
 "cattle":   {"en": r"cattle|cows?", "sw": r"ng'ombe|ngombe", "lg": r"nte|ente|zente"},
 "goats":    {"en": r"goats?", "sw": r"mbuzi", "lg": r"mbuzi|embuzi"},
 "coffee":   {"en": r"coffee", "sw": r"kahawa", "lg": r"mmwanyi|emmwanyi|mwanyi|kaawa|kawa"},
 "banana":   {"en": r"banana", "sw": r"ndizi|migomba|mgomba", "lg": r"matooke|ttooke|lutooke|bitooke|kitooke|lusuku|ndizi|biwagu|muwagu|mitooke"},
 "cassava":  {"en": r"cassava", "sw": r"muhogo|mihogo", "lg": r"muwogo|emiwogo|miwogo|omuwogo"},
 "rice":     {"en": r"rice|paddy", "sw": r"mpunga|mchele", "lg": r"muceere|omuceere|mucele"},
 "net":      {"en": r"nets?", "sw": r"chandarua|vyandarua|neti", "lg": r"katimba|akatimba|butimba|neti"},
}

# A number token is a maximal run of digits with single "." or "," between digit groups. It may not
# start right after "." or "," (as before, so ".5" yields nothing) and is never split mid-run.
NUM_TOKEN_RE = re.compile(r"(?<![\d.,])\d+(?:[.,]\d+)*(?![\d])")
_THOUSANDS = re.compile(r"(\d{1,3}(?:,\d{3})+)(?:\.(\d+))?")


def _decimal(ip, fp):
    """Canonical decimal string: trailing fractional zeros dropped ("2.50" -> "2.5", "3.0" -> "3")."""
    fp = fp.rstrip("0")
    return f"{ip}.{fp}" if fp else ip


def parse_number_token(tok, lang=None):
    """Values (strings) denoted by one number token. Rule, in order:
      1. no separator: the digits as written ("05" stays "05").
      2. thousands, any language: 1-3 digits then one or more ",ddd" groups (exactly 3 digits each),
         optionally followed by ".d+" -> separators removed ("10,000" -> "10000", "1,500" -> "1500",
         "1,234.5" -> "1234.5"). This also holds in French, where "2,500" is therefore read as 2500.
      3. one "." between two digit groups: a decimal, in every language ("2.5" -> "2.5",
         "0.5" -> "0.5", "3.0" -> "3"). "1.000" is read as the decimal 1.000 = "1": dotted
         thousands are not supported (the only x.ddd token in the data, "7.000 km" visibility in a
         French alert, is a decimal).
      4. one "," between two digit groups that is not rule 2: a decimal comma in French
         (lang == "fr": "2,5" -> "2.5", "34,98" -> "34.98"); in every other language a list
         separator, giving separate numbers ("6,10" -> "6", "10").
      5. anything else (several separators that are not rule 2, e.g. "6,10,14" or the date
         "12.10.2025"): split at every separator into separate integers.
    Decimals are therefore distinct from integers: "2.5" never matches an anchor "2"."""
    if "." not in tok and "," not in tok:
        return [tok]
    m = _THOUSANDS.fullmatch(tok)
    if m:
        ip = m.group(1).replace(",", "")
        return [_decimal(ip, m.group(2)) if m.group(2) else ip]
    m = re.fullmatch(r"(\d+)\.(\d+)", tok)
    if m:
        return [_decimal(m.group(1), m.group(2))]
    m = re.fullmatch(r"(\d+),(\d+)", tok)
    if m and lang == "fr":
        return [_decimal(m.group(1), m.group(2))]
    return re.split(r"[.,]", tok)


def numbers(text, lang=None):
    """(value, start, end) for each number in text, normalised by parse_number_token (thousands
    separators removed; decimals kept as distinct canonical values with "." as the decimal point).
    lang only matters for a single comma between digit groups: decimal in French, list elsewhere.
    Values from one token (e.g. the list "6,10") share the token's span."""
    out = []
    for m in NUM_TOKEN_RE.finditer(text):
        for v in parse_number_token(m.group(0), lang):
            out.append((v, m.start(), m.end()))
    return out


_cache = {}


def concept_re(concept, lang):
    key = (concept, lang)
    if key not in _cache:
        pat = L[concept][lang]
        if lang != "en":  # loanwords and abbreviations often appear in English form
            pat = pat + "|" + L[concept]["en"]
        _cache[key] = re.compile(r"(?:" + pat + r")", re.IGNORECASE)
    return _cache[key]


def check_one(text, chk, lang):
    if "@" in chk:
        num, concept = chk.split("@")
        spans = [(m.start(), m.end()) for m in concept_re(concept, lang).finditer(text)]
        if not spans:
            return False
        if not num:
            return True
        for v, s, e in numbers(text, lang):
            if v != num:
                continue
            for cs, ce in spans:
                if cs - WINDOW <= s <= ce + WINDOW:
                    return True
        return False
    return any(v == chk for v, _, _ in numbers(text, lang))


def unit_present(text, unit, lang):
    return all(check_one(text, c, lang) for c in unit["checks"])


def bundle_complete(text, adv, lang):
    crit = [u for u in adv["units"] if u["critical"]]
    return all(unit_present(text, u, lang) for u in crit)


def critical_recall(text, adv, lang):
    crit = [u for u in adv["units"] if u["critical"] and u["checks"]]
    if not crit:
        return 1.0
    return sum(unit_present(text, u, lang) for u in crit) / len(crit)


NUM_WORDS = {"once": "1", "one": "1", "first": "1", "a day": "1", "twice": "2", "two": "2",
             "second": "2", "both": "2", "each of": "1"}


def source_numbers(adv):
    """Numbers stated in the vetted source, including ones written as words ("once", "first")."""
    s = set()
    for u in adv["units"]:
        s.update(v for v, _, _ in numbers(u["text"], "en"))  # vetted sources are English
        low = u["text"].lower()
        s.update(v for w, v in NUM_WORDS.items() if re.search(r"\b" + w + r"\b", low))
    return s


def unsupported_numbers(text, adv, lang=None):
    """Numbers in the output that appear nowhere in the vetted source (possible fabricated values)."""
    src = source_numbers(adv)
    return [v for v, _, _ in numbers(text, lang) if v not in src]


EN_FUNC = set("""the a an and or of for in on at to with without each every after before until if is are be
this that these those it its your you he she they them do does not no never only all any more than
give take mix use keep wait spray wash put go get make stop start continue repeat apply dry store plant
day days week weeks month months year years hour hours minutes times time once twice dose doses
child children baby babies water food milk even when while from by as per also first then still""".split())


def english_ratio(text):
    toks = re.findall(r"[a-zA-Z']+", text.lower())
    toks = [t for t in toks if len(t) > 1]
    if not toks:
        return 0.0
    return sum(t in EN_FUNC for t in toks) / len(toks)


WRONG_LANG = 0.25


def wrong_language(text, lang):
    """Deterministic flag for output that is largely English when Swahili/Luganda was asked for."""
    return lang != "en" and english_ratio(text) > WRONG_LANG


def alt_wrong_language(text, lang):
    """Per-wording version (short texts): reject if >=3 tokens and at least half are English function words."""
    toks = [t for t in re.findall(r"[a-zA-Z']+", text.lower()) if len(t) > 1]
    return lang != "en" and len(toks) >= 3 and english_ratio(text) >= 0.5
