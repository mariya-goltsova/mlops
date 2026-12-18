import os
from uuid import uuid4
from contextlib import contextmanager

import httpx
from fastapi import HTTPException
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from nimbus_service.database import get_connection
from nimbus_service.auth import resolve_identity as identity
from nimbus_service.ticket_api import TicketCreate


def headers(token, identity):
    result = {"Authorization": f"Bearer {token}"}
    if identity["space_id"] != os.getenv("NIMBUS_SPACE_ID", "main"):
        result.update({"X-Space-Id": identity["space_id"],
                       "X-Internal-Key": os.environ["NIMBUS_WRITE_KEY"]})
    return result


def owner(user):
    return user["space_id"], user["user_id"]


@contextmanager
def db():
    try:
        with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            yield cur
    except UniqueViolation:
        raise HTTPException(409, "Conflicting operation")


def count_tickets(identity):
    with db() as cur:
        return cur.execute("SELECT count(*) FROM nimbus.tickets WHERE space_id=%s",
                           (identity["space_id"],)).fetchone()["count"]


def start(identity, session, key, text):
    scope = (*owner(identity), session)
    with db() as cur:
        cur.execute("""
            UPDATE agent.requests SET status='error'
            WHERE space_id=%s AND user_id=%s AND session=%s
            AND status='running' AND started < now()-interval '10 minutes'
        """, scope)
        row = cur.execute("""
            INSERT INTO agent.requests(space_id,user_id,session,idem,question,request_id)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
            RETURNING request_id,status,answer,false AS replay
        """, (*scope, key, text, uuid4().hex)).fetchone()
        if row:
            return row
        row = cur.execute("""
            SELECT request_id,status,answer,true AS replay FROM agent.requests
            WHERE space_id=%s AND user_id=%s AND session=%s AND idem=%s
              AND question=%s AND status='completed'
        """, (*scope, key, text)).fetchone()
        if not row:
            raise HTTPException(409, "Session busy or request key conflict")
        return row


def finish(request_id, status, answer=""):
    with db() as cur:
        cur.execute("""
            UPDATE agent.requests SET status=%s, answer=%s
            WHERE request_id=%s AND status='running'
        """, (status, answer if status == "completed" else "", request_id))


def history(identity, session, limit=8):
    # Never replay an answer that might have quoted a replaced memory.
    with db() as cur:
        rows = cur.execute("""
            SELECT question,answer FROM agent.requests r
            WHERE space_id=%s AND user_id=%s AND session=%s AND status='completed'
            AND NOT EXISTS (
                SELECT 1 FROM agent.memories m
                WHERE m.space_id=r.space_id AND m.user_id=r.user_id
                  AND m.version>1 AND m.updated>=r.started
            )
            ORDER BY started DESC LIMIT %s
        """, (*owner(identity), session, limit)).fetchall()
        return [{"role": role, "content": row[field]} for row in reversed(rows)
                for role, field in (("user", "question"), ("assistant", "answer"))]


def embed(text):
    from agent.rag import get_model
    return str(next(iter(get_model().embed([text]))).tolist())


def memory(identity, operation, memory_key, value=None, stale=False):
    scope = (*owner(identity), memory_key)
    deleting = operation == "delete_memory"
    if operation not in ("remember", "update_memory", "delete_memory") or not memory_key:
        raise HTTPException(422, "Invalid memory operation")
    if not deleting and not value:
        raise HTTPException(422, "Value required")
    vector = None if deleting else embed(f"{memory_key}: {value}")
    with db() as cur:
        if operation == "remember":
            row = cur.execute("""
                INSERT INTO agent.memories(space_id,user_id,memory_key,value,memory_id)
                VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT(space_id,user_id,memory_key) DO UPDATE SET
                  value=excluded.value, deleted=false, updated=now(),
                  version=agent.memories.version+1
                RETURNING memory_id,version,deleted
            """, (*scope, value, uuid4().hex)).fetchone()
        else:
            row = cur.execute("""
                UPDATE agent.memories SET value=%s,deleted=%s,updated=now(),version=version+1
                WHERE space_id=%s AND user_id=%s AND memory_key=%s AND NOT deleted
                RETURNING memory_id,version,deleted
            """, (None if deleting else value, deleting, *scope)).fetchone()
            if not row:
                raise HTTPException(404, "Memory not found")
        if deleting:
            if not stale:
                cur.execute("DELETE FROM agent.vectors WHERE memory_id=%s", (row["memory_id"],))
        else:
            cur.execute("""
                INSERT INTO agent.vectors VALUES (%s,%s,%s::vector)
                ON CONFLICT(memory_id) DO UPDATE SET
                version=excluded.version, embedding=excluded.embedding
            """, (row["memory_id"], row["version"], vector))
        return row


