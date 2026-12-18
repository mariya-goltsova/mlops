from fastapi import FastAPI, Depends, HTTPException
from psycopg.rows import dict_row

from nimbus_service.auth import get_identity
from nimbus_service.database import get_connection
from nimbus_service.ticket_api import router

app = FastAPI(title="NimbusDesk API")
app.include_router(router)

@app.get("/health")
def health():
    with get_connection() as conn:
        conn.execute("SELECT 1")

    return {"status": "ok"}

@app.get("/account")
def get_account(identity = Depends(get_identity)):
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            account = cur.execute("""
                SELECT tenant_id, name, plan, region,
                       storage_used_gib,
                       storage_limit_gib
                FROM nimbus.accounts
                WHERE space_id = %s
                  AND tenant_id = %s
            """, (
                identity["space_id"],
                identity["tenant_id"],
            )).fetchone()

    if account is None:
        raise HTTPException(404, "Account not found")
    return account

@app.get("/status/{service_id}")
def get_service_status(service_id, identity = Depends(get_identity)):
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            status = cur.execute("""
                SELECT s.service_id, s.region,
                       s.status, s.incident_id,
                       s.description
                FROM nimbus.service_statuses s
                JOIN nimbus.accounts a
                  ON s.space_id = a.space_id
                 AND s.region = a.region
                WHERE a.space_id = %s
                  AND a.tenant_id = %s
                  AND s.service_id = %s
            """, (identity["space_id"], identity["tenant_id"], service_id)
            ).fetchone()

    if status is None:
        raise HTTPException(404, "Service not found")

    return status

@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id, identity = Depends(get_identity)):
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            ticket = cur.execute("""
                SELECT ticket_id, user_id, tenant_id,
                       service_id, subject,
                       description, priority, status
                FROM nimbus.tickets
                WHERE space_id = %s
                  AND ticket_id = %s
                  AND tenant_id = %s
                  AND (
                    user_id = %s
                    OR %s = 'operator'
                  )
            """, (
                identity["space_id"],
                ticket_id,
                identity["tenant_id"],
                identity["user_id"],
                identity["role"],
            )).fetchone()

    if ticket is None:
        raise HTTPException(404, "Ticket not found")

    return ticket