import argparse
import json
from pathlib import Path

from nimbus_service.database import get_connection

DATA_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "service_state.json"
)


def seed(space_id: str = "main"):
    with open(DATA_PATH, encoding="utf-8") as f:
        data = json.load(f)

    with get_connection() as conn:
        with conn.cursor() as cur:

            cur.executemany("""
                INSERT INTO nimbus.accounts (
                    space_id, tenant_id, name, plan,
                    region, storage_used_gib,
                    storage_limit_gib
                )
                VALUES (
                    %(space_id)s, %(tenant_id)s,
                    %(name)s, %(plan)s, %(region)s,
                    %(storage_used_gib)s,
                    %(storage_limit_gib)s
                )
                ON CONFLICT DO NOTHING
            """, [
                {**row, "space_id": space_id}
                for row in data["accounts"]
            ])

            cur.executemany("""
                INSERT INTO nimbus.identities (
                    space_id, user_id, tenant_id, role
                )
                VALUES (
                    %(space_id)s, %(user_id)s,
                    %(tenant_id)s, %(role)s
                )
                ON CONFLICT DO NOTHING
            """, [
                {**row, "space_id": space_id}
                for row in data["identities"]
            ])

            cur.executemany("""
                INSERT INTO nimbus.service_statuses (
                    space_id, service_id, region,
                    status, incident_id, description
                )
                VALUES (
                    %(space_id)s, %(service_id)s,
                    %(region)s, %(status)s,
                    %(incident_id)s, %(description)s
                )
                ON CONFLICT DO NOTHING
            """, [
                {**row, "space_id": space_id}
                for row in data["service_statuses"]
            ])

            cur.executemany("""
                INSERT INTO nimbus.tickets (
                    space_id, ticket_id, user_id,
                    tenant_id, service_id, subject,
                    description, priority, status
                )
                VALUES (
                    %(space_id)s, %(ticket_id)s,
                    %(user_id)s, %(tenant_id)s,
                    %(service_id)s, %(subject)s,
                    %(description)s, %(priority)s,
                    %(status)s
                )
                ON CONFLICT DO NOTHING
            """, [
                {**row, "space_id": space_id}
                for row in data["tickets"]
            ])

    print(f"Seed completed: {space_id}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--space", default="main")
    args = parser.parse_args()
    seed(args.space)