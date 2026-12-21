"""Local UI fixture. No real wallets, serial devices, Docker or external calls."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

import dashboard
from engine import Engine
import pairing
from station import demo_command, export


class Link:
    preset, firmware = 0, "fixture"

    def __init__(self, model):
        self.model, self.frames = model, []

    def ready(self):
        return True

    def send(self, text):
        self.frames.append(text)


class Wallet:
    def __init__(self, letter, ledger):
        self.letter, self.ledger, self.seq = letter, ledger, 0

    def balance(self):
        return 1000 + sum(n if addr[5] == self.letter else -n
                          for addr, n in self.ledger)

    def address(self):
        self.seq += 1
        return "tark1" + self.letter + "q" * self.seq + "s" * (125-self.seq)

    def check(self, address):
        if not address.startswith("tark1"):
            raise ValueError("Test address required")

    def send(self, address, n):
        self.ledger.append((address, n))
        return len(self.ledger)

    def sync(self):
        pass

    def movement(self, address, n, incoming):
        if (address[5] == self.letter) == incoming and (address, n) in self.ledger:
            return self.ledger.index((address, n)) + 1


def preview(root):
    ledger = []
    pair = {}
    for side, model, prefix in (("a", "Station A", "a"), ("b", "Station B", "c")):
        (root / side).mkdir()
        pair[side] = Engine(":memory:", Wallet(prefix, ledger), Link(model))

    def update():
        while any(e.radio.frames for e in pair.values()):
            for sender, receiver in (("a", "b"), ("b", "a")):
                frames = pair[sender].radio.frames
                if frames:
                    pair[receiver].receive(frames.pop(0))
        for side, e in pair.items():
            profile = "hybrid" if os.getenv("PREVIEW_PROGRESS") else "direct"
            with patch("station.REPORT", root / side / "status.json"), patch.dict(
                    os.environ, {"SIDE":side, "LINK_MODE":profile}):
                export(e, e.wallet.balance())
                if os.getenv("PREVIEW_PROGRESS"):
                    now = int(time.time())
                    report = dict(status="hybrid", at=now, tx_packets=36, rx_packets=31, retries=1,
                                  role="offline" if side == "a" else "gateway")
                    if side == "a":
                        report.update(stage="register", flight=dict(acked=7, total=11, retries=1, at=now))
                    (root / side / "link.json").write_text(json.dumps(report))

    def action(side, body):
        out = demo_command(pair[side], body)
        update()
        return {"result":out}

    if os.getenv("PREVIEW_PROGRESS"):
        pair["a"].chat("Can you hear me over the ridge?")
        update()
        pair["b"].chat("Loud and clear. Try sending 21 sats.")
        update()
        ref = pair["a"].start("send", 21)
        pair["b"].receive(pair["a"].radio.frames.pop())
        pair["b"].radio.frames.clear()
        pair["a"].change(ref, "sending", pair["b"].get(ref)["address"])
        update()
        for side, e in pair.items():
            e.db.execute("UPDATE messages SET at=at-60 WHERE direction=?",
                         ("tx" if side == "a" else "rx",))
            e.db.execute("UPDATE messages SET at=at-30 WHERE direction=?",
                         ("rx" if side == "a" else "tx",))

    class LocalViewer(dashboard.Viewer):
        def do_GET(self):
            update()
            super().do_GET()

    # Use a single-threaded HTTP server to keep both SQLite owners on this thread.
    from http.server import HTTPServer
    with ExitStack() as stack:
        read = dashboard.read_side
        stack.enter_context(patch.object(pairing, "CODE", root / "test-code"))
        stack.enter_context(patch.object(dashboard, "station_action", action))
        stack.enter_context(patch.object(dashboard, "read_side", lambda side: read(side, root)))
        stack.enter_context(patch.object(dashboard, "Path", lambda p: root / p.removeprefix("/reports/")))
        server = stack.enter_context(HTTPServer(("127.0.0.1", 18780), LocalViewer))
        print("Offline fixture at http://127.0.0.1:18780/ · test code", pairing.issue(), flush=True)
        server.serve_forever()


if __name__ == "__main__":
    with TemporaryDirectory() as path:
        preview(Path(path))
