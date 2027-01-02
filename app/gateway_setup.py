"""Operator shortcuts for starting a Tor gateway with one or two Bark wallets."""
import json
from pathlib import Path
import subprocess
import sys

import doctor
import routes


def plan(chain):
    # Resolved Compose settings include private values. Never display them.
    services = json.loads(doctor.run("docker", "compose", "config", "--format", "json"))["services"]
    a, b = services["station-a"], services["station-b"]
    if (chain not in ("signet", "mainnet") or not doctor.routes_match(services)
            or a["environment"]["BM_NETWORK"] != chain
            or services["broker"]["environment"]["BM_EGRESS"] != "tor"
            or a["network_mode"] != "none" or services["route-b"]["network_mode"] != "none"
            or services["bark-a"]["network_mode"] != "service:station-a"
            or b["network_mode"] != "service:route-b"
            or any(node["environment"]["LINK_MODE"] != "hybrid" or node["environment"]["SIDE"] != side
                   for side, node in (("a", a), ("b", b)))):
        raise SystemExit("Select a Tor Gateway profile and check both stations with ./bm doctor.")
    if routes.relay_only_enabled(b["environment"]):
        return ("station-b", "station-a", "bark-a")
    if services["bark-b"]["network_mode"] != "service:route-b":
        raise SystemExit("Bark B must share the gateway route.")
    return ("station-b", "station-a", "bark-b", "bark-a")


def initialize(chain, side, services):
    if "bark-"+side not in services:
        raise SystemExit("Station B is relay-only. Choose BM_RELAY_ONLY=0 before starting a two-wallet pair.")
    if not doctor.run("docker", "compose", "ps", "-q", "bark-"+side).strip():
        raise SystemExit("Start the selected wallet service first.")
    subprocess.run(["sh", "gateway/check.sh"], check=True)
    subprocess.run(["docker", "compose", "exec", "-T", "station-"+side,
                    "python3", "-B", "-", chain, side],
                   input=Path("gateway/init_wallet.py").read_bytes(), check=True)


def main(chain, args):
    confirmed = args[-1:] == ["--confirm-mainnet"]
    if confirmed:
        args = args[:-1]
    if args not in (["plan"], ["up"], ["init", "a"], ["init", "b"]):
        raise SystemExit("Usage: ./bm gateway plan | up | init a|b [--confirm-mainnet]")
    services = plan(chain)
    role = "gateway with its own wallet" if "bark-b" in services else "relay only"
    print(f"{chain} · Tor · Station A radio only · Station B {role}", flush=True)
    print("Selected services", *services, flush=True)
    if args == ["plan"]:
        return
    if (chain == "mainnet") != confirmed:
        raise SystemExit("Use --confirm-mainnet only for Mainnet.")
    if args[0] == "init":
        return initialize(chain, args[1], services)
    if doctor.run("docker", "compose", "ps", "-q", "station-a", "station-b", "bark-a", "bark-b").strip():
        raise SystemExit("Stations or wallets already running. Check ./bm status before changing roles.")
    subprocess.run(["docker", "compose", "up", "-d", "--no-build", *services], check=True)
    print("Run ./bm verify before using the wallets. Startup never initializes a wallet.")


if __name__ == "__main__":
    try:
        main(sys.argv[1], sys.argv[2:])
    except (KeyError, ValueError, TypeError, OSError, subprocess.SubprocessError):
        sys.exit("Gateway setup stopped. Check ./bm doctor and ./bm compose ps.")
