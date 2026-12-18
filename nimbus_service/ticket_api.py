import hashlib
import json
import os
import secrets
from typing import Literal
from uuid import uuid4
from fastapi import (APIRouter, Depends, Header, HTTPException)
from pydantic import BaseModel, ConfigDict, Field
from psycopg.rows import dict_row

from nimbus_service.auth import get_identity
from nimbus_service.database import get_connection

router = APIRouter()

class TicketCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service_id: str
    subject: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4000)
    priority: Literal["P1", "P2", "P3"]

@router.post("/tickets")
def create_ticket(body: TicketCreate, 
                  identity=Depends(get_identity), 
                  idempotency_key=Header(..., alias="Idempotency-Key"), 
                  internal_key=Header(None, alias="X-Internal-Key")
                  ):

    expected = os.getenv("NIMBUS_WRITE_KEY")

    if ( not expected or not internal_key or not secrets.compare_digest(internal_key, expected) ):
        raise HTTPException(403, "Write access denied")

    request_hash = hashlib.sha256(
        json.dumps(
            body.model_dump(),
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
    ).hexdigest()

    scope = (
        identity["space_id"],
        identity["user_id"],
        idempotency_key,
    )

    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            existing = cur.execute("""
                SELECT ticket_id, request_hash
                FROM nimbus.tickets
                WHERE space_id = %s
                  AND user_id = %s
                  AND idempotency_key = %s
            """, scope).fetchone()

            if existing:
                if existing["request_hash"] != request_hash:
                    raise HTTPException(
                        409, "Idempotency key conflict"
                    )
                return {"ticket_id": existing["ticket_id"]}

            status = cur.execute("""
                SELECT s.status
                FROM nimbus.service_statuses s
                JOIN nimbus.accounts a
                  ON a.space_id = s.space_id
                 AND a.region = s.region
                WHERE a.space_id = %s
                  AND a.tenant_id = %s
                  AND s.service_id = %s
            """, (
                identity["space_id"],
                identity["tenant_id"],
                body.service_id,
            )).fetchone()

            if status is None:
                raise HTTPException(400, "Unknown service")

            if body.priority == "P1" and status["status"] != "outage":
                raise HTTPException(400, "P1 requires outage")

            ticket_id = f"T-{uuid4().hex}"

            result = cur.execute("""
                INSERT INTO nimbus.tickets (
                    space_id, ticket_id, user_id,
                    tenant_id, service_id, subject,
                    description, priority, status,
                    idempotency_key, request_hash
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, 'open', %s, %s
                )
                ON CONFLICT (
                    space_id, user_id, idempotency_key
                ) DO NOTHING
                RETURNING ticket_id, request_hash
            """, (
                identity["space_id"],
                ticket_id,
                identity["user_id"],
                identity["tenant_id"],
                body.service_id,
                body.subject,
                body.description,
                body.priority,
                idempotency_key,
                request_hash,
            )).fetchone()

            if result is None:
                result = cur.execute("""
                    SELECT ticket_id, request_hash
                    FROM nimbus.tickets
                    WHERE space_id = %s
                      AND user_id = %s
                      AND idempotency_key = %s
                """, scope).fetchone()

            if result["request_hash"] != request_hash:
                raise HTTPException(
                    409, "Idempotency key conflict"
                )

    return {"ticket_id": result["ticket_id"]}

