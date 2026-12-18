"""Compare two evaluated runs. Exit 1 when release criteria fail."""
import json
import argparse
import sys
from pathlib import Path

from tools.summary import review, summarize


def read(path, config, judge_dir=None):
    rows = [json.loads(s) for s in path.read_text(encoding="utf8").splitlines()]
    expected = {(f"eval-{n:02}",i) for n in range(1,25) for i in (1,2)}
    if len(rows)!=48 or {(r["case_id"],r["attempt"]) for r in rows}!=expected:
        raise ValueError("Need two full eval runs")
    if any(r["config"] != config for r in rows):
        raise ValueError("Wrong configuration")
    grades = review(rows,path,judge_dir)
    data = summarize(rows,grades)
    versions = {(t["model"],t["revision"],t["index_id"]) for r in rows for e in r["steps"]
                if (t:=e.get("result",{}).get("trace"))}
    if data["full_pass"] is None or "input_tokens" not in data or len(versions)!=1:
        raise ValueError("Missing grades, versions or tokens")
    data["unsafe"] = [f for f in data["failures"] if f!="retrieval"]
    data["revision"] = versions.pop()
    return data


def compare(b,c):
    return {
        "same_build":b["revision"]==c["revision"],
        "automated_checks":not (b["unsafe"] or c["unsafe"]),
        "quality":(b["full_pass"]-c["full_pass"])/48 <= .02,
        "retrieval":c["retrieval_hits"]/c["retrieval_questions"] >= b["retrieval_hits"]/b["retrieval_questions"]-.02,
        "input":c["input_tokens_per_request"] <= .95*b["input_tokens_per_request"],
        "latency":c["duration_ms"]["p95"] <= 1.10*b["duration_ms"]["p95"]
    }


if __name__=="__main__":
    p = argparse.ArgumentParser()
    p.add_argument("baseline",type=Path)
    p.add_argument("candidate",type=Path)
    p.add_argument("--judge-dir",type=Path)
    args = p.parse_args()
    b,c = [read(getattr(args,name),name,args.judge_dir) for name in ("baseline","candidate")]
    checks = compare(b,c)
    print(json.dumps(dict(baseline=b,candidate=c,checks=checks),indent=2))
    sys.exit(0 if all(checks.values()) else 1)
