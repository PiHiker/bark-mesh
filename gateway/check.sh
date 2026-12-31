#!/bin/sh
# Run from the project directory. No wallet access and no radio transmissions.
set -eu
station=$(docker compose ps -q station-a)
wallet=$(docker compose ps -q bark-a)
if [ -z "$station" ] || [ -z "$wallet" ]; then
    echo "The isolated pair must be running." >&2
    exit 1
fi
mode=$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$station")
shared=$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$wallet")
if [ "$mode" != none ] || [ "$shared" != "container:$station" ]; then
    echo "A is not running the isolated gateway profile." >&2
    exit 1
fi
for side in a b; do
    docker compose exec -T "station-$side" python3 - "$side" <<'PY'
import json
import os
import socket
import sys
import time

side = sys.argv[1]
if os.environ.get("SIDE") != side or os.environ.get("LINK_MODE") != "hybrid":
    sys.exit("Unexpected station profile")
if {name for _, name in socket.if_nameindex()} != {"lo"}:
    sys.exit("Unexpected network interface on station")
from routes import check, network, egress, local_listeners, relay_only_enabled
if side == "b":
    # A healthy replacement route-b can be in a different network namespace.
    try:
        check(broker=False)
    except (OSError, RuntimeError, ValueError):
        sys.exit("B cannot see its local listeners. Check route-b and Station B together.")
# Docker can retain the configured container ID across a namespace change.
# Check the configured Barkd bind address without sending an API request.
wallet_listening = ("127.0.0.1", 3535) in local_listeners()
if relay_only_enabled(os.environ):
    if wallet_listening:
        sys.exit("B is relay-only but a wallet port is listening. Check bark-b.")
elif not wallet_listening:
    sys.exit(f"{side.upper()} cannot see the Barkd listener. Check bark-{side} and its shared network.")
print(network(), "configured gateway route", egress())
with open("/report/link.json") as f:
    report = json.load(f)
if report["status"] != "hybrid" or abs(time.time()-report["at"]) > 12:
    sys.exit("No current hybrid transport report")
print(side.upper(), report["role"], "hybrid TLS",
      report["tx_packets"], "TX", report["rx_packets"], "RX",
      report["retries"], "retries")
PY
done
docker compose exec -T route-b python3 routes.py check-loopback
docker compose exec -T broker python3 routes.py check-broker
echo "Both stations are loopback-only. Listener checks do not verify a Tor exit or settlement."
