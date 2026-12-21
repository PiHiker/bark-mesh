"""Use inside a station container. Check the network before submitting.

  python3 ctl.py status | sync | probe
  python3 ctl.py chat "short message"
  python3 ctl.py (gift | send | request) SATS [MINUTES]
  python3 ctl.py (pickup | approve | resend | check-receipt) FULL_ID
  python3 ctl.py refresh-info | refresh --delegate-all | refresh-status
  python3 ctl.py receive-address | check-external       (Signet only)
  python3 ctl.py review-send TARK_ADDRESS SATS | confirm-send TICKET
  python3 ctl.py external --abandon   (Signet only, after manual review)
  python3 ctl.py refresh --abandon   (clear review only when all inputs are free)

Append --confirm-mainnet to a Mainnet spend or delegated refresh.

An error or timeout may follow a successful debit. Check status on both sides
and sync before taking any other action. Never retry by creating a new ID.
"""
import json
import os
import socket
import sys


def main(args):
    if not args or args == ["--help"]:
        print(__doc__)
        return
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(620 if os.environ.get("LINK_MODE") == "hybrid" else 75)
        client.connect("/tmp/control.sock")
        client.sendall(json.dumps(args).encode() + b"\n")
        try:
            result = json.loads(client.makefile("rb").readline())
        except TimeoutError:
            sys.exit("No reply yet. Check both histories before taking another action.")
    if "error" in result:
        sys.exit(result["error"])
    print(json.dumps(result["result"], indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
