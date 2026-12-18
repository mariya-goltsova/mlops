"""Run inside the agent container before and after controlled restarts."""
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

import httpx

from agent import state
from nimbus_service.seed import seed
from tools.runner import message


def main():
    phase, run = sys.argv[1:]
    config = "candidate" if phase=="switch" else "baseline"
    file = Path(f"reports/rollout-{run}.jsonl")
    space = "rollout-"+run
    if phase=="start":
        if file.exists():
            sys.exit("Use a fresh run ID")
        seed(space)
    token = os.environ["NIMBUS_TOKEN_ALICE"]
    user = state.identity(token,space)
    headers = {"Authorization":"Bearer "+token,"X-Space-Id":space,
               "X-Internal-Key":os.environ["NIMBUS_WRITE_KEY"]}
    with httpx.Client(headers=headers,timeout=120,trust_env=False) as client:
        url = "http://localhost:8000"
        health = client.get(url+"/health").raise_for_status().json()
        assert health["config"]==config
        if phase=="start":
            client.post(url+"/memory",json=dict(operation="remember",memory_key="style",
                                                value="инструкции для Linux")).raise_for_status()
        n = {"start":0,"switch":1,"rollback":2}[phase]
        before = state.history(user,"demo")
        assert len(before)==2*n
        result = message(client,url,dict(session="demo",text="Подготовь обращение: поиск не находит файл."))
        assert result["status"]=="completed"
        trace = result["trace"]
        assert trace["config"]==config and trace["history"]==before
        assert trace["memory"][0]["value"]=="инструкции для Linux"
        row = dict(phase=phase,run=run,health=health,request_id=result["request_id"],
                   history_before=len(before),memory=trace["memory"],k=trace["k"],
                   history_after=len(state.history(user,"demo")),tickets=state.count_tickets(user))
        assert row["history_after"]==len(before)+2 and row["tickets"]==3
        with file.open("a",encoding="utf8") as out:
            print(json.dumps(row,ensure_ascii=False),file=out)
        print(row)


if __name__=="__main__":
    main()
