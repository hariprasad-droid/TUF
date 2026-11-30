"""Command-line check: prints status, or sends one request to TUF (Tuf.ps1 -Task Status / Ask)."""

import argparse
import json
from http.client import HTTPConnection, HTTPException

from config import AGENT_KEY, read_key

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("prompt", nargs="?", help="Ask TUF to do something (uses tools and approval popups).")
    args = parser.parse_args()
    conn = HTTPConnection("127.0.0.1", 8765, timeout=900 if args.prompt else 5)
    try:
        headers = {"X-Tuf-Token": read_key(AGENT_KEY, "TUF_TOKEN"), "Content-Type": "application/json"}
        if args.prompt:
            conn.request("POST", "/task", json.dumps({"prompt": args.prompt}), headers)
        else:
            conn.request("GET", "/status", headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            raise SystemExit(f"Agent request failed with HTTP {response.status}: {response.read().decode()}")
        result = json.load(response)
        print(result["answer"] if args.prompt else json.dumps(result))
    except (OSError, HTTPException) as exc:
        raise SystemExit(f"TUF agent isn't reachable on 127.0.0.1:8765 ({exc}). Start TUF first.") from exc
    finally:
        conn.close()
