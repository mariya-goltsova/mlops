import json
import os
import sys
import time
from uuid import uuid4

import httpx
from dotenv import load_dotenv

load_dotenv()
url = os.getenv("AGENT_URL", "http://localhost:8000")


def health():
    failed = False
    for name, endpoint in [
        ("Nimbus", os.getenv("NIMBUS_URL", "http://localhost:8002") + "/health"),
        ("Agent", url + "/health"),
        ("LLM", url + "/health/llm"),
    ]:
        try:
            r = httpx.get(endpoint, headers={"X-Internal-Key": os.environ["NIMBUS_WRITE_KEY"]}, timeout=40)
            r.raise_for_status()
            print(name, r.json())
        except httpx.HTTPError as e:
            print(name, type(e).__name__)
            failed |= name != "LLM"
    return int(failed)


def chat():
    proposal = None
    token = os.environ["NIMBUS_TOKEN_ALICE"]
    with httpx.Client(base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=120) as client:
        while text := input("alice> ").strip():
            body = dict(idempotency_key=uuid4().hex)
            if text == "/confirm" and proposal:
                r = client.post("/confirm", json=dict(body, proposal_id=proposal))
                print(r.status_code, r.text)
                if r.is_success:
                    proposal = None
                continue
            with client.stream("POST", "/message", json=dict(body, session="cli", text=text)) as r:
                r.raise_for_status()
                streamed = False
                for line in r.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    event = json.loads(line[5:])
                    if event["type"] == "delta":
                        print(event["text"], end="", flush=True)
                        streamed = True
                    if event["type"] == "done":
                        print("" if streamed else event.get("answer", ""))
                        print(event["request_id"], event["status"])
                        proposal = event.get("proposal_id")
                        if proposal:
                            print(proposal, "/confirm")


if __name__ == "__main__":
    if sys.argv[1:] == ["ready"]:
        for _ in range(60):
            try:
                for host in (url, os.environ["RESTART_URL"]):
                    httpx.get(host + "/health", timeout=3).raise_for_status()
                sys.exit(0)
            except httpx.HTTPError:
                time.sleep(1)
        sys.exit("Agent startup failed. Check docker compose logs agent agent2")
    if sys.argv[1:] == ["health"]:
        sys.exit(health())
    chat()
