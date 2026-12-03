"""Offline vLLM batch generation on Modal for the open-weight baselines (no served endpoint).

Each call takes a list of prompts and returns completions; the local driver (batch_open.py)
sends one call per protocol round.
"""
import os
import modal

image = (
    modal.Image.from_registry("nvidia/cuda:12.8.1-devel-ubuntu22.04", add_python="3.12")
    .entrypoint([])
    .uv_pip_install("vllm", "huggingface_hub[hf_transfer]")
    .env({"HF_HUB_ENABLE_HF_TRANSFER": "1"})
)
hf_cache = modal.Volume.from_name("hf-cache", create_if_missing=True)

app = modal.App("sms-batch")


@app.function(image=image, gpu="L40S", timeout=60 * 60,
              volumes={"/root/.cache/huggingface": hf_cache},
              secrets=[modal.Secret.from_dict({"HF_TOKEN": os.environ.get("HF_TOKEN", "")})])
def generate(model_id: str, prompts: list[str], max_tokens: int = 400) -> list[str]:
    from vllm import LLM, SamplingParams
    llm = LLM(model=model_id, max_model_len=8192, gpu_memory_utilization=0.9,
              limit_mm_per_prompt={"image": 0, "video": 0})
    sp = SamplingParams(temperature=0.0, max_tokens=max_tokens)
    msgs = [[{"role": "user", "content": p}] for p in prompts]
    outs = llm.chat(msgs, sp, chat_template_kwargs={"enable_thinking": False})
    res = []
    for o in outs:
        t = o.outputs[0].text
        if "</think>" in t:
            t = t.split("</think>", 1)[1]
        res.append(t.strip())
    return res


@app.function(image=image, gpu="H100", timeout=60 * 60,
              volumes={"/root/.cache/huggingface": hf_cache},
              secrets=[modal.Secret.from_dict({"HF_TOKEN": os.environ.get("HF_TOKEN", "")})])
def judge_generate(model_id: str, prompts: list[str], seed: int = 0, max_tokens: int = 1500) -> list[str]:
    """Judge runs: sampled (temperature 0.7) with an explicit seed, so the 3 runs are distinct and reproducible."""
    from vllm import LLM, SamplingParams
    kw = {}
    if "Qwen3.5" in model_id or "gemma" in model_id.lower():  # vision-language checkpoints: text only
        kw["limit_mm_per_prompt"] = {"image": 0, "video": 0}
    llm = LLM(model=model_id, max_model_len=8192, gpu_memory_utilization=0.92, seed=seed, **kw)
    sp = SamplingParams(temperature=0.7, top_p=0.95, max_tokens=max_tokens, seed=seed)
    msgs = [[{"role": "user", "content": p}] for p in prompts]
    outs = llm.chat(msgs, sp, chat_template_kwargs={"enable_thinking": False})
    res = []
    for o in outs:
        t = o.outputs[0].text
        if "</think>" in t:
            t = t.split("</think>", 1)[1]
        res.append(t.strip())
    return res


@app.function(image=image, gpu="H100", timeout=60 * 60,
              volumes={"/root/.cache/huggingface": hf_cache},
              secrets=[modal.Secret.from_dict({"HF_TOKEN": os.environ.get("HF_TOKEN", "")})])
def generate_h100(model_id: str, prompts: list[str], max_tokens: int = 400, system: str = None) -> list[str]:
    """Same as generate(), on an H100; optional system prompt (used where a model card requires one)."""
    from vllm import LLM, SamplingParams
    llm = LLM(model=model_id, max_model_len=8192, gpu_memory_utilization=0.9,
              limit_mm_per_prompt={"image": 0, "video": 0})
    sp = SamplingParams(temperature=0.0, max_tokens=max_tokens)
    pre = [{"role": "system", "content": system}] if system else []
    msgs = [pre + [{"role": "user", "content": p}] for p in prompts]
    outs = llm.chat(msgs, sp, chat_template_kwargs={"enable_thinking": False})
    res = []
    for o in outs:
        t = o.outputs[0].text
        if "</think>" in t:
            t = t.split("</think>", 1)[1]
        res.append(t.strip())
    return res
