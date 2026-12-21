"""Minimal Signet Ark adapter. All wallet calls stay on this side's loopback."""
import http.client
import json
import os
import re
from urllib.parse import urlencode


def valid_address(address):
    return isinstance(address, str) and re.fullmatch(
        r"tark1[023456789acdefghjklmnpqrstuvwxyz]{60,145}", address
    ) is not None


class Bark:
    def call(self, path, body=None):
        offline = os.getenv("LINK_MODE") == "hybrid" and os.getenv("SIDE") == "a"
        conn = http.client.HTTPConnection("127.0.0.1", 3535, timeout=590 if offline else 18)
        try:
            conn.request("GET" if body is None else "POST", "/api/v1/" + path,
                         None if body is None else json.dumps(body),
                         {"Content-Type": "application/json"})
            res = conn.getresponse()
            if res.status // 100 != 2:
                raise BarkError(f"Barkd {path.split('?')[0]} HTTP {res.status}")
            data = res.read()
            if path == "wallet/sync" and not data.strip():
                return None
            return json.loads(data)
        finally:
            conn.close()

    def check_network(self):
        if self.call("wallet/ark-info").get("network") != "signet":
            raise RuntimeError("Signet required")

    def create(self):
        if self.call("wallet").get("fingerprint"):
            raise RuntimeError("Wallet already present")
        self.call("wallet/create", {"network": "signet", "ark_server": "https://ark.signet.2nd.dev"})
        self.check_network()

    def balance(self):
        self.check_network()
        return self.call("wallet/balance")["spendable_sat"]

    def address(self):
        self.check_network()
        address = self.call("wallet/addresses/next", {})["address"]
        if not valid_address(address):
            raise ValueError("Expected compact test Ark address")
        return address

    def check(self, address):
        if not valid_address(address):
            raise ValueError("Only plain test Ark addresses are supported")
        self.check_network()
        parsed = self.call("wallet/parse-destination", {"destination": address})
        options = parsed["options"]
        if len(options) != 1 or options[0].get("kind") != "ark" or options[0]["errors"]:
            raise ValueError("Incompatible Ark destination")

    def send(self, address, amount):
        if type(amount) is not int or not 1 <= amount <= 500:
            raise ValueError("Signet lab limit is 1–500 sats")
        self.check(address)
        return self.call("wallet/send", {"destination": address, "amount_sat": amount,
                                         "method": "ark"})["movement_id"]

    def sync(self):
        self.check_network()
        return self.call("wallet/sync/mailbox", {})["checkpoint"]

    def pending_send(self, payment):
        """Resume an existing outgoing operation only on a dedicated Signet wallet."""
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

    def movement(self, address, amount, incoming):
        query = urlencode({"type": "ark", "value": address})
        found = None
        for item in self.call("history?" + query):
            for dest in item["received_on" if incoming else "sent_to"]:
                if dest["destination"] != {"type": "ark", "value": address}:
                    continue
                if (found is not None or item["status"] != "successful"
                        or type(dest["amount_sat"]) is not int or dest["amount_sat"] != amount
                        or type(item["id"]) is not int or item["id"] < 1):
                    return None
                found = item["id"]
        return found


class BarkError(RuntimeError):
    pass
