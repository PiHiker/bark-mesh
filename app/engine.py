"""Single-writer state machine. Only the station loop calls these methods."""
import json
import secrets
import sqlite3
import time
from lightning import Lightning
from onchain import Onchain
from protocol import START, NAMES, chat_frame, frame, parse, proof
from bark import external_destination
from routes import address_prefix, network, wire_prefix


class Engine:
    def __init__(self, path, wallet, radio, clock=time.time, *, gateway=False):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS payments (
                id TEXT PRIMARY KEY, kind TEXT, role TEXT, sats INTEGER, expires INTEGER,
                address TEXT, state TEXT, movement INTEGER, updated INTEGER);
            CREATE UNIQUE INDEX IF NOT EXISTS destinations ON payments(address)
                WHERE address != '';
            CREATE TABLE IF NOT EXISTS payment_timing (id TEXT PRIMARY KEY, started INTEGER);
            CREATE TABLE IF NOT EXISTS peer_preflight (id TEXT PRIMARY KEY);
            CREATE TRIGGER IF NOT EXISTS time_submission AFTER UPDATE OF state ON payments
                WHEN NEW.state='sending' AND NEW.role='pay'
                BEGIN
                    INSERT OR IGNORE INTO payment_timing VALUES (NEW.id,NEW.updated);
                END;
            CREATE TABLE IF NOT EXISTS request_notices (id TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS external_ark (
                id TEXT PRIMARY KEY, role TEXT, address TEXT, sats INTEGER, state TEXT,
                prior TEXT, movement INTEGER, updated INTEGER, UNIQUE(role,movement));
            CREATE TABLE IF NOT EXISTS inbox_poll (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), due INTEGER NOT NULL);
            CREATE TRIGGER IF NOT EXISTS queue_request_notice AFTER UPDATE OF state ON payments
                WHEN NEW.kind='request' AND NEW.role='pay' AND NEW.state='sent' AND OLD.state!='sent'
                BEGIN
                    INSERT OR IGNORE INTO request_notices VALUES (NEW.id);
                END;
            CREATE TABLE IF NOT EXISTS log (
                at INTEGER, direction TEXT, event TEXT, ref TEXT, bytes INTEGER,
                rssi REAL, snr REAL);
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY, at INTEGER, direction TEXT, body TEXT);
        """)
        self.db.execute("UPDATE payments SET state='uncertain' WHERE state='sending'")
        self.db.execute("UPDATE external_ark SET state='uncertain' WHERE state='sending'")
        self.lightning = Lightning(self)
        self.onchain = Onchain(self)
        self.external_review = None
        self.wallet, self.radio, self.clock = wallet, radio, clock
        self.publish = None
        self.gateway = gateway
        self.relay_only = False
        self.gateway_fee_address = ""
        self.recovering = set()
        self.challenge = None
        self.last_reply = 0

    def now(self):
        return int(self.clock())

    def publish_sending(self):
        # Publish the committed debit intent before Bark can block on radio.
        # An unavailable display must never trigger a repeat wallet call.
        if self.publish is not None:
            try:
                self.publish()
            except Exception as exc:
                print("Report unavailable",type(exc).__name__)

    def record(self, event, ident="", direction="lab", size=0, rssi=None, snr=None):
        self.db.execute("INSERT INTO log VALUES (?,?,?,?,?,?,?)",
                        (self.now(), direction, event, ident[:8], size, rssi, snr))
        self.db.execute("DELETE FROM log WHERE rowid <= (SELECT max(rowid)-500 FROM log)")

    def get(self, ident):
        return self.db.execute("SELECT * FROM payments WHERE id=?", (ident,)).fetchone()

    def add(self, ident, kind, role, amount, expires, address, state):
        self.db.execute("""INSERT INTO payments
            (id,kind,role,sats,expires,address,state,movement,updated) VALUES (?,?,?,?,?,?,?,NULL,?)""",
                        (ident, kind, role, amount, expires, address, state, self.now()))

    def change(self, ident, state, address=None, movement=None):
        self.db.execute("""UPDATE payments SET state=?,address=coalesce(?,address),
                           movement=coalesce(?,movement),updated=? WHERE id=?""",
                        (state, address, movement, self.now(), ident))

    def transmit(self, text):
        op, ident, *_ = parse(text)
        self.radio.send(text)
        self.record(NAMES[op], "" if op in "QP" else ident, "tx", len(text))

    def available(self):
        self.check_spending()
        reserved = self.db.execute("""SELECT coalesce(sum(sats),0) FROM payments
            WHERE role='pay' AND ((state='offered' AND expires>?)
            OR state IN ('sending','submitted','uncertain'))""", (self.now(),)).fetchone()[0]
        return self.wallet.balance() - reserved

    def check_spending(self):
        if self.external_pending():
            raise ValueError("Check the previous external payment before spending")
        if hasattr(self, "renewal"):
            self.renewal.check_spending()

    def external_pending(self):
        return bool(self.onchain.pending() or self.lightning.pending() or self.db.execute("""SELECT 1 FROM external_ark WHERE role='pay'
            AND state IN ('sending','submitted','uncertain')""").fetchone())

    def debit_available(self, movement, *, peer=None, external=None):
        """A single Bark debit can only belong to one outgoing payment."""
        return (type(movement) is int and movement > 0 and not self.db.execute("""
            SELECT 1 FROM payments WHERE role='pay' AND movement=? AND id IS NOT ?
            UNION ALL SELECT 1 FROM external_ark WHERE role='pay' AND movement=? AND id IS NOT ?
            LIMIT 1""", (movement, peer, movement, external)).fetchone())

    def can_bind_peer(self, p, movement):
        if not self.debit_available(movement, peer=p["id"]):
            return False
        if p["movement"] is not None:
            return p["movement"] == movement
        # An older journal cannot prove freshness for an unbound send.
        return bool(self.db.execute("SELECT 1 FROM peer_preflight WHERE id=?", (p["id"],)).fetchone())

    def external_activity(self):
        return [dict(r) for r in self.db.execute("""SELECT role,sats,state,updated,
            id LIKE 'fee:%' AS gateway_fee FROM
            external_ark ORDER BY (role='pay' AND state IN ('sending','submitted','uncertain')) DESC,
            updated DESC,rowid DESC LIMIT 12""")]

    def pending_debits(self):
        return self.onchain.pending() + self.lightning.pending() + self.db.execute("""SELECT
            (SELECT count(*) FROM payments WHERE role='pay' AND state IN ('sending','submitted','uncertain')) +
            (SELECT count(*) FROM external_ark WHERE role='pay' AND state IN ('sending','submitted','uncertain'))
            """).fetchone()[0]

    def require_external(self):
        if not self.radio.ready():
            raise ValueError("External transfers need a connected radio")
        self.wallet.check_network()

    def receive_address(self):
        self.require_external()
        address = self.wallet.address()
        if not external_destination(address) or self.wallet.external_history(address, True):
            raise ValueError("A fresh Ark address on the selected network is required")
        self.db.execute("""INSERT INTO external_ark VALUES
            (?,'receive',?,NULL,'waiting','[]',NULL,?)""",
            (secrets.token_hex(16),address,self.now()))
        return {"address":address}

    def review_destination(self, address, amount):
        self.external_review = None
        if not external_destination(address) or type(amount) is not int or not 1 <= amount <= 500:
            raise ValueError(f"Use a {network()} {address_prefix()} address and 1–500 sats")
        self.require_external()
        self.wallet.check(address)
        if network() == "mainnet":
            self.wallet.require_unused(address)
        available = self.available()
        if available < amount:
            raise ValueError("Insufficient available balance")
        token = secrets.token_hex(16)
        self.external_review = dict(ticket=token,address=address,sats=amount,expires=self.now()+300,network=network())
        payout = self.gateway_fee_address
        if (not self.gateway and available > amount and payout != address and external_destination(payout)
                and (network() != "mainnet" or not self.db.execute(
                    "SELECT 1 FROM external_ark WHERE role='pay' AND address=?", (payout,)).fetchone())):
            self.external_review["optional_fee_sats"] = 1
        return dict(self.external_review)

    def send_external(self, token, limit=500, *, confirm_mainnet=False, gateway_fee=False):
        if network() == "mainnet" and confirm_mainnet is not True:
            raise ValueError("Confirm real bitcoin on Mainnet")
        review, self.external_review = self.external_review, None
        if (not review or review["network"] != network() or token != review["ticket"]
                or review.get("gateway_fee", False) is not gateway_fee
                or not external_destination(review["address"]) or review["sats"] > limit
                or self.now() >= review["expires"]):
            raise ValueError("Review the Ark address and amount again")
        self.require_external()
        address, amount = review["address"], review["sats"]
        if gateway_fee:
            if self.gateway or address != self.gateway_fee_address or amount != 1:
                raise ValueError("Gateway fee configuration changed")
            # Preserve the purpose in the journal without exposing the ticket in reports.
            token = "fee:" + token
        if self.db.execute("""SELECT 1 FROM payments WHERE role='pay' AND address=?
                AND state IN ('sending','submitted','uncertain','abandoned')""", (address,)).fetchone():
            raise ValueError("Check the peer payment to this address first")
        submit = self.wallet.prepare_send(address, amount)
        if self.available() < amount:
            raise ValueError("Insufficient available balance")
        if network() == "mainnet":
            self.wallet.require_unused(address)
        prior = self.wallet.external_history(address, False)
        if network() == "mainnet" and prior:
            raise ValueError("Ask for a fresh Mainnet Ark address")
        if any(status == "pending" for status, _ in prior.values()):
            raise ValueError("Check the pending payment to this address")
        if self.now() >= review["expires"] or not self.radio.ready():
            raise ValueError("Review expired or radio unavailable")
        self.db.execute("""INSERT INTO external_ark VALUES
            (?,'pay',?,?,'sending',?,NULL,?)""",
            (token,address,amount,json.dumps(list(prior)),self.now()))
        self.publish_sending()
        try:
            movement = submit()
            if not self.debit_available(movement) or movement in prior:
                raise ValueError("Unexpected wallet movement")
            self.db.execute("""UPDATE external_ark SET movement=?,state='submitted',updated=?
                WHERE id=?""", (movement,self.now(),token))
        except Exception as exc:
            self.db.execute("UPDATE external_ark SET state='uncertain',updated=? WHERE id=?", (self.now(),token))
            self.record("Check external payment history ("+type(exc).__name__+")")
            return {"state":"uncertain"}
        self.check_external()
        state = self.db.execute("SELECT state FROM external_ark WHERE id=?", (token,)).fetchone()[0]
        result = {"state":state}
        # Only the initial verified debit can offer a fee. Recovery never creates a spend.
        if state == "sent" and not gateway_fee and review.get("optional_fee_sats"):
            self.external_review = dict(ticket=secrets.token_hex(16), address=self.gateway_fee_address,
                                        sats=1, original_sats=amount, expires=self.now()+300,
                                        network=network(), gateway_fee=True)
            result["gateway_fee"] = dict(self.external_review)
        return result

    def external_waiting(self):
        return self.db.execute("""SELECT min(updated) FROM external_ark
            WHERE role='receive' AND state='waiting'""").fetchone()[0]

    def inbox_due(self):
        now = self.now()
        active = self.db.execute("""SELECT 1 FROM external_ark
            WHERE role='receive' AND state='waiting'
            AND updated+300 <= ? AND ? < updated+7200 LIMIT 1""", (now, now)).fetchone()
        if not active:
            return False
        row = self.db.execute("SELECT due FROM inbox_poll WHERE singleton=1").fetchone()
        return row is None or now >= row[0]

    def sync_mailbox(self):
        # A single read covers every pending address. Reserve before I/O so
        # timeouts and restarts cannot create a tight radio polling loop.
        waiting = self.external_waiting() is not None
        if waiting:
            self.db.execute("INSERT OR REPLACE INTO inbox_poll VALUES (1,?)", (self.now()+300,))
        self.wallet.sync()
        self.lightning.after_mailbox()
        if waiting:
            self.reconcile_external(receipts=True)

    def check_external(self, sync=False):
        self.require_external()
        if sync:
            self.sync_mailbox()
        self.reconcile_external(receipts=False)
        return self.external_activity()

    def reconcile_external(self, *, receipts):
        for row in self.db.execute("""SELECT * FROM external_ark
                WHERE state IN ('waiting','submitted','uncertain')""").fetchall():
            incoming = row["role"] == "receive"
            if incoming != receipts:
                continue
            history = self.wallet.external_history(row["address"], incoming)
            prior = set(json.loads(row["prior"]))
            # Only a terminal outcome for the exact movement returned by
            # Bark can release a failed debit. Absence is inconclusive.
            movement = row["movement"]
            if not incoming and movement is not None and not self.debit_available(movement, external=row["id"]):
                continue
            if (not incoming and movement is not None and movement not in prior
                    and history.get(movement) in (("failed",row["sats"]), ("canceled",row["sats"]))):
                self.db.execute("UPDATE external_ark SET state='failed',updated=? WHERE id=?",
                                (self.now(),row["id"]))
                self.record("Bark confirmed an unsuccessful external payment")
                continue
            matches = [(i,sats) for i,(status,sats) in history.items()
                       if i not in prior and status=="successful" and
                       (incoming or row["sats"]==sats) and row["movement"] in (None,i)]
            if len(matches) != 1:
                continue
            ident, amount = matches[0]
            if not incoming and not self.debit_available(ident, external=row["id"]):
                continue
            self.db.execute("""UPDATE external_ark SET sats=?,movement=?,state=?,updated=?
                WHERE id=?""", (amount,ident,"received" if incoming else "sent",self.now(),row["id"]))
            self.record("External credit verified" if incoming else "External debit verified")

    def clear_peer(self, ident):
        """Operator-only Signet review. Never retry or cancel a payment."""
        if network() != "signet" or not self.radio.ready():
            raise ValueError("Peer review requires Signet and a connected radio")
        p = self.get(ident)
        if (not p or p["role"] != "pay" or p["state"] != "uncertain"
                or p["movement"] is not None or not external_destination(p["address"])
                or not self.db.execute("SELECT 1 FROM peer_preflight WHERE id=?", (ident,)).fetchone()):
            raise ValueError("Need an unbound peer payment with a recorded destination check")
        if self.now() < p["updated"]+600:
            raise ValueError("Wait ten minutes after the lost reply before clearing review")
        self.wallet.check_network()
        self.sync_mailbox()
        self.reconcile(p)
        if self.get(ident)["state"] == "sent":
            return {"state":"sent"}
        # Check both views. A record missing from one view cannot establish
        # that the other view is safe to ignore, even after a long timeout.
        history = self.wallet.call("history")
        if not isinstance(history, list):
            raise ValueError("Missing wallet history")
        for move in history:
            if (not isinstance(move, dict) or move.get("status") not in ("successful","failed","canceled")
                    or not isinstance(move.get("sent_to"), list)):
                raise ValueError("Wallet has unresolved activity")
            for output in move["sent_to"]:
                dest = output.get("destination") if isinstance(output, dict) else None
                if (not isinstance(dest, dict) or not dest.get("type") or not dest.get("value")
                        or dest["value"] == p["address"]):
                    raise ValueError("Destination history is ambiguous")
        self.wallet.require_unused(p["address"])
        if not self.radio.ready():
            raise ValueError("Reconnect the radio before clearing review")
        changed = self.db.execute("""UPDATE payments SET state='abandoned',updated=?
            WHERE id=? AND role='pay' AND state='uncertain' AND movement IS NULL""", (self.now(),ident))
        if changed.rowcount != 1:
            raise ValueError("Payment state changed during review")
        self.record("Operator cleared peer tracking after history checks", ident)
        return {"state":"abandoned"}

    def clear_external(self):
        """Signet operator recovery only. Never retry or cancel a wallet send."""
        if network() != "signet":
            raise ValueError("Clearing an external payment is Signet only")
        self.require_external()
        rows = self.db.execute("""SELECT * FROM external_ark WHERE role='pay'
            AND state IN ('sending','submitted','uncertain')""").fetchall()
        if len(rows)!=1 or rows[0]["state"]!="uncertain" or rows[0]["movement"] is not None:
            raise ValueError("No single unbound external payment to review")
        row = rows[0]
        if self.now() < row["updated"]+600:
            raise ValueError("Wait ten minutes after the lost reply before clearing review")
        self.check_external(sync=True)
        if not self.external_pending():
            return self.external_activity()
        terminal = ("successful","failed","canceled")
        history = self.wallet.call("history")
        if (not isinstance(history,list) or any(m.get("status") not in terminal for m in history)
                or self.unresolved()):
            raise ValueError("Wallet has unresolved activity")
        current = self.wallet.external_history(row["address"],False)
        prior = set(json.loads(row["prior"]))
        if (not prior.issubset(current) or any(status not in terminal or
                (i not in prior and status not in ("failed","canceled"))
                for i,(status,_) in current.items())):
            raise ValueError("Destination history is ambiguous")
        self.db.execute("""UPDATE external_ark SET state='abandoned',updated=?
            WHERE id=? AND state='uncertain' AND movement IS NULL""", (self.now(),row["id"]))
        self.record("Operator cleared external tracking after history checks")
        return self.external_activity()

    def remember(self, ident, direction, body):
        self.db.execute("INSERT OR IGNORE INTO messages VALUES (?,?,?,?)",
                        (ident, self.now(), direction, body))
        self.db.execute("DELETE FROM messages WHERE rowid <= (SELECT max(rowid)-100 FROM messages)")

    def check_peer_capacity(self):
        if getattr(self.radio, "peer_busy", False) is True:
            raise ValueError("Peer is catching up. Wait before starting another message or payment")

    def chat(self, message):
        self.check_peer_capacity()
        ident = secrets.token_hex(16)
        self.transmit(chat_frame(ident, self.now()+300, message))
        self.remember(ident, "tx", message)
        return ident

    def start(self, kind, sats, minutes=15):
        if kind not in START or type(minutes) is not int or not 1 <= minutes <= 60:
            raise ValueError("Use gift, send or request with 1–60 minutes")
        if type(sats) is not int or not 1 <= sats <= 500:
            raise ValueError("Use 1–500 sats")
        if not self.radio.ready():
            raise ValueError("Pair the radios first")
        self.check_peer_capacity()
        ident = secrets.token_hex(16)
        if kind == "request":
            addr, role, state = self.wallet.address(), "receive", "requested"
        else:
            if self.available() < sats:
                raise ValueError("Insufficient available balance")
            addr, role, state = "", "pay", "offered"
        # Getting the address can involve a slow round trip over radio.
        exp = self.now() + 60 * minutes
        packet = frame(START[kind], ident, sats, exp, addr)
        self.add(ident, kind, role, sats, exp, addr, state)
        self.transmit(packet)
        return ident

    def action(self, name, ident):
        p = self.get(ident)
        if (name == "check-receipt" and p and p["kind"] == "request"
                and p["role"] == "receive" and p["state"] == "requested"):
            # The payer may have paid before expiry while we were away.
            self.sync_mailbox()
            self.reconcile(p)
            return {"received": self.get(ident)["state"] == "received"}
        if not p or p["expires"] <= self.now():
            raise ValueError("Unknown or expired payment")
        if name == "pickup" and p["state"] == "available":
            address = self.wallet.address()
            msg = frame("C", ident, p["sats"], p["expires"], address)
            self.change(ident, "claiming", address)
            self.transmit(msg)
        elif name == "approve" and p["state"] == "review" and p["kind"] == "request":
            if not self.gateway and not self.radio.ready():
                raise ValueError("Radio unavailable")
            if self.available() < p["sats"]:
                raise ValueError("Insufficient available balance")
            self.pay(p, p["address"])
        elif name == "resend" and p["state"] in ("offered", "requested", "claiming", "sent"):
            op = {"offered": START[p["kind"]], "requested": "R", "claiming": "C", "sent": "S"}
            self.transmit(frame(op[p["state"]], ident, p["sats"], p["expires"],
                                p["address"] if p["state"] in ("requested", "claiming") else ""))
        else:
            raise ValueError("Action blocked for this payment state")

    def pay(self, p, address):
        self.check_spending()
        ident = p["id"]
        if p["role"] != "pay" or p["state"] not in ("offered", "review"):
            raise ValueError("Payment not authorized")
        delivered = p["kind"] == "request" and p["state"] == "review" and address == p["address"]
        if p["kind"] == "request" and not delivered:
            raise ValueError("Request destination changed")
        submit = self.wallet.prepare_send(address, p["sats"])
        if self.db.execute("SELECT 1 FROM external_ark WHERE role='pay' AND address=?",
                           (address,)).fetchone():
            raise ValueError("Peer payment needs an unused Ark destination. Ask the peer for a fresh address")
        self.wallet.require_unused(address)
        if self.now() >= p["expires"] or not (self.radio.ready() or self.gateway and delivered):
            raise ValueError("Expired or disconnected")
        # Keep the original payments layout readable by previous builds.
        # Commit the reservation and its preflight evidence together before Barkd.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            changed = self.db.execute("""UPDATE payments SET state='sending',address=?,updated=?
                WHERE id=? AND state=? AND expires>?""",
                (address, self.now(), ident, p["state"], self.now()))
            if changed.rowcount != 1:
                raise ValueError("Already consumed")
            self.db.execute("INSERT INTO peer_preflight VALUES (?)", (ident,))
        self.publish_sending()
        try:
            movement = submit()
            if not self.debit_available(movement):
                raise ValueError("Unexpected wallet movement")
        except Exception:
            self.change(ident, "uncertain")
            self.record("Check wallet history", ident)
            raise
        self.change(ident, "submitted", movement=movement)
        self.reconcile(self.get(ident))

    def reconcile(self, p):
        incoming = p["role"] == "receive"
        if p["state"] not in ("requested", "claiming", "waiting", "submitted", "uncertain"):
            return
        outcome = self.wallet.movement(p["address"], p["sats"], incoming)
        if outcome is None:
            return
        move = outcome.id
        if type(move) is not int or move <= 0 or p["movement"] not in (None, move):
            return
        if not incoming and not self.can_bind_peer(p, move):
            return
        if outcome.status != "successful":
            # Only Bark's terminal decision for an already bound debit
            # releases the reservation. A timeout never authorizes a retry.
            if not incoming and p["movement"] == move and outcome.status in ("failed", "canceled"):
                self.change(p["id"], "failed")
                self.record("Bark confirmed an unsuccessful peer payment", p["id"])
            return
        if incoming:
            self.change(p["id"], "received", movement=move)
            self.record("Receive verified", p["id"])
        else:
            self.change(p["id"], "sent", movement=move)
            self.record("Send verified", p["id"])
            if p["kind"] == "request":
                self.flush_notice()
            elif self.now() < p["expires"]:
                try:
                    self.transmit(frame("S", p["id"], p["sats"], p["expires"]))
                except OSError:
                    self.record("Debit verified. Receipt notice interrupted", p["id"])

    def flush_notice(self):
        """Retry only a receipt hint. The debit is already durable and verified."""
        self.db.execute("""DELETE FROM request_notices WHERE EXISTS
            (SELECT 1 FROM payments WHERE payments.id=request_notices.id AND expires<=?)""",
            (self.now(),))
        if not self.radio.ready():
            return
        p = self.db.execute("""SELECT p.* FROM request_notices n JOIN payments p USING(id)
            WHERE p.state='sent' ORDER BY n.rowid LIMIT 1""").fetchone()
        if p:
            try:
                self.transmit(frame("S", p["id"], p["sats"], p["expires"]))
            except OSError:
                return  # A reconnect can interrupt the local TLS socket write.
            self.db.execute("DELETE FROM request_notices WHERE id=?", (p["id"],))

    def sync(self):
        self.sync_mailbox()
        self.check_history()

    def unresolved(self):
        return self.db.execute("""SELECT * FROM payments WHERE
            state IN ('requested','claiming','waiting','submitted','uncertain')
            AND (expires>? OR state IN ('submitted','uncertain'))
            ORDER BY updated""", (self.now()-3600,)).fetchall()

    def check_history(self):
        for p in self.unresolved():
            self.reconcile(p)

    def probe(self):
        nonce = secrets.token_hex(12)
        self.challenge = (proof(nonce), time.monotonic())
        self.transmit(wire_prefix()+"|Q|" + nonce)

    def receive(self, text, rssi=None, snr=None, at=None):
        op, ident, amount, exp, addr = parse(text)
        if self.relay_only and op not in ("Q", "P", "T"):
            self.record("Relay ignored peer payment", direction="rx", size=len(text))
            return
        now = self.now()
        self.record(NAMES[op], "" if op in "QP" else ident, "rx", len(text), rssi, snr)
        if op == "Q":
            if now - self.last_reply >= 15:
                self.last_reply = now
                self.transmit(wire_prefix()+"|P|" + proof(ident))
            return
        if op == "P":
            if self.challenge and ident == self.challenge[0]:
                elapsed = time.monotonic() - self.challenge[1]
                self.challenge = None
                if 0 <= elapsed < 60:
                    self.record(f"Round trip verified in {elapsed:.1f} s")
            return
        if not now < exp <= now + 3610:
            raise ValueError("Expired or invalid lifetime")
        if op == "T":
            if exp > now + 310:
                raise ValueError("Invalid chat lifetime")
            self.remember(ident, "rx", addr)
            return
        p = self.get(ident)
        if p is None:
            if op == "G":
                self.add(ident, "gift", "receive", amount, exp, "", "available")
            elif op == "R":
                self.wallet.check(addr)
                self.add(ident, "request", "pay", amount, exp, addr, "review")
            elif op == "D":
                addr = self.wallet.address()
                self.add(ident, "send", "receive", amount, exp, addr, "waiting")
                self.transmit(frame("A", ident, amount, exp, addr))
            else:
                raise ValueError("No matching local payment")
            return
        if ((amount, exp) != (p["sats"], p["expires"]) or
                (op == "R" and (p["kind"] != "request" or addr != p["address"]))):
            raise ValueError("Terms changed")
        if (op == "S" and p["role"] == "receive" and p["address"]
                and p["state"] in ("requested", "claiming", "waiting")):
            self.sync_mailbox()
            self.reconcile(p)
        elif p["state"] == "offered" and (op, p["kind"]) in (("C", "gift"), ("A", "send")):
            self.pay(p, addr)
        elif op == "D" and p["state"] == "waiting" and now - p["updated"] >= 15:
            self.change(ident, "waiting")
            self.transmit(frame("A", ident, amount, exp, p["address"]))
        else:
            self.record("Duplicate or unexpected", ident)
