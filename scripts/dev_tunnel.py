"""Run ScamSpar on this computer with a temporary public address, for testing.

  python scripts/dev_tunnel.py                        uses PHONE_NUMBER from .env, if there is one
  python scripts/dev_tunnel.py --number +15551234567  also points that Twilio number here

Needs cloudflared. The address is new every time, so once your keys and number are in .env this also
updates Twilio on each start. Press Ctrl+C to stop. Not for judging: calls fail if this computer sleeps.
"""
import argparse
import os
import queue
import re
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).parent.parent
ADDRESS = re.compile(r"https://([a-z0-9-]+\.trycloudflare\.com)")
NAME_SERVER = "kevin.ns.cloudflare.com"  # authoritative for trycloudflare.com
FOR_CALLS = ("ANTHROPIC_API_KEY", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN")


def settings() -> dict[str, str]:
    saved = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v}
    return {**saved, **os.environ}


def open_tunnel(port: int) -> tuple[subprocess.Popen, str]:
    tunnel = subprocess.Popen(
        ["cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    lines: queue.Queue[str] = queue.Queue()
    # Keep reading for the whole run, or cloudflared would stall once the pipe filled up.
    threading.Thread(target=lambda: [lines.put(x) for x in tunnel.stderr], daemon=True).start()
    seen, deadline = [], time.monotonic() + 40
    while time.monotonic() < deadline and (tunnel.poll() is None or not lines.empty()):
        try:
            seen.append(lines.get(timeout=0.5))
        except queue.Empty:
            continue
        if (found := ADDRESS.search(seen[-1])) and found[1] != "api.trycloudflare.com":
            return tunnel, found[1]
    tunnel.terminate()
    sys.exit("The tunnel didn't open.\n" + "".join(seen[-8:]))


def published(host: str, seconds: int) -> bool:
    """Wait until Cloudflare's own name server knows the address.

    It takes a while to appear. Looking it up the normal way too early makes public DNS remember
    that it doesn't exist, which would keep the page, and Twilio, away for several minutes.
    """
    name = b"".join(bytes([len(x)]) + x.encode() for x in host.split(".")) + b"\0"
    query = struct.pack(">6H", 1, 0, 1, 0, 0, 0) + name + struct.pack(">2H", 1, 1)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(3)
                s.sendto(query, (NAME_SERVER, 53))
                if struct.unpack(">6H", s.recv(512)[:12])[3]:  # number of answers
                    return True
        except OSError:
            pass
        time.sleep(1)
    return False


def answering(url: str, seconds: int) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                return r.status == 200
        except OSError:
            time.sleep(1)
    return False


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--number", help="a Twilio number you own, like +15551234567")
    p.add_argument("--port", type=int, default=8080)
    a = p.parse_args()
    if not shutil.which("cloudflared"):
        sys.exit("Install cloudflared first: https://developers.cloudflare.com/tunnel/downloads/")

    signal.signal(signal.SIGTERM, signal.default_int_handler)  # clean up however we are stopped
    env = settings()
    missing = [k for k in FOR_CALLS if not env.get(k)]
    number = a.number or env.get("PHONE_NUMBER")
    server = None
    tunnel, host = open_tunnel(a.port)
    try:
        here = {"PUBLIC_HOST": host, "CLIENT_IP_HEADER": "cf-connecting-ip"}
        if number and not missing:
            done = subprocess.run([sys.executable, ROOT / "scripts/setup_twilio.py", "--number", number],
                                  env={**env, **here})
            if done.returncode:
                return done.returncode
            env = settings()  # it may have just saved the browser-call keys
        env.update(here)
        # Without real keys the page still works, and random ones keep the signature checks switched on.
        for k in missing:
            env[k] = f"not-set-{secrets.token_hex(16)}"
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(a.port),
             "--no-access-log"], cwd=ROOT, env=env)
        if not answering(f"http://127.0.0.1:{a.port}/health", 20) or server.poll() is not None:
            print("ScamSpar didn't start. The reason should be above.")
            return 1
        print("Waiting for the public address, which can take a minute or two...", flush=True)
        reachable = published(host, 90) and answering(f"https://{host}/health", 20)
        print(f"\nPage:  https://{host}" + ("" if reachable else "   (not reachable yet; try it in a minute)"))
        if missing:
            print("Calls: off. Add to .env:", ", ".join(missing))
        elif number:
            print(f"Calls: ring {number}, or use the page")
        else:
            print("Calls: off. Run this again with --number and your Twilio number")
        print("Ctrl+C to stop\n", flush=True)
        while server.poll() is None and tunnel.poll() is None:
            time.sleep(1)
        print("The server stopped." if server.poll() is not None else "The tunnel closed.")
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for child in (server, tunnel):
            if child and child.poll() is None:
                child.terminate()
                try:
                    child.wait(10)
                except subprocess.TimeoutExpired:
                    child.kill()


if __name__ == "__main__":
    sys.exit(main())
