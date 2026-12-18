"""Summarize measured runs without modifying the raw attempts."""
import hashlib
import json
import re
from pathlib import Path

from tools.summary import review, summarize


def main():
    root = Path("reports")
    runs = {}
    total = 0
    for path in sorted(root.glob("*.jsonl")):
        if path.name.split("-")[0] not in ("dev","eval","load","extra","regression"):
            continue
        rows = [json.loads(s) for s in path.read_text(encoding="utf8").splitlines()]
        if not rows:
            continue
        grades = review(rows,path)
        measured = [r for r in rows if not r["warmup"]]
        if not measured:
            continue
        metrics = summarize(measured,grades)
        warm = [r for r in rows if r["warmup"]]
        if warm:
            metrics["warmup"] = summarize(warm,{})
        metrics["spaces"] = len({r["space"] for r in measured})
        metrics["writes"] = sum(len(r.get("new_tickets",[])) for r in measured)
        metrics["write_retries"] = sum(e.get("retries",0) for r in rows for e in r["steps"])
        messages = [e for r in measured for e in r["steps"] if e.get("result",{}).get("trace")]
        metrics["revisions"] = sorted({e["result"]["trace"]["revision"] for e in messages})
        calls = [c for e in messages for c in e["result"]["trace"]["llm"]]
        metrics["cache_read"] = sum(c.get("input_token_details",{}).get("cache_read",0) for c in calls)
        metrics["input_chars"] = sum(c.get("input_chars",0) for c in calls)
        marked = [e for e in messages if e["step"]["expected_sources"]]
        def cited(e, doc):
            answer = e["result"]["answer"]
            return any(d["document_id"]==doc and re.search(
                re.escape(doc)+r'[^\d\]\n]{0,18}'+str(d["version"])+r'\b', answer)
                for d in e["result"]["trace"]["chunks"])
        metrics["cited_with_version"] = sum(all(cited(e,doc) for doc in e["step"]["expected_sources"])
                                            for e in marked)
        if grades:
            metrics["score_sum"] = sum(grades.values())
            metrics["grade_changes"] = sorted({r["case_id"] for r in measured
                if len({grades.get(x["space"]) for x in measured if x["case_id"]==r["case_id"]})>1})
        metrics["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        for r in rows:
            for e in r["steps"]:
                trace = e.get("result",{}).get("trace",{})
                if trace.get("model")=="GigaChat-2-Pro":
                    total += sum(c.get("tokens") or 0 for c in trace["llm"])
        runs[path.name] = metrics
    report = dict(runs=runs,reported_pro_tokens=total,estimate_rub=total/2000)
    (root/"metrics.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print("Reported Pro tokens:",total,"estimated RUB:",total/2000)


if __name__=="__main__":
    main()
