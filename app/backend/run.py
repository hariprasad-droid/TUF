"""Starts the TUF agent on 127.0.0.1:8765. Tuf.ps1 runs this in a hidden window."""

import os
import sys

from config import DATA, initialize


def main() -> None:
    initialize()
    if "--console" not in sys.argv or sys.stdout is None:
        log_path = DATA / "agent.log"
        if log_path.exists() and log_path.stat().st_size > 5 * 2**20:
            log_path.replace(DATA / "agent.old.log")
        log = open(log_path, "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    (DATA / "agent.pid").write_text(str(os.getpid()), encoding="ascii")

    import uvicorn

    from agent import app

    uvicorn.run(app, host="127.0.0.1", port=8765, workers=1, proxy_headers=False, access_log=False, log_level="info")


if __name__ == "__main__":
    main()
