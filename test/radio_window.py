"""Measure aggregate Signet traffic using only the local public monitor."""
import argparse
import http.client
import json
import sys
import time

COUNTERS = ("tx_packets", "rx_packets", "tx_bytes", "rx_bytes", "bundled_acks", "retries")


def snapshot(data):
    if data["network"] != "signet" or data["egress"] != "tor" or data["preview"] is not False:
        raise ValueError("Expected a live Signet monitor with Tor")
    pair = []
    for side, role in (("a", "offline"), ("b", "gateway")):
        link = data[side]["transport"]
        if (link["role"] != role or link["status"] != "hybrid"
                or not 0 <= data["now"] - link["at"] <= 6):
            raise ValueError("Station unavailable or report stale")
        counts = {key: link[key] for key in (*COUNTERS, "at", "reconnects")}
        if not all(type(v) is int and v >= 0 for v in counts.values()):
            raise ValueError("Invalid counters")
        counts["idle"] = not (link["flight"] or link["stage"] or link["peer_busy"]
                              or link["queued_events"])
        pair.append(counts)
    return pair


def verified_snapshot(data):
    """Keep only timestamps and directions of completed external Ark rows."""
    pair = snapshot(data)
    now, station = data["now"], data["a"]
    if (type(now) is not int or type(station["as_of"]) is not int
            or not 0 <= station["as_of"] <= now or not isinstance(station["external"], list)):
        raise ValueError("Station A report missing or stale")
    # Wallet work can block the station report while the radio thread
    # continues to publish. Never start or confirm from stale history.
    if now - station["as_of"] > 6:
        return pair, now, None
    verified = []
    for row in station["external"]:
        if not isinstance(row, dict):
            raise ValueError("Malformed external activity")
        if row.get("gateway_fee"):
            continue
        if (row["role"], row["state"]) in (("pay", "sent"), ("receive", "received")):
            if type(row["updated"]) is not int or not 0 <= row["updated"] <= station["as_of"]:
                raise ValueError("Invalid verification time")
            verified.append((row["updated"], row["state"]))
    return pair, now, verified


def read(*, external=False):
    conn = http.client.HTTPConnection("127.0.0.1", 8780, timeout=4)
    try:
        conn.request("GET", "/api/status")
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Monitor unavailable")
        payload = json.loads(response.read(2**20))
        return verified_snapshot(payload) if external else snapshot(payload)
    finally:
        conn.close()


def check(previous, current):
    for old, new in zip(previous, current):
        if (old["reconnects"] != new["reconnects"] or not 0 <= new["at"] - old["at"] <= 8
                or any(new[key] < old[key] for key in COUNTERS)):
            raise ValueError("Report gap, reconnect or counter reset")


def result(start, end):
    deltas = []
    for old, new in zip(start, end):
        if not old["idle"] or not new["idle"]:
            raise ValueError("A station was busy at a measurement boundary")
        deltas.append({key: new[key] - old[key] for key in COUNTERS})
    a, b = deltas
    matches = all(x["tx_"+unit] == y["rx_"+unit] for x, y in ((a, b), (b, a))
                  for unit in ("packets", "bytes"))
    return dict(a=a, b=b, counts_match=matches, transmissions=a["tx_packets"]+b["tx_packets"],
                bytes_sent=a["tx_bytes"]+b["tx_bytes"], combined_acks=a["bundled_acks"]+b["bundled_acks"],
                retries=a["retries"]+b["retries"])


def measure(seconds, *, until_verified=False, bursts=False):
    if until_verified:
        start, boundary, rows = read(external=True)
        if rows is None:
            raise ValueError("Stale initial activity")
    else:
        start = read()
    previous = quiet = start
    first_change = None
    intervals = []
    observed = None
    finish = seconds
    if not all(link["idle"] for link in start):
        raise ValueError("Wait for both stations to be idle")
    print("Measuring all link traffic, including background checks.", file=sys.stderr, flush=True)
    began = time.monotonic()
    while True:
        time.sleep(2)
        if until_verified:
            current, _, rows = read(external=True)
        else:
            current = read()
        check(previous, current)
        elapsed = time.monotonic() - began
        # Both stations must publish fresh, unchanged idle counters.
        changed = any(old[k] != link[k] for old, link in zip(previous, current) for k in COUNTERS)
        settled = not changed and all(old["idle"] and link["idle"] and link["at"] > old["at"]
                                      for old, link in zip(previous, current))
        if bursts:
            if changed and first_change is None:
                first_change = round(elapsed, 1)
            if settled and first_change is not None:
                counts = result(quiet, current)
                intervals.append(dict(first_change_s=first_change, idle_after_s=round(elapsed, 1),
                                      **{k: v for k, v in counts.items() if k not in ("a", "b")}))
                quiet, first_change = current, None
        if until_verified:
            # A stale confirmation or a same-second tie cannot establish a
            # new event. Never infer a payment from a balance or a radio ACK.
            if rows is None:
                if observed or elapsed >= seconds:
                    raise ValueError("Stale final activity")
                previous = current
                continue
            fresh = [row for row in rows if row[0] > boundary]
            if len(fresh) > 1 or (observed and fresh != [observed]):
                raise ValueError("Ambiguous external activity")
            # Settling the counters can outlast the requested payment window.
            # Never credit that grace period to a later verification.
            if observed is None and fresh and fresh[0][0] <= boundary + seconds:
                observed = fresh[0]
                finish = elapsed
                previous = current
                continue
        if elapsed >= finish and settled:
            summary = dict(seconds=round(elapsed, 1), **result(start, current))
            if until_verified:
                summary["verification"] = "verified" if observed else "timeout"
            if observed:
                summary.update(external_state=observed[1], observed_after_s=round(finish, 1))
            if bursts:
                summary["bursts"] = intervals
            return summary
        if elapsed >= finish + 15:
            raise ValueError("No fresh idle boundary")
        previous = current


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--until-verified", action="store_true",
                        help="Stop after a new verified external Ark event on A and an idle boundary")
    parser.add_argument("--bursts", action="store_true",
                        help="Show counter changes between quiet periods, including background traffic")
    args = parser.parse_args()
    if not 6 <= args.seconds <= 3600:
        parser.error("Choose 6 to 3600 seconds")
    try:
        summary = measure(args.seconds, until_verified=args.until_verified, bursts=args.bursts)
    except (KeyError, TypeError, ValueError, OSError, http.client.HTTPException):
        print("Measurement unavailable. Check freshness, session stability and idle reports.", file=sys.stderr)
        return 1
    print(json.dumps(summary))
    if summary.get("verification") == "timeout":
        print("No new verified external Ark event observed within the window. Check payment history.", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
