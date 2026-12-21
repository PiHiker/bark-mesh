"""Durable, single-writer tracking for explicitly delegated VTXO refreshes."""
import json
import secrets
from bark import BarkError
from routes import network

ACTIVE = ("submitting", "pending", "checking", "review")


def outputs(wallet):
    result = {}
    for v in wallet.call("wallet/vtxos"):
        if v["state"]["type"] != "spendable":
            continue
        ident, expiry, amount = v["id"], v["expiry_height"], v["amount_sat"]
        if (not isinstance(ident, str) or not ident or ident in result
                or type(expiry) is not int or expiry <= 0 or type(amount) is not int or amount <= 0):
            raise ValueError("Invalid spendable output")
        result[ident] = (expiry, amount)
    return result


def movement_ids(move, field):
    ids = move.get(field)
    if not isinstance(ids, list) or not all(isinstance(v, str) and v for v in ids):
        raise ValueError("Bark returned incomplete movement history. Check renewal status again")
    return ids


def history_clear(before, history):
    for move in history:
        status = move.get("status")
        if status in ("failed", "canceled"):
            continue
        if status != "successful" or set(movement_ids(move, "input_vtxos")).intersection(before):
            return False
    return True


def proof(before, after, history):
    """Match every old input to a successful refresh and its spendable replacements."""
    covered, replacements = set(), set()
    for move in history:
        if (move.get("subsystem") != {"name":"bark.round", "kind":"refresh"}
                or move.get("status") != "successful"):
            continue
        inputs = movement_ids(move, "input_vtxos")
        created = movement_ids(move, "output_vtxos")
        old, new = set(inputs), set(created)
        if not old.intersection(before):
            continue
        if (not old.issubset(before) or not new or not new.issubset(after)
                or old & covered or new & replacements or new.intersection(before)
                or len(inputs) != len(old) or len(created) != len(new)
                or min(after[k][0] for k in new) <= max(before[k][0] for k in old)):
            return None
        covered.update(old)
        replacements.update(new)
    if not before or covered != set(before) or covered.intersection(after):
        return None
    return min(after[k][0] for k in replacements)


