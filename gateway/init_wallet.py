"""Run inside the selected station only, after gateway verification."""
import os
import sys

from bark import Bark
import routes


def initialize(chain, side):
    routes.require_loopback()
    if (side not in ("a", "b") or os.environ.get("SIDE") != side
            or os.environ.get("LINK_MODE") != "hybrid"
            or routes.network() != chain or routes.egress() != "tor"
            or routes.relay_only_enabled(os.environ)):
        sys.exit("The running station does not match the requested Tor wallet profile.")
    try:
        Bark().create()
    except Exception:
        sys.exit("Wallet creation not confirmed. Check the existing wallet before retrying.")
    print(f"Station {side.upper()} · {chain} wallet created and network verified.")


if __name__ == "__main__":
    initialize(*sys.argv[1:])
