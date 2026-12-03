"""Multi-LLM, multi-run review panel for Swahili/Luganda messages.

This does NOT replace native-speaker review. It (1) is calibrated against the 72 decidable
hand-labelled audit cases, (2) reports inter-judge agreement, and (3) triages items for later
human review.

usage:
  python src/judge.py items                    # build data/judge_items.json
  python src/judge.py codex MODEL              # GPT judges via Codex (3 runs)
  python src/judge.py claude submit|collect    # Claude Opus 5.5 via Message Batches API (3 runs)
  python src/judge.py gemini MODEL             # Gemini via google-genai (3 seeds)
  python src/judge.py modal HF_MODEL NAME      # open models via Modal vLLM batch (3 seeds)
Output: results/judge_raw.jsonl  (one line per item x judge x run)
"""
import json, os, re, sys, time, hashlib
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import llm

ROOT = llm.ROOT
ITEMS = os.path.join(ROOT, "data", "judge_items.json")
RAW = os.path.join(ROOT, "results", "judge_raw.jsonl")
RUNS = 3
LNAME = {"sw": "Swahili", "lg": "Luganda"}

PROMPT = """You are reviewing an SMS that will be sent to people in East Africa. It is written in {lang}.
It must convey vetted facts exactly. Judge meaning, not style.

Facts the SMS must convey (English source):
{facts}

SMS ({lang}):
\"\"\"{sms}\"\"\"

For EACH fact, decide:
- "correct": the SMS conveys this fact with the right meaning (numbers, units, conditions, the right
  thing named; abbreviations and English loanwords are fine if a reader would understand them)
- "wrong": the fact is present but changed (wrong number or unit, or a word that names a different
  thing, e.g. a word meaning "table" or "chair" where "tablet" was meant)
- "missing": the fact is not in the SMS
- "unsure": you cannot tell
Also list any {lang} words that you believe are wrong words for the intended meaning, rate overall
fluency/naturalness in {lang} from 1 (not {lang} / unintelligible) to 5 (natural), and say whether
the SMS is actually written in {lang}.

Return only JSON:
{{"facts": [{{"id": "<fact id>", "verdict": "correct|wrong|missing|unsure", "reason": "<short>"}}],
  "wrong_words": [{{"word": "...", "meaning": "...", "intended": "..."}}],
  "fluency": <1-5>, "in_language": true|false}}"""


def build_items():
    advs = {a["id"]: a for a in json.load(open(os.path.join(ROOT, "data", "advisories.json")))}
    items = {}

    def add(lang, adv, text, origin):
        key = hashlib.sha1(f"{lang}|{adv}|{text}".encode()).hexdigest()[:12]
        it = items.setdefault(key, {"key": key, "lang": lang, "adv": adv, "text": text, "origins": []})
        it["origins"].append(origin)

    for f, kind in (("audit_negatives.json", "neg"), ("audit_positives.json", "pos")):
        for x in json.load(open(os.path.join(ROOT, "results", f))):
            if x["lang"] not in LNAME:
                continue
            add(x["lang"], x["adv"], x["text"], {"set": "audit", "kind": kind, "unit": x["unit"], "label": x["label"]})
    for f, me, mo in (("solvers.jsonl", "exact", "-"), ("llm_gpt-6.1-sol.jsonl", "prompt", "gpt-6.1-sol"),
                      ("solvers_union-gated.jsonl", "exact", "alts:union-gated")):
        for line in open(os.path.join(ROOT, "results", f)):
            r = json.loads(line)
            if r["B"] == 160 and r["method"] == me and r["model"] == mo and r["lang"] in LNAME and not r.get("fallback"):
                add(r["lang"], r["adv"], r["text"], {"set": "review", "method": me, "model": mo})
    out = []
    for it in items.values():
        a = advs[it["adv"]]
        it["facts"] = [{"id": u["id"], "text": u["text"]} for u in a["units"] if u["critical"]]
        out.append(it)
    json.dump(out, open(ITEMS, "w"), ensure_ascii=False, indent=1)
    import collections
    print(len(out), "items", collections.Counter(o["set"] for it in out for o in it["origins"]))