class Renewal:
    def __init__(self, engine):
        self.e = engine
        self.wallet = engine.wallet
        self.db = engine.db
        self.db.execute("""CREATE TABLE IF NOT EXISTS renewal (
            id INTEGER PRIMARY KEY CHECK(id=1), chain TEXT, state TEXT,
            inputs TEXT, summary TEXT, due INTEGER)""")
        self.retry = 0
        self.review = None
        self.last_limit = getattr(self.e.radio, "tx_limit_hit", None)
        row = self.row()
        if row and row["chain"] != network():
            raise RuntimeError("Refresh journal belongs to another network")

    def row(self):
        return self.db.execute("SELECT * FROM renewal WHERE id=1").fetchone()

    def report(self):
        row = self.row()
        return dict(json.loads(row["summary"]), state=row["state"]) if row else {"state":"idle"}

    def active(self):
        row = self.row()
        return row is not None and row["state"] in ACTIVE

    def check_spending(self):
        if self.active():
            raise ValueError("Check the active renewal before spending")
        if self.report()["state"] == "expired":
            # A finished round can be too old to protect the funds. Never
            # let the wallet select an expired replacement for a new payment.
            coins, info = self.inspect()
            if (not coins or info["expiry"] <= info["tip"] or
                    any(m["status"] == "pending" for m in self.wallet.call("history"))):
                raise ValueError("Replacement expired. Check all outputs over a trusted maintenance connection before paying")

    def store(self, state, before, summary, delay=300):
        # Commit before every side effect. A lost reply is never a reason to resubmit.
        self.db.execute("INSERT OR REPLACE INTO renewal VALUES (1,?,?,?,?,?)",
                        (network(), state, json.dumps(before), json.dumps(summary), self.e.now()+delay))

    def chain_tip(self):
        tip = self.wallet.call("bitcoin/tip")["tip_height"]
        if type(tip) is not int or not 0 < tip < 2**32:
            raise ValueError("Missing chain tip")
        return tip

    def inspect(self):
        self.wallet.check_network()
        tip = self.chain_tip()
        last = self.report()
        if last["state"] == "expired" and tip < last["tip"]:
            raise ValueError("Chain height moved backwards. Check the chain source")
        coins = outputs(self.wallet)
        return coins, dict(tip=tip, expiry=min((v[0] for v in coins.values()), default=None),
                           count=len(coins), sats=sum(v[1] for v in coins.values()), checked=self.e.now())

    def preview(self, browser=False):
        if self.active():
            return self.report()
        coins, info = self.inspect()
        if browser:
            self.review = None
        if not coins:
            return dict(info, state="empty")
        if info["expiry"] <= info["tip"]:
            return dict(info, state="expired")
        if browser:
            ticket = secrets.token_hex(16)
            self.review = (ticket, coins, self.e.now()+300)
            info["ticket"] = ticket
            info["expires"] = self.review[2]
        return dict(info, state="ready")

    def start(self, ticket=None):
        if self.active():
            raise ValueError("A refresh is already tracked. Check its status")
        if self.e.external_pending():
            raise ValueError("Check the previous external payment before refreshing")
        if not self.e.radio.ready() or self.e.unresolved() or self.db.execute(
                "SELECT 1 FROM payments WHERE state='offered' AND expires>?", (self.e.now(),)).fetchone():
            raise ValueError("Finish open payments and reconnect before refreshing")
        before, summary = self.inspect()
        if ticket is not None:
            review, self.review = self.review, None
            if (not review or review[0] != ticket or review[1] != before or self.e.now() >= review[2]):
                raise ValueError("Outputs changed or review expired. Review the renewal again")
        if not before:
            raise ValueError("No spendable outputs to renew")
        if summary["expiry"] <= summary["tip"]:
            raise ValueError("Renewal requires all outputs to be unexpired. Check the wallet over a trusted maintenance connection")
        if any(move["status"] == "pending" for move in self.wallet.call("history")):
            raise ValueError("Review the pending wallet operation first")
        self.review = None
        # Ignore unrelated lookups before this request. A later oversized
        # response may arrive between polls, including during submission.
        self.last_limit = getattr(self.e.radio, "tx_limit_hit", None)
        self.store("submitting", before, summary)
        self.e.record("Delegated renewal requested")
        try:
            reply = self.wallet.call("wallet/refresh/delegated/vtxos", {"vtxos": sorted(before)})
            inputs = set(reply["participation"]["inputs"])
            if (not inputs or not inputs.issubset(before) or type(reply["id"]) is not int
                    or reply["state"] != "delegated-pending"):
                raise ValueError("Unexpected participation")
        except Exception as error:
            # Bark 0.9.3 returns 400 for invalid inputs or an empty selection.
            # Other errors, including an upstream timeout, remain ambiguous.
            if isinstance(error, BarkError) and error.status == 400:
                self.store("rejected", before, summary)
                self.e.record("Bark rejected the renewal request")
                return self.report()
            self.store("review", before, summary)
            self.e.record("Renewal reply uncertain. Check status")
            return self.report()
        self.store("pending", before, summary)
        return self.report()

    def poll(self, *, abandon=False):
        row = self.row()
        if abandon:
            if not row or row["state"] not in ACTIVE:
                raise ValueError("No active renewal to clear")
            if row["state"] != "review":
                raise ValueError("Only a renewal in review can be cleared. Run refresh-status")
            if not self.e.radio.ready():
                raise ValueError("Reconnect the radio before clearing review")
        if not row or row["state"] not in ACTIVE:
            return self.report()
        before = json.loads(row["inputs"])
        summary = json.loads(row["summary"])
        summary.pop("reason", None)
        self.wallet.check_network()
        # Barkd 0.9.3 syncs each stored round here. Do not retry submission,
        # invoke a wallet-wide sync, or trust a submitted/confirmed flag alone.
        try:
            rounds = self.wallet.call("wallet/rounds")
        except (BarkError, OSError):
            if getattr(self.e.radio, "tx_limit_hit", None) == self.last_limit:
                raise
            rounds = []
        limit_hit = getattr(self.e.radio, "tx_limit_hit", None)
        if limit_hit != self.last_limit:
            summary.update(reason="transaction-too-large", checked=self.e.now())
            self.store("review", before, summary)
            self.last_limit = limit_hit
            self.e.record("Funding transaction exceeds relay capacity")
            if abandon:
                raise ValueError("Funding transaction too large. Cannot verify the renewal")
            return self.report()
        relevant = [r for r in rounds if set(r["participation"]["inputs"]).intersection(before)]
        after = outputs(self.wallet)
        history = self.wallet.call("history")
        if not isinstance(history, list) or not all(isinstance(move, dict) for move in history):
            raise ValueError("Bark returned incomplete movement history. Check renewal status again")
        expiry = proof(before, after, history)
        summary["checked"] = self.e.now()
        if expiry:
            # The station may have been away for many blocks. A later
            # replacement deadline can itself have passed while offline.
            tip = self.chain_tip()
            if tip < summary["tip"]:
                summary["reason"] = "tip-regressed"
                self.store("review", before, summary)
                if abandon:
                    raise ValueError("Chain height moved backwards. Verify the chain source")
                return self.report()
            summary["tip"] = tip
            if expiry <= tip:
                # Only a complete, successful movement can be terminal.
                # An active round or ambiguous history still needs review.
                if (any(m.get("status") not in ("successful","failed","canceled") for m in history)
                        or any(r["status"]["status"] == "sync-error" for r in rounds)
                        or any(r["status"]["status"] != "confirmed" for r in relevant)):
                    summary["reason"] = "expiry-uncertain"
                    self.store("review", before, summary)
                    if abandon:
                        raise ValueError("Replacement expired with unresolved wallet activity")
                    return self.report()
                summary["replacement_expiry"] = expiry
                state = "expired"
                self.e.record("Completed round has expired replacements")
            else:
                summary["new_expiry"] = expiry
                state = "renewed"
                self.e.record("Later expiry and spendable replacements verified")
        elif abandon:
            # A failed round alone proves nothing about the funds. Require all
            # tracked inputs to be present, unchanged and spendable right now.
            terminal = ("failed", "canceled")
            if (any(r["status"]["status"] == "sync-error" for r in rounds)
                    or any(r["state"] not in terminal or r["status"]["status"] not in terminal
                           for r in relevant)
                    or not before or any(after.get(k) != tuple(v) for k,v in before.items())
                    or not history_clear(before, history)):
                raise ValueError("Unable to verify that every original output is free")
            state = "abandoned"
            self.e.record("Operator cleared renewal tracking after checking spendable inputs")
        elif relevant and all(r["state"] not in ("failed", "canceled")
                              and r["status"]["status"] in ("pending","unconfirmed","confirmed")
                              for r in relevant):
            state = "pending"
        else:
            state = "review"
        self.store(state, before, summary)
        if state != row["state"] or state not in ACTIVE:
            self.wallet.report_due = 0
        return self.report()

    def tick(self):
        if self.e.now() < self.retry or not self.e.radio.ready():
            return False
        self.retry = self.e.now()+30
        row = self.row()
        if not row or row["state"] not in ACTIVE or self.e.now() < row["due"]:
            return False
        if self.report().get("reason") == "transaction-too-large":
            return False  # Resume only on an explicit operator check.
        try:
            self.poll()
        finally:
            self.retry = self.e.now()+300
        return True
