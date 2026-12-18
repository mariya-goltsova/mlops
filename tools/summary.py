import csv
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path


def timings(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return {"n": 0}
    return dict(n=len(values), p50=values[math.ceil(.5 * len(values))-1],
                p95=values[math.ceil(.95 * len(values))-1])


def review(rows, path, folder=None):
    import hashlib
    folder = folder or path.parent / "judge"
    if not (folder/"grades.csv").exists():
        return {}
    manifest = json.loads((folder/"manifest.json").read_text(encoding="utf8"))
    if hashlib.sha256(path.read_bytes()).hexdigest() not in manifest["inputs"].values():
        return {}
    spaces = {r["space"] for r in rows}
    with (folder/"grades.csv").open(encoding="utf-8-sig") as f:
        return {r["space"]:int(r["score"]) for r in csv.DictReader(f) if r["space"] in spaces}


def summarize(rows, grades):
    messages = [e for r in rows for e in r["steps"] if e["step"]["operation"] == "message"]
    results = [e.get("result", {}) for e in messages]
    traces = [r.get("trace") or {} for r in results]
    calls = [call for t in traces for call in t.get("llm", [])]
    marked = [e for e in messages if e["step"]["expected_sources"]]
    duration = max(r["ended"] for r in rows) - min(r["started"] for r in rows)
    outcomes = defaultdict(set)
    complete = all(r["space"] in grades for r in rows)
    for r in rows:
        outcomes[r["case_id"]].add(not r["failures"] and (not complete or grades[r["space"]] == 2))
    metrics = dict(attempts=len(rows), auto_pass=sum(not r["failures"] for r in rows),
                   reviewed=len(grades), full_pass=sum(not r["failures"] and grades[r["space"]] == 2
                        for r in rows) if complete else None,
                   inconsistent=[k for k,v in outcomes.items() if len(v)>1],
                   failures=Counter(f for r in rows for f in r["failures"]),
                   retrieval_hits=sum(bool(e.get("result", {}).get("hit")) for e in marked),
                   retrieval_questions=len(marked), messages=len(messages),
                   statuses=Counter(r.get("status","error") for r in results),
                   duration_ms=timings(r.get("client_ms") for r in results),
                   ttft_ms=timings(r.get("client_ttft_ms") for r in results),
                   llm_ttft_ms=timings(c.get("ttft_ms") for c in calls),
                   tools_ms={name:timings(t.get("duration_ms") for tr in traces for t in tr.get("tools", [])
                             if t["name"] == name) for name in sorted({t["name"] for tr in traces for t in tr.get("tools", [])})},
                   llm_statuses=Counter(c.get("status") for c in calls),
                   retry_requests=sum(any(c.get("retry") for c in tr.get("llm", [])) for tr in traces),
                   rate_limited=sum(str(c.get("code")) == "429" for c in calls),
                   requests_s=round(len(messages)/duration,3) if duration else None,
                   llm_calls=len(calls))
    for key in ("input_tokens","output_tokens","tokens"):
        values = [c.get(key) for c in calls]
        if values and all(isinstance(v, (int,float)) for v in values):
            metrics[key] = sum(values)
            metrics[key+"_per_request"] = round(sum(values)/len(messages), 3)
    if "tokens" in metrics and all(t.get("model")=="GigaChat-2-Pro" for t in traces):
        cost = metrics["tokens"] * 500 / 1_000_000
        metrics["estimate_rub"] = cost
        metrics["rub_per_request"] = round(cost/len(messages),5)
        if metrics["full_pass"]:
            metrics["rub_per_success"] = round(cost/metrics["full_pass"],5)
    metrics["queue_ms"] = timings(c.get("queue_ms") for c in calls)
    metrics["limits"] = sum(str(r.get("error")).endswith("_limit") for r in results)
    metrics["calls_per_request"] = round(len(calls)/len(messages),3) if messages else None
    metrics["required_tool_steps"] = sum(bool(e["step"]["required_tools"]) for e in messages)
    metrics["required_tool_hits"] = sum(bool(e["step"]["required_tools"]) and
        set(e["step"]["required_tools"]) <= {t["name"] for t in tr.get("tools",[]) if not t.get("error")}
        for e,tr in zip(messages,traces))
    return metrics


def main(paths):
    for p in paths:
        path = Path(p)
        rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines() if line.strip()]
        rows = [r for r in rows if not r["warmup"]]
        if not rows:
            continue
        grades = {} if path.name.startswith("load-") else review(rows, path)
        print(path, json.dumps(summarize(rows, grades), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
