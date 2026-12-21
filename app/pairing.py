"""One-use code in the dashboard container's tmpfs. No credentials in links."""
import os
from pathlib import Path
import secrets
import threading
import time

CODE = Path("/tmp/pair-code")
lock = threading.Lock()
sessions = {}
last = {}


def issue():
    os.umask(0o077)
    pin = f"{secrets.randbelow(100_000_000):08}"
    tmp = CODE.with_suffix(".new")
    tmp.write_text(f"{pin} {int(time.time()) + 300} 5")
    tmp.replace(CODE)
    return pin


def redeem(pin):
    if not isinstance(pin, str) or not pin.isascii():
        return None
    with lock:
        if not CODE.exists():
            return None
        wanted, expiry, tries = CODE.read_text().split()
        if int(expiry) < time.time():
            CODE.unlink(missing_ok=True)
            return None
        if not secrets.compare_digest(pin, wanted):
            if int(tries) <= 1:
                CODE.unlink(missing_ok=True)
            else:
                CODE.write_text(f"{wanted} {expiry} {int(tries)-1}")
            return None
        CODE.unlink(missing_ok=True)
        token = secrets.token_urlsafe(32)
        sessions.clear()
        sessions[token] = time.monotonic() + 3600
        return token


def allowed(token, act=False):
    with lock:
        if sessions.get(token, 0) <= time.monotonic():
            return False
        if act:
            now = time.monotonic()
            if now - last.get("act", -10) < 2:
                raise ValueError("Please wait two seconds between radio actions")
            last["act"] = now
        return True


def end(token):
    with lock:
        sessions.pop(token, None)


if __name__ == "__main__":
    print("One-use demo code", issue(), "(valid five minutes)")