def recall(identity, query, k=3, stale=False):
    with db() as cur:
        if not stale and not cur.execute("""
            SELECT 1 FROM agent.memories WHERE space_id=%s AND user_id=%s AND NOT deleted LIMIT 1
        """, owner(identity)).fetchone():
            return []
        return cur.execute("""
            WITH candidates AS (
                SELECT v.memory_id,v.version,v.embedding <=> %s::vector AS distance
                FROM agent.vectors v JOIN agent.memories m USING(memory_id)
                WHERE m.space_id=%s AND m.user_id=%s
            )
            SELECT m.memory_key,m.value,m.version FROM candidates c
            JOIN agent.memories m USING(memory_id,version)
            WHERE NOT m.deleted ORDER BY c.distance LIMIT %s
        """, (embed(query), *owner(identity), k)).fetchall()


def rebuild_memory():
    with db() as cur:
        cur.execute("LOCK TABLE agent.memories IN SHARE MODE")
        cur.execute("DELETE FROM agent.vectors")
        rows = cur.execute("SELECT * FROM agent.memories WHERE NOT deleted").fetchall()
        for row in rows:
            vector = embed(f"{row['memory_key']}: {row['value']}")
            cur.execute("INSERT INTO agent.vectors VALUES (%s,%s,%s::vector)",
                        (row["memory_id"], row["version"], vector))
        return len(rows)


def revoke(cur, identity, session):
    cur.execute("""
        UPDATE agent.proposals SET status='obsolete'
        WHERE space_id=%s AND user_id=%s AND session=%s AND status='pending'
    """, (*owner(identity), session))


def invalidate(identity, session):
    with db() as cur:
        revoke(cur, identity, session)


def propose(identity, session, body):
    body = TicketCreate.model_validate(body).model_dump()
    proposal_id = uuid4().hex
    with db() as cur:
        revoke(cur, identity, session)
        cur.execute("""
            INSERT INTO agent.proposals(space_id,user_id,session,proposal_id,body)
            VALUES (%s,%s,%s,%s,%s)
        """, (*owner(identity), session, proposal_id, Jsonb(body)))
    return {"proposal_id": proposal_id, **body}


def confirm(identity, token, proposal_id, key, lost=False):
    if not key or not key.strip():
        raise HTTPException(422, "Confirmation key required")
    with db() as cur:
        row = cur.execute("""
            SELECT * FROM agent.proposals WHERE space_id=%s AND user_id=%s AND proposal_id=%s
            FOR UPDATE
        """, (*owner(identity), proposal_id)).fetchone()
        if not row:
            raise HTTPException(404, "Proposal not found")
        if row["status"] == "obsolete" or row["idem"] not in (None, key):
            raise HTTPException(409, "Stale proposal or key conflict")
        if row["ticket_id"]:
            return {"ticket_id": row["ticket_id"]}
        cur.execute("""
            UPDATE agent.proposals SET status='confirmed',idem=%s WHERE proposal_id=%s
        """, (key, proposal_id))

    # Commit confirmation first. A retry after a crash always uses the same key.
    url = os.getenv("NIMBUS_URL", "http://localhost:8002").rstrip("/")
    auth = headers(token, identity)
    auth.update({"X-Internal-Key": os.environ["NIMBUS_WRITE_KEY"], "Idempotency-Key": key})
    for attempt in range(2):
        try:
            response = httpx.post(url + "/tickets", json=row["body"], headers=auth, timeout=8)
            if response.status_code < 500:
                if response.status_code >= 400:
                    raise HTTPException(response.status_code, "Ticket creation rejected")
                if lost and not attempt:
                    raise httpx.ReadError("Simulated response loss after commit")
                ticket_id = response.json()["ticket_id"]
                break
        except httpx.TransportError:
            pass
    else:
        raise HTTPException(503, "Repeat confirmation with the same key")
    with db() as cur:
        cur.execute("UPDATE agent.proposals SET ticket_id=%s,status='created' WHERE proposal_id=%s",
                    (ticket_id, proposal_id))
    return {"ticket_id": ticket_id, "retries": attempt}
