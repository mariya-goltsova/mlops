import os
import secrets
from fastapi import Depends, HTTPException, Header
from fastapi.security import (HTTPBearer, HTTPAuthorizationCredentials)
from psycopg.rows import dict_row

from nimbus_service.database import get_connection

security = HTTPBearer(auto_error=False)


def get_identity(credentials = Depends(security), x_space_id: str | None = Header(None),
                 x_internal_key: str | None = Header(None)):
    if credentials is None:
        raise HTTPException(401, "Token required")

    if x_space_id:
        expected = os.getenv("NIMBUS_WRITE_KEY")
        if not expected or not secrets.compare_digest(x_internal_key or "", expected):
            raise HTTPException(403, "Forbidden space")
    return resolve_identity(credentials.credentials, x_space_id)


def resolve_identity(token, space=None):
    user_id = None

    for user in ("alice", "anton", "olga", "boris"):
        expected = os.getenv(f"NIMBUS_TOKEN_{user.upper()}")
        if expected and secrets.compare_digest(token, expected):
            user_id = user
            break

    if user_id is None:
        raise HTTPException(401, "Invalid token")

    space_id = space or os.getenv("NIMBUS_SPACE_ID", "main")

    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            identity = cur.execute("""
                SELECT space_id, user_id, tenant_id, role
                FROM nimbus.identities
                WHERE space_id = %s AND user_id = %s
            """, (space_id, user_id)).fetchone()

    if identity is None:
        raise HTTPException(401, "Unknown identity")

    return identity
