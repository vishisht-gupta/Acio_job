"""Start everything on your computer: a mock TMS and the app, connected to each other.

    python scripts/run_local.py          a nervous TMS: 10 % errors, 20 % lost answers
    python scripts/run_local.py --demo   the same every time, for a demo or a recording: a fresh database, no random
                                         errors, and only the first write for parcel DLV100012 loses its answer.
                                         Scripted customers answer the first twelve chats. Wait for "Ready"

Then open http://127.0.0.1:8000/console. Stop with Ctrl+C. To use the real sandbox instead, put
TMS_BASE_URL and TMS_API_KEY in .env and run    uvicorn app.main:app --port 8000
"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

import seed_demo  # the script next to this one

ROOT = Path(__file__).resolve().parent.parent
URL = "http://127.0.0.1:8000"
CHATS = 12


def in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_until_up():
    for _ in range(60):
        try:
            return httpx.get(f"{URL}/healthz", timeout=2).raise_for_status()
        except httpx.HTTPError:
            time.sleep(0.5)
    raise SystemExit("The app did not start. The reason is in the lines above.")


def main():
    demo = "--demo" in sys.argv
    if in_use(8000) or in_use(9000):
        raise SystemExit("Port 8000 or 9000 is in use. Is an older run still open? Stop it with Ctrl+C and try again.")
    env = {**os.environ, "TMS_BASE_URL": "http://127.0.0.1:9000", "TMS_API_KEY": "sk_local", "EVAL_HOOKS_ENABLED": "true",
           "POLL_ENABLED": "true", "POLL_MAX_TOTAL": str(CHATS), "PUBLIC_BASE_URL": URL, "DAY_STARTS_AT": "0", "DAY_ENDS_AT": "24",
           "DATABASE_URL": f"sqlite:///./{'demo' if demo else 'local'}.db"}
    if demo:
        env.update(MOCK_ERROR_RATE="0", MOCK_LOST_RESPONSE_RATE="0", MOCK_LOSE_ANSWER_FOR="DLV100012")
        (ROOT / "demo.db").unlink(missing_ok=True)
    else:
        env.update(MOCK_ERROR_RATE="0.1", MOCK_LOST_RESPONSE_RATE="0.2")
    servers = [subprocess.Popen([sys.executable, "-m", "uvicorn", app, "--port", port, "--log-level", "warning"], cwd=ROOT, env=env)
               for app, port in (("mock_tms.app:app", "9000"), ("app.main:app", "8000"))]
    try:
        wait_until_up()
        if demo:
            print("Filling the console, this takes about two minutes ...", flush=True)
            seed_demo.fill(URL, expect=CHATS)
            time.sleep(60)  # the TMS counts calls per minute. Now all of them are free again
        print(f"\nReady.   {URL}/console   (ops@dellivery.test / rescue-demo-2026)\nStop with Ctrl+C", flush=True)
        servers[1].wait()
    except KeyboardInterrupt:
        pass
    finally:
        for s in servers:
            s.terminate()


if __name__ == "__main__":
    main()
