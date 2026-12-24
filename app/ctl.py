"""Use inside a station container. Check the network before submitting.

  python3 ctl.py status | sync | probe
  python3 ctl.py chat "short message"
  python3 ctl.py (gift | send | request) SATS [MINUTES]
  python3 ctl.py (pickup | approve | resend | check-receipt) FULL_ID
  python3 ctl.py refresh-info | refresh --delegate-all | refresh-status
  python3 ctl.py btc-address | btc-status | btc-scan (Bitcoin only)
  python3 ctl.py btc-sync (may resume pending operations wallet-wide)
  python3 ctl.py btc-review ark|bitcoin ADDRESS SATS | btc-pay TICKET
  python3 ctl.py ln-invoice SATS | ln-review INVOICE | ln-pay TICKET
  python3 ctl.py ln-status | ln-sync (wallet-wide sync, Mainnet needs --confirm-mainnet)
  python3 ctl.py receive-address | check-external
  python3 ctl.py review-send ARK_ADDRESS SATS | confirm-send TICKET
  python3 ctl.py confirm-gateway-fee FEE_TICKET
  python3 ctl.py debit-review bitcoin|ark|lightning
  python3 ctl.py debit-abandon TICKET --verified-unpaid [--confirm-mainnet]
  python3 ctl.py external --abandon   (Signet only, after manual review)
  python3 ctl.py peer --abandon FULL_ID   (Signet only, after manual review)
  python3 ctl.py refresh --abandon   (clear review only when all inputs are free)

Append --confirm-mainnet to a Mainnet spend or delegated refresh.

An error or timeout may follow a successful debit. Check status on both sides
and sync before taking any other action. Never retry by creating a new ID.
"""
import json
import os
import socket
import sys
import time


def station_summary(side, report, now):
    """Format public telemetry only. Link and wallet reports have independent ages."""
    if not report:
        return side.upper()+"  no report"
    def number(value, suffix=""):
        return str(value)+suffix if type(value) in (int,float) else "?"
    def age(when, limit):
        if type(when) is not int or now < when:
            return "unknown age"
        elapsed = now-when
        return ("stale " if elapsed >= limit else "")+str(elapsed)+"s ago"
    def label(value, allowed):
        return value if value in allowed else "unknown"
    link = report.get("transport") or {}
    info = report.get("renewal") or {}
    mode = label(link.get("role"),("offline","gateway","direct"))
    status = label(link.get("status"),("hybrid","pairing","down"))
    state = label(info.get("state"),("idle","submitting","pending","checking","renewed","scheduled","partial","changed",
                                     "rejected","review","abandoned","expired"))
    if state == "partial":
        state += " ("+number(info.get("uncovered"))+" uncovered)"
    if state == "scheduled":
        state += " at block "+number(info.get("scheduled_height"))
    if info.get("auto_enabled") is True:
        state += " (auto enabled)"
    unresolved = sum(p.get("state") in ("uncertain","submitted","recovering","sending","claiming")
                     for group in ("payments","external") for p in report.get(group,[]))
    return (f"{side.upper()}  {mode}  {status} ({age(link.get('at'),12)})"
            f"  TX {number(link.get('tx_packets'))}  RX {number(link.get('rx_packets'))}"
            f"  retries {number(link.get('retries'))}  reconnects {number(link.get('reconnects'))}"
            f"  protocol {number(link.get('protocol'))}"
            f"  {number(link.get('frame_bytes'),' B')}  ACK window {number(link.get('ack_window'))}"
            f"  oversized RX {number(link.get('oversized_frames'))}"
            f"  {number(link.get('rssi'),' dBm')}  SNR {number(link.get('snr'),' dB')}\n"
            f"   {('relay only' if report.get('relay_only') is True else number(report.get('balance'),' sats'))} ({age(report.get('as_of'),16)})"
            f"  pending round {number(report.get('pending_round'))}  renewal {state}"
            f"  recorded expiry {number(info.get('new_expiry') or info.get('expiry'))}"
            f"  unresolved in report {unresolved}  pending debits {number(report.get('pending_debits'))}")


def main(args):
    if args == ["--reports"]:
        from dashboard import read_side
        from routes import network, egress
        print(network(),egress(),"| last reports only")
        now = int(time.time())
        for side in "ab":
            print(station_summary(side,read_side(side),now))
        return
    if not args or args == ["--help"]:
        print(__doc__)
        return
    with socket.socket(socket.AF_UNIX) as client:
        timeout = 620 if os.environ.get("LINK_MODE") == "hybrid" else 75
        client.settimeout(2140 if os.getenv("BM_LARGE_RPC") == "1" else timeout)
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
