"""Local UI fixture. No real wallets, serial devices, Docker or external calls."""
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

import dashboard
import mailwatch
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


class PreviewWatch:
    protocol = 3

    def __init__(self):
        self.mailwatch = mailwatch.Receiver()

    def call(self, body, **kwargs):
        from meshlink import RESULT
        assert body == mailwatch.STOP
        return RESULT, b""


class Wallet:
    def __init__(self, letter, ledger, invoices=None):
        self.invoices = {} if invoices is None else invoices
        self.letter, self.ledger, self.seq = letter, ledger, 0
        self.generation = 0
        self.movements = []
        self.bitcoin = 1000
        self.offboard = 0

    def check_network(self):
        pass

    def call(self, path, body=None):
        if path=="wallet/balance":
            return dict(pending_offboard_sat=sum(-m["effective_balance_sat"] for m in self.movements
                if m["subsystem"]["name"]=="bark.offboard" and m["status"]=="pending"))
        if path=="onchain/addresses/next":
            return dict(address="tb1p"+self.letter+"q"*57)
        if path=="onchain/balance":
            return dict(total_sat=self.bitcoin, confirmed_sat=self.bitcoin, trusted_spendable_sat=self.bitcoin,
                        trusted_pending_sat=0, untrusted_pending_sat=0, immature_sat=0)
        if path=="onchain/transactions":
            return []
        if path=="wallet/parse-destination" and body["destination"].startswith("tb1"):
            return dict(options=[dict(kind="onchain", errors=[], requires_amount=True)])
        if path.startswith("fees/send-onchain?"):
            n=int(path.split("=")[-1])
            return dict(fee_sat=27,gross_amount_sat=n+27,net_amount_sat=n,vtxos_spent=["fixture"])
        if path=="fees/onchain":
            return dict(regular_sat_per_vb=1)
        if path=="wallet/send-onchain":
            n=body["amount_sat"]
            ident=len(self.movements)+1
            txid=f"{ident:064x}"
            self.offboard+=n+27
            self.movements.append(dict(id=ident,subsystem=dict(name="bark.offboard",kind="send_onchain"),
                status="pending",metadata=dict(offboard_txid=txid),received_on=[],exited_vtxos=[],
                input_vtxos=["fixture"],intended_balance_sat=-n,effective_balance_sat=-n-27,
                offchain_fee_sat=27,sent_to=[dict(amount_sat=n,
                    destination=dict(type="bitcoin",value=body["destination"]))]))
            return dict(offboard_txid=txid, movement_id=ident)
        if path=="onchain/send":
            self.bitcoin-=body["amount_sat"]+110
            return dict(txid="bb"*32)
        if path=="wallet/sync":
            for m in self.movements:
                if m["subsystem"]["name"]=="bark.offboard":
                    m["status"]="successful"
            return
        if path=="onchain/sync":
            return
        if path.startswith("fees/lightning/"):
            n = int(path.split("=")[1])
            fee = int(n>1)
            total = n+fee if "/pay?" in path else n
            return dict(gross_amount_sat=total,net_amount_sat=total-fee,fee_sat=fee,
                        vtxos_spent=[str(self.generation)] if "/pay?" in path else [])
        if path=="lightning/receives/invoice":
            n = body["amount_sat"]
            prefix = "lnbc" if network()=="mainnet" else "lntbs"
            # Deliberately invalid invoices work only in this temporary simulation.
            text = prefix+str(n*10)+"n1"+self.letter+"q"*120+"p"*(len(self.invoices)+1)
            key = hashlib.sha256(text.encode()).hexdigest()
            self.invoices[key] = dict(recipient=self,invoice=text,amount=n,payer=None,expiry=time.time()+900)
            return dict(invoice=text,payment_hash=key)
        if path in ("wallet/parse-destination","lightning/pay"):
            key = hashlib.sha256(body["destination"].encode()).hexdigest()
            item = self.invoices.get(key)
            if not item:
                raise ValueError("Use an invoice created by the other preview station")
            n = item["amount"]
            if path=="wallet/parse-destination":
                expires = datetime.fromtimestamp(item["expiry"],timezone.utc).isoformat()
                return dict(amount_sat=n,options=[dict(kind="lightning",errors=[],requires_amount=False,
                                                        payment_hash=key,expires_at=expires)])
            if item["payer"] or item["recipient"] is self:
                raise ValueError("Choose a new preview invoice")
            item["payer"] = self
            return dict(payment_hash=key)
        if path.startswith(("lightning/sends/","lightning/receives/")):
            key = path.split("/")[-1]
            item = self.invoices[key]
            if path.startswith("lightning/sends/"):
                state = "paid" if item["payer"] is self else "unknown"
            else:
                state = "settled" if item["payer"] else "awaiting-payment"
            return dict(payment_hash=key,state=state,amount_sat=item["amount"])
        old = str(self.generation)
        if path == "wallet/refresh/delegated/vtxos":
            self.generation += 1
            self.movements.append(dict(id=len(self.movements)+1,subsystem=dict(name="bark.round",kind="refresh"),
                status="successful",input_vtxos=[old],output_vtxos=[str(self.generation)]))
            return dict(state="delegated-pending", id=self.generation, participation=dict(inputs=[old]))
        return {"bitcoin/tip":{"tip_height":100}, "wallet/rounds":[], "history":self.movements,
                "wallet/vtxos":[dict(id=old, amount_sat=self.balance(), expiry_height=250+500*self.generation,
                                 state=dict(type="spendable"))]}[path]

    def balance(self):
        delta = sum((x["amount"]-int(x["amount"]>1) if x["recipient"] is self else
                     -x["amount"]-int(x["amount"]>1)) for x in self.invoices.values() if x["payer"])
        return 1000 - self.offboard + delta + sum(
            n * ((addr[len(address_prefix())] == self.letter) - (sender == self.letter))
            for sender, addr, n in self.ledger)

    def address(self):
        self.seq += 1
        return address_prefix() + self.letter + "q" * self.seq + "s" * (125-self.seq)

    def check(self, address):
        if not address.startswith(address_prefix()):
            raise ValueError("Test address required")

    def require_unused(self, address):
        if any(addr == address for _, addr, _ in self.ledger):
            raise ValueError("Preview destination already used")

    def prepare_send(self, address, n):
        self.check(address)
        return lambda: self.send(address, n)

    def send(self, address, n):
        self.ledger.append((self.letter, address, n))
        return len(self.ledger)

    def sync(self):
        pass

    def external_history(self,address,incoming):
        return {i:("successful",n) for i,(sender,addr,n) in enumerate(self.ledger,1)
                if addr==address and (addr[len(address_prefix())] if incoming else sender)==self.letter}

    def movement(self, address, n, incoming):
        for ident, (status, amount) in self.external_history(address, incoming).items():
            if amount == n:
                return Movement(ident, status)


def fixture(root, cleanup=None):
    root.mkdir()
    ledger = []
    pair, invoices = {}, {}
    gateway = bool(os.getenv("PREVIEW_GATEWAY") or os.getenv("PREVIEW_PROGRESS"))
    for side, model, prefix in (("a", "Station A", "a"), ("b", "Station B", "c")):
        (root / side).mkdir()
        pair[side] = Engine(":memory:", Wallet(prefix, ledger, invoices), Link(model), gateway=gateway and side=="b")
        if cleanup is not None:
            cleanup(pair[side].db.close)
        pair[side].renewal = Renewal(pair[side])

    if gateway:
        if os.getenv("PREVIEW_GATEWAY_FEE") == "1":
            pair["a"].gateway_fee_address = pair["b"].wallet.address()
        with patch.dict(os.environ, BM_MAILBOX_WATCH="persistent", BM_EGRESS="tor"):
            pair["a"].inbox = mailwatch.Inbox(pair["a"].db)
            pair["a"].radio.current = PreviewWatch()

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
