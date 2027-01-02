"""Network-bound Ark adapter. All wallet calls stay on this side's loopback."""
import http.client
import json
import os
import re
import time
from typing import NamedTuple
from urllib.parse import urlencode
from routes import egress, network, address_prefix, checked_host, require_loopback


def valid_address(address):
    return isinstance(address, str) and re.fullmatch(
        address_prefix() + r"[023456789acdefghjklmnpqrstuvwxyz]{60,145}", address
    ) is not None


def external_destination(address):
    """The Ark server validates the address. External payments need no peer frame."""
    return (isinstance(address, str)
            and re.fullmatch(address_prefix() + r"[023456789acdefghjklmnpqrstuvwxyz]{30,220}", address) is not None)


class Movement(NamedTuple):
    id: int
    status: str


class Bark:
    # Only the passive dashboard can reuse a balance. A spend always calls
    # balance() directly and checks the wallet again.
    last_balance = pending_round = None
    report_due = 0
    started_waiting = None
    initialized = False

    def call(self, path, body=None):
        if path in ("wallet/send-onchain","onchain/sync","onchain/send","lightning/pay", "wallet/send", "wallet/sync", "wallet/sync/mailbox",
                    "wallet/refresh/delegated/vtxos"):
            self.report_due = 0
        offline = self.mesh_only()
        timeout = 590 if offline else 18
        # A fresh gateway wallet may need several Tor round trips during setup.
        if (path == "wallet/create" and os.getenv("LINK_MODE") == "hybrid"
                and os.getenv("SIDE") == "b" and egress() == "tor"):
            timeout = 120
        if offline and os.getenv("BM_LARGE_RPC") == "1" and path.split("?")[0] in (
                "wallet/send-onchain","onchain/sync","onchain/send","lightning/pay","lightning/receives/invoice","wallet/sync/mailbox","wallet/send","wallet/sync","wallet/rounds",
                "wallet/refresh/delegated/vtxos"):
            timeout = 2100
        conn = http.client.HTTPConnection("127.0.0.1", 3535, timeout=timeout)
        try:
            conn.request("GET" if body is None else "POST", "/api/v1/" + path,
                         None if body is None else json.dumps(body),
                         {"Content-Type": "application/json"})
            res = conn.getresponse()
            if res.status // 100 != 2:
                label = "lightning" if path.startswith("lightning/") else path.split("?")[0]
                raise BarkError(f"Barkd {label} HTTP {res.status}", res.status)
            data = res.read()
            if path in ("wallet/sync","onchain/sync") and not data.strip():
                return None
            return json.loads(data)
        finally:
            conn.close()

    def check_network(self):
        expected = ("bitcoin", "mainnet") if network() == "mainnet" else ("signet",)
        if self.call("wallet/ark-info").get("network") not in expected:
            raise RuntimeError(network().capitalize()+" required")

    def create(self):
        if self.call("wallet").get("fingerprint"):
            raise RuntimeError("Wallet already present")
        if self.mesh_only():
            require_loopback()
            ark, chain = "http://127.0.0.1:7351", "http://127.0.0.1:7352"
        else:
            ark = "https://" + checked_host("ark")
            chain = "https://" + checked_host("chain") + ("/api" if network() == "mainnet" else "")
        self.call("wallet/create", {"network": network(), "ark_server": ark,
                                    "chain_source": {"esplora": {"url": chain}}})
        self.check_network()

    def balance(self):
        self.check_network()
        result = self.call("wallet/balance")
        self.last_balance = result["spendable_sat"]
        self.initialized = True
        self.pending_round = result.get("pending_in_round_sat")
        self.report_due = time.monotonic() + (300 if self.mesh_only() else 30)
        return self.last_balance

    @staticmethod
    def mesh_only():
        return os.getenv("LINK_MODE") == "hybrid" and os.getenv("SIDE") == "a"

    def update_report(self):
        if time.monotonic() < self.report_due:
            return False
        try:
            self.balance()
        except Exception as exc:
            self.last_balance = self.pending_round = None
            # A local socket can take a few seconds to start after pairing.
            starting = isinstance(exc, ConnectionRefusedError) or (
                isinstance(exc,BarkError) and exc.status == 404 and str(exc).startswith("Barkd wallet/ark-info "))
            now = time.monotonic()
            if starting and not self.initialized:
                if self.started_waiting is None:
                    self.started_waiting = now
                if now-self.started_waiting < 120:
                    self.report_due = now+5
                    return False
            self.report_due = now + (300 if self.mesh_only() else 30)
            raise
        return True

    def address(self):
        self.check_network()
        address = self.call("wallet/addresses/next", {})["address"]
        if not valid_address(address):
            raise ValueError("Expected a compact Ark address on the selected network")
        return address

    def check(self, address):
        if not (valid_address(address) or external_destination(address)):
            raise ValueError("Expected a plain Ark address for this network")
        self.check_network()
        parsed = self.call("wallet/parse-destination", {"destination": address})
        options = parsed["options"]
        if len(options) != 1 or options[0].get("kind") != "ark" or options[0]["errors"]:
            raise ValueError("Incompatible Ark destination")

    def require_unused(self, address):
        """A peer must give us a new destination for each payment."""
        history = self.call("history?" + urlencode({"type": "ark", "value": address}))
        if not isinstance(history, list) or history:
            raise ValueError("Peer payment needs an unused Ark destination. Ask the peer for a fresh address")

    def send(self, address, amount):
        submit = self.prepare_send(address, amount)
        return submit()

    def prepare_send(self, address, amount):
        """Finish all reads before the engine journals a possible debit."""
        if type(amount) is not int or not 1 <= amount <= 500:
            raise ValueError("Payment limit is 1–500 sats")
        self.check(address)
        body = {"destination": address, "amount_sat": amount, "method": "ark"}
        return lambda: self.call("wallet/send", body)["movement_id"]

    def sync(self):
        self.check_network()
        return self.call("wallet/sync/mailbox", {})["checkpoint"]

    def pending_send(self, payment):
        """Automatic wallet-wide resumption is restricted to Signet."""
        if network() != "signet":
            return "review"
        self.check_network()
        if (payment["role"] != "pay" or payment["state"] not in ("uncertain", "submitted")
                or not valid_address(payment["address"]) or not 1 <= payment["sats"] <= 500):
            return "review"
        history = self.call("history")
        if any(item.get("status") not in ("pending", "successful", "failed", "canceled")
               for item in history):
            return "review"
        pending = [m for m in history if m["status"] == "pending"]
        target = {"type": "ark", "value": payment["address"]}
        matching = [m for m in history if any(d.get("destination") == target
                    for d in m.get("sent_to", []))]
        if not matching:
            return "missing"
        if len(matching) != 1 or len(pending) != 1 or pending[0] is not matching[0]:
            return "review"
        m = matching[0]
        subsystem = m.get("subsystem") or {}
        if (type(m.get("id")) is not int or m["id"] <= 0
                or payment["movement"] not in (None, m["id"])
                or subsystem.get("name") != "bark.arkoor" or subsystem.get("kind") != "send"
                or len(m["sent_to"]) != 1 or type(m["sent_to"][0].get("amount_sat")) is not int
                or m["sent_to"][0]["amount_sat"] != payment["sats"] or m.get("received_on") != []):
            return "review"
        # The caller durably binds this exact movement before the POST and
        # must check successful history afterwards, even if HTTP returned 200.
        return m["id"]

    def resume(self, payment):
        # Recheck immediately before the wallet-wide operation. Barkd offers
        # no movement-scoped sync, so this is restricted to the lab profile.
        if payment["movement"] is None or self.pending_send(payment) != payment["movement"]:
            return False
        self.call("wallet/sync", {})
        return True

    def credit_snapshot(self):
        """Local history only. Discard movement IDs after comparing one wakeup."""
        try:
            rows = self.call("history")
            if not isinstance(rows, list):
                return None
            credits = set()
            for row in rows:
                if row["status"] != "successful":
                    continue
                for dest in row["received_on"]:
                    if (dest["destination"]["type"] == "ark" and
                            external_destination(dest["destination"]["value"]) and
                            type(dest["amount_sat"]) is int and dest["amount_sat"] > 0 and
                            type(row["id"]) is int and row["id"] > 0):
                        credits.add(row["id"])
            return credits
        except Exception:
            # A diagnostic failure must never prevent sync or imply a credit.
            return None

    def external_history(self, address, incoming):
        """Successful Ark movements at one network-specific Ark destination, keyed by local ID."""
        if not external_destination(address):
            raise ValueError("Ark address required for the selected network")
        query = urlencode({"type":"ark", "value":address})
        history = self.call("history?" + query)
        if not isinstance(history, list):
            raise ValueError("Missing wallet history")
        result = {}
        for item in history:
            for dest in item["received_on" if incoming else "sent_to"]:
                if dest["destination"] != {"type":"ark", "value":address}:
                    continue
                ident, amount = item["id"], dest["amount_sat"]
                if (type(ident) is not int or ident <= 0 or ident in result
                        or type(amount) is not int or amount <= 0):
                    raise ValueError("Ambiguous wallet history")
                result[ident] = (item["status"], amount)
        return result

    def movement(self, address, amount, incoming):
        query = urlencode({"type": "ark", "value": address})
        found = None
        for item in self.call("history?" + query):
            for dest in item["received_on" if incoming else "sent_to"]:
                if dest["destination"] != {"type": "ark", "value": address}:
                    continue
                if (found is not None or item["status"] not in ("successful", "failed", "canceled")
                        or type(dest["amount_sat"]) is not int or dest["amount_sat"] != amount
                        or type(item["id"]) is not int or item["id"] < 1):
                    return None
                if item["status"] != "successful":
                    if (incoming or len(item["sent_to"]) != 1 or item.get("received_on") != []
                            or item.get("subsystem") != {"name":"bark.arkoor", "kind":"send"}):
                        return None
                found = Movement(item["id"], item["status"])
        return found


class BarkError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status
