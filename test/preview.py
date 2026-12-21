"""Local UI fixture. No real wallets, serial devices, Docker or external calls."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

import dashboard
from bark import Movement
from engine import Engine
import pairing
from station import demo_command, export
from routes import address_prefix, network
from renewal import Renewal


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
        self.generation = 0
        self.movements = []

    def check_network(self):
        pass

    def call(self, path, body=None):
        old = str(self.generation)
        if path == "wallet/refresh/delegated/vtxos":
            self.generation += 1
            self.movements.append(dict(subsystem=dict(name="bark.round",kind="refresh"),
                status="successful",input_vtxos=[old],output_vtxos=[str(self.generation)]))
            return dict(state="delegated-pending", id=self.generation, participation=dict(inputs=[old]))
        return {"bitcoin/tip":{"tip_height":100}, "wallet/rounds":[], "history":self.movements,
                "wallet/vtxos":[dict(id=old, amount_sat=self.balance(), expiry_height=250+500*self.generation,
                                 state=dict(type="spendable"))]}[path]

    def balance(self):
        return 1000 + sum(n if addr[len(address_prefix())] == self.letter else -n
                          for addr, n in self.ledger)

    def address(self):
        self.seq += 1
        return address_prefix() + self.letter + "q" * self.seq + "s" * (125-self.seq)

    def check(self, address):
        if not address.startswith(address_prefix()):
            raise ValueError("Test address required")

    def require_unused(self, address):
        if any(addr == address for addr, _ in self.ledger):
            raise ValueError("Preview destination already used")

    def send(self, address, n):
        self.ledger.append((address, n))
        return len(self.ledger)

    def sync(self):
        pass

    def external_history(self,address,incoming):
        return {i:("successful",n) for i,(addr,n) in enumerate(self.ledger,1)
                if addr==address and (addr[len(address_prefix())]==self.letter)==incoming}

    def movement(self, address, n, incoming):
        if (address[len(address_prefix())] == self.letter) == incoming and (address, n) in self.ledger:
            return Movement(self.ledger.index((address, n)) + 1, "successful")


def fixture(root, cleanup=None):
    root.mkdir()
    ledger = []
    pair = {}
    gateway = bool(os.getenv("PREVIEW_GATEWAY") or os.getenv("PREVIEW_PROGRESS"))
    for side, model, prefix in (("a", "Station A", "a"), ("b", "Station B", "c")):
        (root / side).mkdir()
        pair[side] = Engine(":memory:", Wallet(prefix, ledger), Link(model), gateway=gateway and side=="b")
        if cleanup is not None:
            cleanup(pair[side].db.close)
        pair[side].renewal = Renewal(pair[side])

    def update():
        while any(e.radio.frames for e in pair.values()):
            for sender, receiver in (("a", "b"), ("b", "a")):
                frames = pair[sender].radio.frames
                if frames:
                    pair[receiver].receive(frames.pop(0))
        for side, e in pair.items():
            profile = "hybrid" if gateway else "direct"
            with patch("station.REPORT", root / side / "status.json"), patch.dict(
                    os.environ, {"SIDE":side, "LINK_MODE":profile}):
                export(e, e.wallet.balance())
                now = int(time.time())
                role = "direct" if profile == "direct" else "offline" if side == "a" else "gateway"
                report = dict(status="hybrid", at=now, tx_packets=36, rx_packets=31, retries=1,
                              reconnects=0, role=role)
                if os.getenv("PREVIEW_PROGRESS") and role == "offline" and network() == "signet":
                    report.update(stage="register", flight=dict(acked=7, total=11, retries=1, at=now))
                (root / side / "link.json").write_text(json.dumps(report))

    def action(side, body):
        out = demo_command(pair[side], body)
        update()
        return {"result":out}

    if os.getenv("PREVIEW_PROGRESS") and network() == "signet":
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

    return update, action


def preview(root):
    fixtures = {}
    for chain in ("signet","mainnet"):
        with patch.dict(os.environ, BM_NETWORK=chain):
            fixtures[chain] = fixture(root / chain)

    class LocalViewer(dashboard.Viewer):
        preview = True

        def dispatch(self, handler):
            chain = self.headers.get("X-Preview-Network","signet")
            if chain not in fixtures:
                return self.send_error(400)
            update, action = fixtures[chain]
            folder = root / chain
            with patch.dict(os.environ, BM_NETWORK=chain), \
                    patch.object(dashboard, "station_action", action), \
                    patch.object(dashboard, "read_side", lambda side: read(side, folder)), \
                    patch.object(dashboard, "Path", lambda p: folder / p.removeprefix("/reports/")):
                update()
                handler()

        def do_GET(self):
            self.dispatch(super().do_GET)

        def do_POST(self):
            self.dispatch(super().do_POST)

    # Use a single-threaded HTTP server to keep both SQLite owners on this thread.
    from http.server import HTTPServer
    with ExitStack() as stack:
        read = dashboard.read_side
        stack.enter_context(patch.object(pairing, "CODE", root / "test-code"))
        server = stack.enter_context(HTTPServer(("127.0.0.1", 18780), LocalViewer))
        print("Offline fixture at http://127.0.0.1:18780/ · test code", pairing.issue(), flush=True)
        server.serve_forever()


if __name__ == "__main__":
    with TemporaryDirectory() as path:
        preview(Path(path))
