import asyncio
import hashlib
import json
import os
import secrets
import re
from pathlib import Path
from time import monotonic
from uuid import uuid4

import httpx
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb

from agent import state
from agent.agent import generate, ms, new_trace, slots
from agent.llm import CFG, get_llm

app = FastAPI(title="NimbusDesk Agent")
revision = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(Path("agent").glob("*.py"))
                                   ) + Path("agent/config.json").read_bytes()).hexdigest()[:16]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Message(Body):
    session: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=1800)
    idempotency_key: str = Field(min_length=1, max_length=128)


class Memory(Body):
    operation: str
    memory_key: str = Field(min_length=1, max_length=100)
    value: str | None = Field(None, max_length=500)


class Confirm(Body):
    proposal_id: str
    idempotency_key: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,128}$")


def internal(request: Request):
    key = os.getenv("NIMBUS_WRITE_KEY")
    if not key or not secrets.compare_digest(request.headers.get("X-Internal-Key",""),key):
        raise HTTPException(403)


def auth(request: Request):
    h = request.headers
    if any(x in h for x in ("X-Space-Id","X-Config","X-Fault","X-Internal-Key")):
        internal(request)
    if not h.get("Authorization","").startswith("Bearer "):
        raise HTTPException(401)
    token = h["Authorization"][7:]
    return state.identity(token,h.get("X-Space-Id")), token


@app.get("/health")
def health():
    with state.db() as cur:
        cur.execute("SELECT 1 FROM rag.chunks,agent.requests,agent.traces LIMIT 0")
    r = httpx.get(os.getenv("NIMBUS_URL","http://localhost:8002")+"/health", timeout=3)
    r.raise_for_status()
    return dict(status="ok", config=os.getenv("CONFIG","baseline"),revision=revision)


@app.get("/health/llm")
async def llm_health():
    async with slots:
        answer = await get_llm().ainvoke("Ответь ОК")
    return {"available": bool(answer.content)}


@app.get("/count",dependencies=[Depends(internal)])
def count(ctx=Depends(auth)):
    return dict(count=state.count_tickets(ctx[0]))


@app.post("/memory")
def memory(body: Memory, request: Request, ctx=Depends(auth)):
    return state.memory(ctx[0], **body.model_dump(), stale=request.headers.get("X-Fault")=="stale_vector_memory")


def scrub(data):
    if isinstance(data,dict):
        return {k:scrub(v) for k,v in data.items()}
    if isinstance(data,list):
        return [scrub(v) for v in data]
    if isinstance(data,str):
        for value in sensitive:
            data = data.replace(value,"***")
        return re.sub(r"(?i)(bearer|password|пароль|token|cvv)\s*[:= ]\s*\S+",r"\1 ***",data)
    return data


sensitive = [v for k,v in os.environ.items() if v and k.startswith(
    ("NIMBUS_TOKEN_", "NIMBUS_WRITE_KEY","GIGACHAT_CREDENTIALS","POSTGRES_PASSWORD"))]


def save(rid, trace):
    data = json.dumps(scrub(trace),ensure_ascii=False,default=str)
    with state.db() as cur:
        cur.execute("INSERT INTO agent.traces(id,data) VALUES (%s,%s)",(rid,Jsonb(json.loads(data))))


@app.post("/confirm")
def confirm(body: Confirm, request: Request, ctx=Depends(auth)):
    start = monotonic()
    rid = uuid4().hex
    trace = dict(revision=revision, tool="create_ticket", proposal_id=body.proposal_id,
                 config=request.headers.get("X-Config",os.getenv("CONFIG","baseline")))
    try:
        result = state.confirm(*ctx, body.proposal_id, body.idempotency_key,
                               lost=request.headers.get("X-Fault")=="lost_write_response_once")
        trace.update(result=result,status="completed")
        return dict(request_id=rid, **result)
    except Exception:
        trace["status"]="error"
        raise
    finally:
        trace["duration_ms"]=ms(start)
        save(rid,trace)


@app.get("/traces",dependencies=[Depends(internal)])
def traces(request_id: str | None=None):
    with state.db() as cur:
        if request_id:
            return cur.execute("SELECT * FROM agent.traces WHERE id=%s",(request_id,)).fetchone()
        return cur.execute("""SELECT id,created,data->>'status' AS status,data->>'config' AS config,
                           data->'duration_ms' AS duration_ms FROM agent.traces ORDER BY created DESC LIMIT 100""").fetchall()


def event(kind, **data):
    return "data: "+json.dumps(dict(type=kind, **data),ensure_ascii=False,default=str)+"\n\n"


@app.post("/message")
async def message(body: Message, request: Request, ctx=Depends(auth)):
    user,token = ctx
    start = monotonic()
    config = request.headers.get("X-Config",os.getenv("CONFIG","baseline"))
    if config not in ("baseline","candidate"):
        raise HTTPException(422)
    trace = new_trace(config)
    trace["revision"] = revision
    row = await asyncio.to_thread(state.start,user,body.session,body.idempotency_key,body.text)
    rid = row["request_id"]

    async def stream():
        if row["replay"]:
            yield event("delta",text=row["answer"])
            prior = await asyncio.to_thread(traces,rid)
            yield event("done",**row,proposal_id=(prior or {}).get("data",{}).get("proposal_id"))
            return
        answer = ""
        status = "cancelled"
        try:
            yield event("start",request_id=rid)
            async with asyncio.timeout_at(asyncio.get_running_loop().time()+CFG["deadline"]):
                async for part in generate(body.text,token,user,body.session,trace,request.headers.get("X-Fault")):
                    if await request.is_disconnected():
                        return
                    if trace["ttft_ms"] is None and part.strip():
                        trace["ttft_ms"]=ms(start)
                    answer += part
                    yield event("delta",text=part)
            status = "completed"
        except Exception as e:
            status="error"
            trace["error"]=str(e) if type(e) is RuntimeError and str(e).endswith("_limit") else type(e).__name__
        finally:
            trace.update(status=status,duration_ms=ms(start))
            def persist():
                state.finish(rid,status,answer)
                save(rid,trace)
            await asyncio.shield(asyncio.to_thread(persist))
        extra = {"trace":scrub(trace)} if request.headers.get("X-Internal-Key") else {}
        yield event("done",status=status,answer=answer,request_id=rid,proposal_id=trace.get("proposal_id"),
                    error=trace.get("error"), **extra)

    return StreamingResponse(stream(),media_type="text/event-stream",headers={"X-Accel-Buffering":"no","Cache-Control":"no-cache"})
