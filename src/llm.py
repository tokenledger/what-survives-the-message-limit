"""Model backends with an on-disk cache.

GPT models run through the Codex CLI (`codex exec`) in a read-only sandbox with an empty working
directory, so the agent cannot touch the project. Open models run locally through Ollama.
"""
import hashlib, json, os, subprocess, tempfile, threading, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "cache", "llm.jsonl")
os.makedirs(os.path.dirname(CACHE), exist_ok=True)
_lock = threading.Lock()
_mem = None

MODELS = {
    "gpt-5.5":      ("codex", "gpt-5.5"),
    "gpt-5.6-luna": ("codex", "gpt-5.6-luna"),
    "gpt-6-luna":   ("codex", "gpt-6-luna"),
    "gpt-6-sol":    ("codex", "gpt-6-sol"),
    "gpt-6.1-sol":  ("codex", "gpt-6.1-sol"),
    "gpt-6-astra":  ("codex", "gpt-6-astra"),
    "qwen3.5-4b":   ("batch", "Qwen/Qwen3.5-4B"),
    "gemma3-4b":    ("batch", "google/gemma-3-4b-it"),
    "sunflower-9b": ("batch", "Sunbird/Sunflower-Qwen3.5-9B"),
    "qwen3.5-9b":   ("batch", "Qwen/Qwen3.5-9B"),
    "gemma4-e2b":   ("batch", "google/gemma-4-E2B-it"),
    "sunflower-gemma4-e2b": ("batch", "Sunbird/Sunflower-Gemma4-E2B"),
    # same checkpoint with the system prompt its model card specifies
    "sunflower-gemma4-e2b-sys": ("batch", "Sunbird/Sunflower-Gemma4-E2B"),
}

SYSTEM_PROMPTS = {
    "sunflower-gemma4-e2b-sys": "You are Sunflower, a helpful assistant made by Sunbird AI who knows many African languages.",
}

CODEX_PREAMBLE = ("You are being used as a plain text-generation model. Do not run any commands, "
                  "do not read or write files, do not use tools. Answer directly in your final "
                  "message with only the requested output.\n\n")


_load_lock = threading.Lock()


def _load():
    global _mem
    with _load_lock:
        if _mem is None:
            m = {}
            if os.path.exists(CACHE):
                for line in open(CACHE):
                    try:
                        r = json.loads(line)
                        m[r["k"]] = r["out"]
                    except Exception:
                        pass
            _mem = m
    return _mem


def _key(model, prompt, tag):
    return hashlib.sha256(json.dumps([model, prompt, tag]).encode()).hexdigest()


def _codex(model, prompt, effort="low", timeout=300):
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "out.txt")
        cmd = ["codex", "exec", "-m", model, "-s", "read-only", "--skip-git-repo-check",
               "--ephemeral", "--ignore-user-config", "-C", d,
               "-c", f'model_reasoning_effort="{effort}"', "-o", out, "-"]
        for attempt in range(3):
            try:
                p = subprocess.run(cmd, input=CODEX_PREAMBLE + prompt, capture_output=True,
                                   text=True, timeout=timeout)
            except subprocess.TimeoutExpired:
                continue
            if os.path.exists(out):
                txt = open(out).read().strip()
                if txt:
                    return txt
            time.sleep(5 * (attempt + 1))
        raise RuntimeError("codex failed after retries")


def _ollama(model, prompt, temperature=0.0, num_predict=400):
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False,
            "options": {"temperature": temperature, "num_predict": num_predict, "num_ctx": 4096}}
    if model.startswith("qwen3"):
        body["think"] = False
    req = urllib.request.Request("http://localhost:11434/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                msg = json.loads(r.read())["message"]["content"]
            # some chat templates still emit an empty or filled think block
            if "</think>" in msg:
                msg = msg.split("</think>", 1)[1]
            return msg.strip()
        except Exception as e:
            err = e
            time.sleep(5)
    raise RuntimeError(f"ollama failed: {err}")


class Missing(Exception):
    """Raised for batch-backend models when a prompt is not cached yet; carries the prompt."""
    def __init__(self, prompt, tag):
        super().__init__("not cached")
        self.prompt, self.tag = prompt, tag


def put(name, prompt, out, tag=""):
    k = _key(name, prompt, tag)
    mem = _load()
    with _lock:
        mem[k] = out
        with open(CACHE, "a") as f:
            f.write(json.dumps({"k": k, "model": name, "tag": tag, "prompt": prompt, "out": out},
                               ensure_ascii=False) + "\n")


def call(name, prompt, tag=""):
    """Cached completion. `tag` separates otherwise-identical prompts (e.g. sample index)."""
    k = _key(name, prompt, tag)
    mem = _load()
    if k in mem:
        return mem[k]
    backend, mid = MODELS[name]
    if backend == "batch":
        raise Missing(prompt, tag)
    out = _codex(mid, prompt) if backend == "codex" else _ollama(mid, prompt)
    with _lock:
        mem[k] = out
        with open(CACHE, "a") as f:
            f.write(json.dumps({"k": k, "model": name, "tag": tag, "prompt": prompt, "out": out},
                               ensure_ascii=False) + "\n")
    return out


if __name__ == "__main__":
    import sys
    t = time.time()
    print(call(sys.argv[1], sys.argv[2]))
    print(f"[{time.time()-t:.1f}s]")
