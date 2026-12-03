"""Semantic gate for wording alternatives (Swahili/Luganda): Claude Opus 5.5 judges whether each
wording conveys its unit's English fact with the right meaning. The solver then uses only wordings
that pass BOTH the lexical checker and this gate.

usage: python src/sem_gate.py SRC_ALTS.json OUT_ALTS.json
Note: Claude is also a panel judge; gate and judge share a model family, so panel results for gated
output are reported per judge, with the GPT judges as the independent check.
"""
import json, os, re, sys
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import anthropic

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LNAME = {"sw": "Swahili", "lg": "Luganda"}
CACHE = os.path.join(ROOT, "cache", "sem_gate.jsonl")

PROMPT = """You are checking {lang} wordings for SMS health and farming advice. For each fact below,
several {lang} wordings were written. Decide for EACH wording whether it conveys the English fact
with the right meaning: right numbers and units, right conditions, and words that name the right
thing (e.g. a word meaning "table" or "chair" for "tablet" is WRONG; a word meaning "roast" for
"dry" is WRONG). Telegraphic style, digits, abbreviations and common English loanwords are fine.
Dropping a condition from the fact (e.g. "fast-breathing", "treated", "before storage") is WRONG.

{units}

Return only JSON: {{"<fact id>": ["ok" or "wrong", ...one per wording in order], ...}}"""


def load_cache():
    c = {}
    if os.path.exists(CACHE):
        for line in open(CACHE):
            r = json.loads(line)
            c[r["k"]] = r["out"]
    return c


def main(src, dst):
    advs = {a["id"]: a for a in json.load(open(os.path.join(ROOT, "data", "advisories.json")))}
    alts = json.load(open(os.path.join(ROOT, "data", src)))
    client = anthropic.Anthropic()
    cache = load_cache()
    usage = [0, 0]
    jobs = [(aid, l) for aid in alts for l in ("sw", "lg")]

    def one(job):
        aid, l = job
        al = alts[aid][l]["alts"]
        blocks = []
        for u in advs[aid]["units"]:
            ws = al.get(u["id"], [])
            if not ws:
                continue
            lines = "\n".join(f"  {i+1}. {w['text']}" for i, w in enumerate(ws))
            blocks.append(f'{u["id"]}: {u["text"]}\n{lines}')
        prompt = PROMPT.format(lang=LNAME[l], units="\n\n".join(blocks))
        k = f"{src}|{aid}|{l}"
        if k in cache:
            return job, cache[k]
        for attempt in range(3):
            m = client.messages.create(model="claude-opus-5-5", max_tokens=8000,
                                       messages=[{"role": "user", "content": prompt}],
                                       output_config={"effort": "low"})
            usage[0] += m.usage.input_tokens; usage[1] += m.usage.output_tokens
            t = next((b.text for b in m.content if b.type == "text"), "")
            try:
                d = json.loads(re.search(r"\{.*\}", t, re.S).group(0))
                with open(CACHE, "a") as f:
                    f.write(json.dumps({"k": k, "out": d}) + "\n")
                return job, d
            except Exception:
                continue
        print(f"gate: no parseable verdict for {k} after 3 attempts; wordings left unverified", file=sys.stderr)
        return job, None

    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(one, jobs))
    stats = {"sw": [0, 0], "lg": [0, 0]}
    for (aid, l), d in results:
        for u in advs[aid]["units"]:
            ws = alts[aid][l]["alts"].get(u["id"], [])
            vs = (d or {}).get(u["id"], [])
            if not isinstance(vs, list):
                vs = []
            for i, w in enumerate(ws):
                v = vs[i] if i < len(vs) else None
                # FAIL CLOSED: a wording passes the gate only on an explicit "ok" aligned to it.
                # A missing job, malformed JSON, a truncated list or an unknown label leaves the
                # wording unverified (sem_ok=False) and records why, for review.
                w["sem_ok"] = d is not None and v == "ok"
                if d is None:
                    w["sem_fail"] = "gate_unparsed"
                elif v is None:
                    w["sem_fail"] = "no_verdict_for_wording"
                elif v not in ("ok", "wrong"):
                    w["sem_fail"] = f"unknown_label:{v}"
                else:
                    w.pop("sem_fail", None)
                stats[l][0] += 1; stats[l][1] += w["sem_ok"]
    json.dump(alts, open(os.path.join(ROOT, "data", dst), "w"), ensure_ascii=False, indent=1)
    for l, (n, ok) in stats.items():
        print(l, f"wordings passing semantic gate {ok}/{n} = {ok/n:.2f}")
    print("tokens in/out", usage, f"cost ~${(usage[0]*4 + usage[1]*20)/1e6:.2f}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
