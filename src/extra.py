"""Secondary analyses: what retrying does to completeness; which non-GSM characters models emit."""
import json, os, sys, collections
sys.path.insert(0, os.path.dirname(__file__))
import analyze, check, sms

recs = analyze.load()


def retry_effect():
    out = {}
    by = collections.defaultdict(dict)
    for r in recs:
        if r["B"] == 160 and r["method"] in ("prompt", "retry") and r["model"] in analyze.MODEL_ORDER:
            by[(r["model"], r["adv"], r["lang"])][r["method"]] = r
    for mo in analyze.MODEL_ORDER:
        for l in analyze.LANGS:
            pairs = [v for (m, a, ll), v in by.items() if m == mo and ll == l and len(v) == 2]
            ret = [p for p in pairs if p["retry"].get("retries", 0) > 0]
            if not pairs:
                continue
            lost = sum(p["prompt"]["complete_full"] and not p["retry"]["complete_full"] for p in ret)
            out[(mo, l)] = {"retried": len(ret), "lost_bundle": lost,
                            "fixed_fit": sum(p["retry"]["fits"] for p in ret)}
    return out


def unicode_emitted():
    out = {}
    for mo in analyze.MODEL_ORDER:
        c = collections.Counter(); n = 0
        for r in recs:
            if r["model"] == mo and r["B"] == 160 and r["method"] == "prompt":
                n += 1
                nc = sms.non_gsm_chars(r["text"])
                c.update(nc["avoidable"] + nc["legitimate"] + nc["other"])
        if n:
            out[mo] = (n, dict(c.most_common(8)))
    return out


if __name__ == "__main__":
    re_ = retry_effect()
    for k, v in re_.items():
        print(k, v)
    for k, v in unicode_emitted().items():
        print(k, v)
    json.dump({f"{k[0]}|{k[1]}": v for k, v in re_.items()},
              open(os.path.join(analyze.RES, "..", "results", "retry_effect.json"), "w"), indent=1)
