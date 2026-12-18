"""Internal trace viewer. List recent requests or inspect one request."""
import argparse
import json
import os

import httpx
from dotenv import load_dotenv


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request_id", nargs="?")
    args = parser.parse_args()
    url = os.getenv("AGENT_URL", "http://localhost:8000")
    r = httpx.get(url + "/traces",
                  params={"request_id": args.request_id} if args.request_id else {},
                  headers={"X-Internal-Key": os.environ["NIMBUS_WRITE_KEY"]})
    r.raise_for_status()
    data = r.json()
    if not args.request_id:
        print(f"{'Request ID':36}  {'Created':19}  {'Config':10} {'Status':12} {'ms':>10}")
        for row in data:
            print(f"{row['id']:36}  {row['created'][:19]}  {row['config'] or '-':10} "
                  f"{row['status'] or '-':12} {str(row['duration_ms']):>10}")
        return
    if not data:
        raise SystemExit("No such request")
    print(data["id"], data["created"])
    for key, value in data["data"].items():
        if isinstance(value, (list, dict)):
            print(f"\n--- {key} ---")
            print(json.dumps(value, ensure_ascii=False, indent=2))
        else:
            print(key, json.dumps(value, ensure_ascii=False))


if __name__ == "__main__":
    main()