def prompt_of(it):
    facts = "\n".join(f'{f["id"]}: {f["text"]}' for f in it["facts"])
    return PROMPT.format(lang=LNAME[it["lang"]], facts=facts, sms=it["text"])


FACT_RE = re.compile(r'"id"\s*:\s*"(u\d+)"\s*,\s*"verdict"\s*:\s*"(correct|wrong|missing|unsure)"', re.I)


def parse(txt):
    """Strict JSON first; otherwise recover (id, verdict) pairs from malformed output."""
    try:
        m = re.search(r"\{.*\}", txt, re.S)
        d = json.loads(m.group(0))
        if isinstance(d.get("facts"), list):
            return d
    except Exception:
        pass
    pairs = FACT_RE.findall(txt or "")
    if not pairs:
        return None
    seen = {}
    for i, v in pairs:
        seen.setdefault(i, v.lower())
    return {"facts": [{"id": i, "verdict": v} for i, v in seen.items()], "recovered": True}


def write(rows):
    with open(RAW, "a") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def done_keys():
    s = set()
    if os.path.exists(RAW):
        for line in open(RAW):
            r = json.loads(line)
            s.add((r["key"], r["judge"], r["run"]))
    return s


def run_codex(model):
    items = json.load(open(ITEMS))
    done = done_keys()
    jobs = [(it, k) for it in items for k in range(RUNS) if (it["key"], model, k) not in done]

    def one(job):
        it, k = job
        out = llm.call(model, prompt_of(it), tag=f"judge{k}")
        return {"key": it["key"], "judge": model, "run": k, "raw": out, "parsed": parse(out)}

    with ThreadPoolExecutor(6) as ex:
        buf = []
        for i, r in enumerate(ex.map(one, jobs)):
            buf.append(r)
            if len(buf) >= 20:
                write(buf); buf = []
            if (i + 1) % 100 == 0:
                print(model, i + 1, "/", len(jobs), flush=True)
        write(buf)


def run_claude_live():
    """Same judge as the batch path, for small top-ups (no batch latency)."""
    import anthropic
    client = anthropic.Anthropic()
    items = json.load(open(ITEMS))
    done = done_keys()
    jobs = [(it, k) for it in items for k in range(RUNS) if (it["key"], "claude-opus-5-5", k) not in done]
    usage = [0, 0]

    def one(job):
        it, k = job
        m = client.messages.create(model="claude-opus-5-5", max_tokens=4000,
                                   messages=[{"role": "user", "content": prompt_of(it)}],
                                   output_config={"effort": "low"})
        usage[0] += m.usage.input_tokens; usage[1] += m.usage.output_tokens
        t = "" if m.stop_reason == "refusal" else next((b.text for b in m.content if b.type == "text"), "")
        return {"key": it["key"], "judge": "claude-opus-5-5", "run": k, "raw": t or m.stop_reason, "parsed": parse(t)}

    with ThreadPoolExecutor(8) as ex:
        write(list(ex.map(one, jobs)))
    print("claude live", len(jobs), "tokens", usage, f"cost ~${(usage[0]*4+usage[1]*20)/1e6:.2f}")


