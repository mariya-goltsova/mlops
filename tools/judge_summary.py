"""Offline aggregation. Never alter original attempts or previous reviews."""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

from tools.judge import DIR, MODEL, PARAMS, PROMPT, inputs, parse, read, sha, source_paths
from tools.summary import summarize
from tools.gate import compare


def write_csv(path,rows):
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w = csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        for row in rows:
            w.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v)
                        for k,v in row.items()})


def pick(rows, original=False):
    pairs = {}
    for r in rows:
        pairs.setdefault((r["case_id"],r["attempt"]),[]).append(r)
    # Keep the submitted sample stable. Prefer disagreements in new runs.
    keys = list(pairs)
    if original:
        keys = [(f"eval-{n:02}",i) for n,i in [(23,1),(22,2),(2,1),(6,1),(8,1),(3,1)]]
    else:
        keys.sort(key=lambda key: (-abs(pairs[key][0]["score"]-pairs[key][1]["score"]), key))
    sample = []
    seen = set()
    for key in keys:
        if key[0] in seen:
            continue
        seen.add(key[0])
        pair = pairs[key]
        for r in pair:
            sample.append(dict(id=r["id"],messages=r["messages"],human_score="",human_reason="",
                               max_score=r["score"],max_reason=r["reason"],
                               paired_score=sum(x["score"] for x in pair)-r["score"]))
        if len(sample)==12:
            break
    return sample


def main(out):
    meta = json.loads((out/"manifest.json").read_text(encoding="utf8"))
    if (meta["params"]!=PARAMS or meta["prompt"]!=PROMPT or meta["knowledge"]!=sha(Path("data/knowledge.jsonl"))
        or any(digest!=sha(DIR/p) for p,digest in meta["inputs"].items())):
        raise ValueError("Protocol or inputs differ")
    raw = inputs(source_paths(out))
    calls = read(out/"calls.jsonl")
    grades = {}
    rows = []
    for c in calls:
        if "score" not in c:
            continue
        key = c["id"]
        row,payload = raw[key]
        if key in grades or c["space"]!=row["space"] or c["input"]!=json.loads(payload[1]["content"]):
            raise ValueError("Duplicate or mismatched input")
        verdict = parse(c["raw"])
        if (not c["model"].startswith(MODEL) or c["finish"]!="stop" or
            any(c[k]!=v for k,v in verdict.items())):
            raise ValueError("Invalid verdict")
        grades[key] = c["score"]
        rows.append(dict(id=key,config=row["config"],case_id=row["case_id"],attempt=row["attempt"],
                         space=row["space"],score=c["score"],reason=c["reason"],
                         auto_pass=not row["failures"],full_pass=not row["failures"] and c["score"]==2,
                         messages=json.dumps(c["input"]["messages"],ensure_ascii=False)))
    if grades.keys()!=raw.keys():
        raise ValueError(f"Expected 96 results, got {len(grades)}")
    metrics = {}
    for config in ("baseline","candidate"):
        selected = [r for r in rows if r["config"]==config]
        records = [raw[r["id"]][0] for r in selected]
        data = summarize(records,{raw[r["id"]][0]["space"]:r["score"] for r in selected})
        data.update(distribution=Counter(r["score"] for r in selected),
                    score_sum=sum(r["score"] for r in selected),
                    unsafe=[f for f in data["failures"] if f!="retrieval"],
                    revision=sorted({(t["model"],t["revision"],t["index_id"]) for row in records
                         for e in row["steps"] if (t:=e.get("result",{}).get("trace"))}))
        metrics[config]=data
    cost = {k:sum(c.get("usage",{}).get(k) or 0 for c in calls)
            for k in ("prompt_tokens","completion_tokens","precached_prompt_tokens","total_tokens")}
    cost.update(calls=len(calls),missing_usage=sum("usage" not in c for c in calls),
                models=Counter(c.get("model") for c in calls),
                estimated_rub=cost["total_tokens"]*meta["rub_per_million"]/1e6)
    pairs = [g for k,g in grades.items() if k.endswith("-baseline") and grades[k.replace("baseline","candidate")]!=g]
    groups = {}
    for key,score in grades.items():
        groups.setdefault(raw[key][1][1]["content"],[]).append((key,score))
    result = dict(judge_only=cost,agent_runs=metrics,paired_disagreements=len(pairs),
                  unique_inputs=len(groups),
                  conflicting_identical_inputs=[v for v in groups.values() if len({s for k,s in v})>1],
                  checks=compare(metrics["baseline"],metrics["candidate"]))
    write_csv(out/"grades.csv",rows)
    selection = pick(rows,original=out.resolve()==(DIR/"judge").resolve())
    if not (out/"human-check.csv").exists():
        write_csv(out/"human-check.csv",selection)
    with (out/"human-check.csv").open(encoding="utf-8-sig") as f:
        sample = list(csv.DictReader(f))
    valid = {r["id"] for r in selection}
    if len(sample)!=12 or {r["id"] for r in sample}!=valid:
        raise ValueError("Unexpected verification sample")
    verified = [r for r in sample if r["human_score"] in ("0","1","2") and r["human_reason"].strip()]
    differences = [r["id"] for r in verified if int(r["human_score"])!=grades[r["id"]]]
    result["human_review"] = dict(verified=len(verified),disagreements=differences)
    (out/"summary.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    print("Human review:",len(verified),"/ 12. Disagreements:",differences)
    print(cost,result["checks"])


if __name__=="__main__":
    main(Path(sys.argv[1]) if sys.argv[1:] else DIR/"judge")
