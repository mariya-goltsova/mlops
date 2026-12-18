"""No model, embedding, database or network calls."""
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessageChunk

from agent import agent, main, state, tools


class Fake:
    def __init__(self):
        self.steps = []
        self.calls = 0

    def bind_tools(self, tools):
        return self

    async def astream(self, messages):
        self.calls += 1
        for chunk in self.steps.pop(0):
            if isinstance(chunk, Exception):
                raise chunk
            if isinstance(chunk, float):
                await asyncio.sleep(chunk)
            elif isinstance(chunk, str):
                yield AIMessageChunk(content=chunk)
            else:
                yield chunk


@pytest.fixture
def model(monkeypatch):
    fake = Fake()
    monkeypatch.setattr(agent, "get_llm", lambda: fake)
    monkeypatch.setattr(state, "identity", lambda *a: dict(space_id="main", user_id="alice",
                                                          tenant_id="aurora", role="user"))
    monkeypatch.setattr(state, "start", lambda *a: dict(request_id="r", replay=False))
    monkeypatch.setattr(state, "finish", Mock())
    monkeypatch.setattr(state, "history", lambda *a: [])
    monkeypatch.setattr(state, "recall", lambda *a: [])
    monkeypatch.setattr(main, "save", Mock())
    monkeypatch.setattr(httpx, "get", Mock(side_effect=AssertionError("Unexpected network")))
    return fake


def send(text="hello"):
    with TestClient(main.app) as client:
        response = client.post("/message", headers={"Authorization": "Bearer fake"},
                               json=dict(session="s", idempotency_key="k", text=text))
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line.removeprefix("data: ")) for line in response.iter_lines() if line]
    assert events[0]["type"] == "start" and events[-1]["type"] == "done"
    assert "trace" not in events[-1]
    trace = main.save.call_args.args[1]
    if os.getenv("EXPORT_FAULTS")=="1":
        with Path("reports/simulated.jsonl").open("a",encoding="utf8") as f:
            print(json.dumps(dict(test=os.environ.get("PYTEST_CURRENT_TEST"),trace=trace,
                                  events=events),ensure_ascii=False),file=f)
    return events, trace


@pytest.mark.parametrize("code", [429, 503, None])
def test_recovery(model, code):
    failure = httpx.HTTPStatusError("busy", request=httpx.Request("POST","http://fake"),
                                    response=httpx.Response(code)) if code else httpx.ReadTimeout("timeout")
    model.steps = [[failure], [" ", "OK", "!"]]
    events, trace = send()
    assert [e["text"] for e in events[1:-1]] == ["OK","!"]
    assert trace["ttft_ms"] is not None
    assert [c["status"] for c in trace["llm"]] == ["error","completed"]
    assert trace["llm"][1]["retry"]
    state.finish.assert_called_once_with("r","completed","OK!")


def test_no_retry_after_partial(model):
    model.steps = [["first", httpx.ReadTimeout("timeout")]]
    events, trace = send()
    assert events[1]["text"] == "first"
    assert trace["status"] == "error" and model.calls == 1


def call(name="get_account", **args):
    return AIMessageChunk(content="", tool_calls=[dict(name=name,args=args,id="1")])


@pytest.mark.parametrize("invalid", [call("create_ticket"), call(tenant_id="borealis"),
                                      call("get_service_status", service_id="no")])
def test_bad_tool(model, invalid):
    model.steps = [[invalid]]
    events, trace = send()
    assert events[-1]["status"] == "error"
    assert trace["tools"][0]["error"] in ("ValueError","ValidationError")
    httpx.get.assert_not_called()


def test_repeated_tool_limit(model, monkeypatch):
    monkeypatch.setattr(tools,"retrieve",lambda *a: [{"text":"stub"}])
    model.steps = [[call("search_knowledge",query="q")]] * 4
    events, trace = send()
    assert events[-1]["error"] == "tool_limit"
    assert len(trace["tools"]) == agent.CFG["repeats"]


def test_backend_error(model, monkeypatch):
    monkeypatch.setattr(tools,"retrieve",Mock(side_effect=ConnectionError("offline")))
    assert send("Team")[1]["status"] == "error"
    httpx.get.side_effect = httpx.ReadTimeout("timeout")
    assert send("T100")[1]["status"] == "error"
    assert not model.calls


def test_deadline(model, monkeypatch):
    monkeypatch.setitem(main.CFG,"deadline",0.1)
    model.steps = [[2.0,"late"]]
    events, trace = send()
    assert len(events) == 2 and trace["status"] == "error"
    assert trace["ttft_ms"] is None


def test_disconnect(model):
    async def run():
        req = SimpleNamespace(headers={}, is_disconnected=AsyncMock(return_value=True))
        body = main.Message(session="s",text="hello",idempotency_key="k")
        response = await main.message(body,req,(state.identity("test"),"test"))
        return [s async for s in response.body_iterator]

    model.steps = [["a","b"]]
    assert len(asyncio.run(run())) == 1
    state.finish.assert_called_once_with("r","cancelled","")


def test_untrusted_headers(model):
    with TestClient(main.app) as client:
        assert client.post("/message", headers={"X-Space-Id":"other"}, json={}).status_code == 403
