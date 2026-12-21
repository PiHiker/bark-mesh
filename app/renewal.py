"""Durable, single-writer tracking for explicitly delegated VTXO refreshes."""
import json
import secrets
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


def proof(before, after, history):
    """Match every old input to a successful refresh and its spendable replacements."""
    covered, replacements = set(), set()
    for move in history:
        if (move.get("subsystem") != {"name":"bark.round", "kind":"refresh"}
                or move.get("status") != "successful"):
            continue
        inputs, created = move["input_vtxos"], move["output_vtxos"]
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
        row = self.row()
        if row and row["chain"] != network():
            raise RuntimeError("Refresh journal belongs to another network")

    def row(self):
        return self.db.execute("SELECT * FROM renewal WHERE id=1").fetchone()

    def report(self):
        row = self.row()
        return dict(json.loads(row["summary"]), state=row["state"]) if row else {"state":"idle"}

    def store(self, state, before, summary, delay=300):
        # Commit before every side effect. A lost reply is never a reason to resubmit.
        self.db.execute("INSERT OR REPLACE INTO renewal VALUES (1,?,?,?,?,?)",
                        (network(), state, json.dumps(before), json.dumps(summary), self.e.now()+delay))

    def inspect(self):
        self.wallet.check_network()
        tip = self.wallet.call("bitcoin/tip")["tip_height"]
        if type(tip) is not int or tip <= 0:
            raise ValueError("Missing chain tip")
        coins = outputs(self.wallet)
        return coins, dict(tip=tip, expiry=min((v[0] for v in coins.values()), default=None),
                           count=len(coins), sats=sum(v[1] for v in coins.values()), checked=self.e.now())

    def preview(self, browser=False):
        if self.report()["state"] in ACTIVE:
            return self.report()
        coins, info = self.inspect()
        if browser:
            ticket = secrets.token_hex(16)
            self.review = (ticket, coins, self.e.now()+300)
            info["ticket"] = ticket
        return dict(info, state="ready" if info["count"] else "empty")

    def start(self, ticket=None):
        if self.report()["state"] in ACTIVE:
            raise ValueError("A refresh is already tracked. Check its status")
        if not self.e.radio.ready() or self.e.unresolved() or self.db.execute(
                "SELECT 1 FROM payments WHERE state='offered' AND expires>?", (self.e.now(),)).fetchone():
            raise ValueError("Finish open payments and reconnect before refreshing")
        before, summary = self.inspect()
        if ticket is not None:
            review, self.review = self.review, None
            if (not review or review[0] != ticket or review[1] != before or self.e.now() >= review[2]):
                raise ValueError("Outputs changed or review expired. Review the renewal again")
        if not before or summary["expiry"] <= summary["tip"]:
            raise ValueError("No unexpired set of spendable outputs")
        if any(move["status"] == "pending" for move in self.wallet.call("history")):
            raise ValueError("Review the pending wallet operation first")
        self.store("submitting", before, summary)
        self.e.record("Delegated renewal requested")
        try:
            reply = self.wallet.call("wallet/refresh/delegated/vtxos", {"vtxos": sorted(before)})
            inputs = set(reply["participation"]["inputs"])
            if (not inputs or not inputs.issubset(before) or type(reply["id"]) is not int
                    or reply["state"] != "delegated-pending"):
                raise ValueError("Unexpected participation")
        except Exception:
            self.store("review", before, summary)
            self.e.record("Renewal reply uncertain. Check status")
            return self.report()
        self.store("pending", before, summary)
        return self.report()

    def poll(self):
        row = self.row()
        if not row or row["state"] not in ACTIVE:
            return self.report()
        before = json.loads(row["inputs"])
        summary = json.loads(row["summary"])
        self.wallet.check_network()
        # Barkd 0.9.3 syncs each stored round here. Do not retry submission,
        # invoke a wallet-wide sync, or trust a submitted/confirmed flag alone.
        rounds = self.wallet.call("wallet/rounds")
        relevant = [r for r in rounds if set(r["participation"]["inputs"]).intersection(before)]
        after = outputs(self.wallet)
        expiry = proof(before, after, self.wallet.call("history"))
        summary["checked"] = self.e.now()
        if expiry:
            summary["new_expiry"] = expiry
            state = "renewed"
            self.e.record("Later expiry and spendable replacements verified")
        elif relevant and all(r["state"] not in ("failed", "canceled")
                              and r["status"]["status"] != "sync-error" for r in relevant):
            state = "pending"
        else:
            state = "review"
        self.store(state, before, summary)
        return self.report()

    def tick(self):
        if self.e.now() < self.retry or not self.e.radio.ready():
            return False
        self.retry = self.e.now()+30
        row = self.row()
        if not row or row["state"] not in ACTIVE or self.e.now() < row["due"]:
            return False
        self.retry = self.e.now()+300
        self.poll()
        return True
