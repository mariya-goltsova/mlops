import os
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from agent import state
from nimbus_service.main import app
from nimbus_service.seed import seed


@pytest.fixture
def users(monkeypatch):
    space = "test-" + uuid4().hex
    seed(space)
    monkeypatch.setenv("NIMBUS_WRITE_KEY", "test-write")
    result = []
    for user in ("alice", "anton", "olga", "boris"):
        monkeypatch.setenv("NIMBUS_TOKEN_" + user.upper(), user)
        result.append(state.identity(user, space))
    return result


def test_history(users):
    a, b, *_ = users
    r = state.start(a, "s", "key", "question")
    with pytest.raises(HTTPException):
        state.start(a, "s", "next", "question")
    state.finish(r["request_id"], "completed", "ok")
    assert state.start(a, "s", "key", "question")["replay"]
    with pytest.raises(HTTPException):
        state.start(a, "s", "key", "changed")
    assert not state.history(b, "s")
    assert state.history(a, "s")[-1]["content"] == "ok"
    r = state.start(a, "s", "next", "q2")
    state.finish(r["request_id"], "cancelled", "partial")
    assert len(state.history(a, "s")) == 2


def test_memory(users, monkeypatch):
    a, b, *_ = users
    monkeypatch.setattr(state, "embed", lambda text: str([1.] * 384))
    original = state.memory(a, "remember", "os", "Linux")
    assert not state.recall(b, "os")
    assert state.recall(a, "os")[0]["value"] == "Linux"
    changed = state.memory(a, "update_memory", "os", "Windows")
    assert changed["memory_id"] == original["memory_id"]
    assert state.recall(a, "os") == [{"memory_key":"os","value":"Windows","version":2}]
    state.memory(a, "delete_memory", "os", stale=True)
    assert not state.recall(a, "os", stale=True)


def test_ticket(users, monkeypatch):
    a, b, operator, outsider = users
    client = TestClient(app)
    monkeypatch.setattr(httpx, "post", lambda url, **kw: client.post("/tickets",
        json=kw["json"], headers=kw["headers"]))
    body = dict(service_id="upload", subject="slow", description="slow", priority="P2")
    old = state.propose(a, "s", body)["proposal_id"]
    pid = state.propose(a, "s", dict(body, subject="edited"))["proposal_id"]
    with pytest.raises(HTTPException):
        state.confirm(a, "alice", old, "key")
    with pytest.raises(HTTPException):
        state.confirm(b, "anton", pid, "key")
    assert state.count_tickets(a) == 3
    result = state.confirm(a, "alice", pid, "key", lost=True)
    assert result["retries"] == 1
    tid = result["ticket_id"]
    assert state.confirm(a, "alice", pid, "key")["ticket_id"] == tid
    assert state.count_tickets(a) == 4
    for u, code in [(a,200),(b,404),(operator,200),(outsider,404)]:
        response = client.get("/tickets/" + tid, headers=state.headers(u["user_id"], u))
        assert response.status_code == code