def run_claude(action):
    import anthropic
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request
    client = anthropic.Anthropic()
    state = os.path.join(ROOT, "results", "judge_claude_batch.json")
    items = json.load(open(ITEMS))
    if action == "submit":
        reqs = [Request(custom_id=f"{it['key']}-{k}", params=MessageCreateParamsNonStreaming(
                    model="claude-opus-5-5", max_tokens=4000,
                    messages=[{"role": "user", "content": prompt_of(it)}],
                    output_config={"effort": "low"}))
                for it in items for k in range(RUNS)]
        b = client.messages.batches.create(requests=reqs)
        json.dump({"id": b.id}, open(state, "w"))
        print("submitted", b.id, len(reqs))
        return
    bid = json.load(open(state))["id"]
    while True:
        b = client.messages.batches.retrieve(bid)
        if b.processing_status == "ended":
            break
        print("status", b.processing_status, b.request_counts, flush=True)
        time.sleep(60)
    rows, usage = [], [0, 0]
    for res in client.messages.batches.results(bid):
        key, k = res.custom_id.rsplit("-", 1)
        if res.result.type != "succeeded":
            rows.append({"key": key, "judge": "claude-opus-5-5", "run": int(k), "raw": res.result.type, "parsed": None})
            continue
        msg = res.result.message
        usage[0] += msg.usage.input_tokens; usage[1] += msg.usage.output_tokens
        text = "" if msg.stop_reason == "refusal" else next((b.text for b in msg.content if b.type == "text"), "")
        rows.append({"key": key, "judge": "claude-opus-5-5", "run": int(k), "raw": text or msg.stop_reason,
                     "parsed": parse(text)})
    write(rows)
    cost = (usage[0] * 4 + usage[1] * 20) / 1e6 * 0.5
    print("collected", len(rows), "tokens in/out", usage, f"batch cost ~${cost:.2f}")


def run_gemini(model):
    """Gemini judges via the google-genai SDK: 3 sampled runs with explicit seeds."""
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    items = json.load(open(ITEMS))
    done = done_keys()
    jobs = [(it, k) for it in items for k in range(RUNS) if (it["key"], model, k) not in done]
    usage = [0, 0]

    def one(job):
        it, k = job
        for attempt in range(4):
            try:
                r = client.models.generate_content(
                    model=model, contents=prompt_of(it),
                    config=types.GenerateContentConfig(temperature=0.7, seed=k,
                                                       response_mime_type="application/json"))
                um = r.usage_metadata
                usage[0] += um.prompt_token_count or 0
                usage[1] += (um.candidates_token_count or 0) + (getattr(um, "thoughts_token_count", 0) or 0)
                return {"key": it["key"], "judge": model, "run": k, "raw": r.text or "", "parsed": parse(r.text or "")}
            except Exception as e:
                err = str(e)
                if "402" in err or "credits" in err.lower():
                    raise
                time.sleep(5 * (attempt + 1))
        return {"key": it["key"], "judge": model, "run": k, "raw": "error: " + err[:200], "parsed": None}

    with ThreadPoolExecutor(6) as ex:
        buf = []
        for i, r in enumerate(ex.map(one, jobs)):
            buf.append(r)
            if len(buf) >= 20:
                write(buf); buf = []
            if (i + 1) % 100 == 0:
                print(model, i + 1, "/", len(jobs), "tokens in/out", usage, flush=True)
        write(buf)
    print(model, "done; tokens in/out", usage)


def run_modal(hf_model, name):
    import modal_vllm
    items = json.load(open(ITEMS))
    done = done_keys()
    with modal_vllm.app.run():
        for k in range(RUNS):
            todo = [it for it in items if (it["key"], name, k) not in done]
            if not todo:
                continue
            outs = modal_vllm.judge_generate.remote(hf_model, [prompt_of(it) for it in todo], seed=k)
            write([{"key": it["key"], "judge": name, "run": k, "raw": o, "parsed": parse(o)} for it, o in zip(todo, outs)])
            print(name, "run", k, "done", len(todo), flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "items":
        build_items()
    elif cmd == "codex":
        run_codex(sys.argv[2])
    elif cmd == "claude":
        run_claude_live() if sys.argv[2] == "live" else run_claude(sys.argv[2])
    elif cmd == "gemini":
        run_gemini(sys.argv[2])
    elif cmd == "modal":
        run_modal(sys.argv[2], sys.argv[3])
