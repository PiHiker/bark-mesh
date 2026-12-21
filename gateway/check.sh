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
if side == "a" and {name for _, name in socket.if_nameindex()} != {"lo"}:
    sys.exit("Unexpected network interface on station A")
with open("/report/link.json") as f:
    report = json.load(f)
if report["status"] != "hybrid" or abs(time.time()-report["at"]) > 12:
    sys.exit("No current hybrid transport report")
print(side.upper(), report["role"], "hybrid TLS",
      report["tx_packets"], "TX", report["rx_packets"], "RX",
      report["retries"], "retries")
PY
done
echo "A shares loopback only with its wallet. Check both Bark histories for settlement."
