"""One manual request from an empty lab wallet. No retry on uncertain delivery."""
import http.client
import json
import ssl
import sys
from bark import Bark
from routes import checked_host, network


def fund(wallet):
    if network() != "signet":
        raise RuntimeError("The faucet is Signet only")
    if wallet.balance() or wallet.call("history"):
        raise RuntimeError("Funding requires a new, empty Signet lab wallet")
    host = checked_host("faucet")
    address = wallet.address()
    body = {"rail": "ark", "destination": address, "amount_sats": 1000}
    conn = http.client.HTTPSConnection(host, timeout=30,
                                       context=ssl.create_default_context())
    try:
        conn.request("POST", "/api/request", json.dumps(body),
                     {"Content-Type": "application/json", "User-Agent": "BarkMesh-Signet-Lab/0.1"})
        result = conn.getresponse()
        data = json.load(result)
        print("Faucet HTTP", result.status, "success", data.get("success") is True,
              "address bytes", len(address))
        if result.status // 100 != 2 or data.get("success") is not True:
            raise RuntimeError("Check wallet history and faucet status before any further action")
    finally:
        conn.close()
    wallet.sync()
    print("Spendable Signet sats", wallet.balance())


if __name__ == "__main__":
    if sys.argv[1:] != ["--request-1000-signet"]:
        sys.exit("Explicit --request-1000-signet required")
    fund(Bark())
