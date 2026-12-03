"""Drive the baselines for a batch-backend model: run every job against the cache, collect the
prompts it is still missing, generate them in one Modal batch call, repeat until all jobs complete.
Rounds follow the protocol naturally (first attempts, then checker+retry rounds).

usage: python src/batch_open.py MODEL [B ...]
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import llm, baselines, modal_vllm

LANGS = ["en", "sw", "lg"]


def pending(model, advs, budgets, methods):
    need = {}
    for B in budgets:
        for a in advs:
            for l in LANGS:
                steps = []
                if "retry" in methods:
                    steps.append(lambda: baselines.run_retry(model, a, l, B))
                elif "prompt" in methods:
                    steps.append(lambda: baselines.run_prompt(model, a, l, B))
                if "crit1st" in methods:
                    steps.append(lambda: baselines.run_prompt(model, a, l, B, order=True))
                for st in steps:
                    try:
                        st()
                    except llm.Missing as m:
                        need[m.prompt] = m.tag
    return need


def main():
    model = sys.argv[1]
    budgets = [int(b) for b in sys.argv[2:]] or [160]
    methods = os.environ.get("METHODS", "prompt,retry,crit1st").split(",")
    advs = json.load(open(os.path.join(llm.ROOT, "data", "advisories.json")))
    mid = llm.MODELS[model][1]
    with modal_vllm.app.run():
        rnd = 0
        while True:
            need = pending(model, advs, budgets, methods)
            print(f"round {rnd}: {len(need)} prompts", flush=True)
            if not need:
                break
            prompts = list(need)
            gen = modal_vllm.generate_h100 if os.environ.get("GPU") == "H100" else modal_vllm.generate
            sysp = llm.SYSTEM_PROMPTS.get(model)
            outs = gen.remote(mid, prompts, system=sysp) if sysp else gen.remote(mid, prompts)
            for p, o in zip(prompts, outs):
                llm.put(model, p, o, need[p])
            rnd += 1


if __name__ == "__main__":
    main()
