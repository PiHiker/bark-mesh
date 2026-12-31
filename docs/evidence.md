# What BarkMesh has demonstrated

BarkMesh tests whether a Bitcoin wallet can stay on a device with no Internet route while a paired gateway relays the calls needed for Ark payments. The wallet still needs a working two-way radio path, a reachable gateway and upstream services. The gateway can read relayed data. The [protocol](../PROTOCOL.md) describes what each participant sees.

## Review without a wallet

1. Run `make check` with Python 3.13 and SQLite. Then follow the [simulated 10 sat payment](setup.md#verify-your-first-simulated-payment). Both balances should reconcile. No radios, funds or network access are needed.
2. Inspect the [debit journal](../app/engine.py), [recovery tests](../test/test_recovery.py) and [security boundaries](../SECURITY.md). A lost radio acknowledgement must never authorize a second wallet payment.
3. Follow the [full offline test instructions](testing.md#tests) for a simulated serial link and the actual TLS helper. The initial dependency installation may need Internet access. These tests do not establish field reliability.

## Evidence by question

| Question | Recorded observation | Limit of the evidence |
| --- | --- | --- |
| Can Station A start with only a radio route? | [One fresh Mainnet wallet](results/history.md#mainnet-wallet-initialization-over-two-radios) initialized in 98.4 seconds after pairing. A received and returned 21 sats. The return recovered from a USB interruption. | An empty-wallet scan does not measure recovery of a used wallet. The owner recorded this outcome. It has no independent replication here. |
| How long did peer payments take? | [18 paired Signet transfers](results/payments.csv) from offer to verification by both stations. Median 37 s on Medium Fast (14) and 112.5 s on Long Fast (4). | Close-range tests with different acknowledgement settings. [Four later trials](results/renewal-payments.csv) included 61 s and 67 s returns. |
| Can a wallet receive promptly after a wakeup? | In [four Short Turbo Signet observations](results/signet-2026-12-22.csv), Ark took 5.353 s from wake to credit and 7.901 s from send submission to local debit. Lightning took about 28 s and 51 s on its own settlement clocks. | One observation per direction and rail. Receive timing omits the wait before wakeup. Sender timing does not measure remote collection. |
| How fast were the [eight Short Turbo Mainnet payments](results/short-turbo-mainnet.csv)? | Four sends took **24.5, 15.6, 15.4 and 6.1 s** from confirmation to local debit. Two receives took **51 and 19 s** from inbox check to credit. Two more took **about 20 and 6 s** from gateway alert to credit. | One payment per direction per setup. The receive timers exclude any wait before the check or alert. Cache state and acknowledgement settings changed. |
| Can B relay without its own wallet? | In a [Signet test with Tor stream isolation](results/README.md#signet-with-separate-tor-streams), A verified a credit 26.38 s after requesting funds and recorded a separate debit 6.17 s after confirmation. | The receive included a manual check. We observed distinct local connections. Tor circuit IDs and the recipient’s return credit were unverified. |
| What happens with larger proofs? | [Two Medium Fast Mainnet observations](results/mainnet-timing.csv) took 458 s from inbox check to credit and 362 s from submission to local debit. | Different payloads and settings. A fast Signet sample cannot predict Mainnet latency. |
| Does the gateway try a backup Tor proxy? | [23 of 24 Signet connection checks](results/README.md#when-the-first-tor-proxy-is-unavailable) completed TLS through the backup. One chain connection failed. | We injected the first connection error and used a live backup. No payment was in flight. |
| Can the gateway detect a broken connection after a restart? | In a [Docker restart drill](testing.md#gateway-restart-drill), verification detected stale networks in both wallet configurations. After recreating the affected containers, all four routes worked through a simulated backup proxy. | Real Docker networks, simulated wallet listeners, radio reports and proxy responses. No funds moved. |
| Can A maintain expiring funds? | [One automatic Signet renewal](results/history.md#automatic-renewal-over-two-radios) replaced nine outputs and advanced earliest expiry by 135 blocks. | Mainnet renewal remains unverified. Monitoring and independent recovery are still required. |
| Does compression help? | [Two constructed mailbox replies](results/mailbox-gaps-2026-12-23.md) each fell from 62 to 36 data fragments over physical radios. | The payloads deliberately contained reusable data. The count excludes acknowledgements and retries. No funds moved. |
| Did a radio actually forward through another node? | [Nine Long Fast exchanges](results/long-fast-hops-2026-12-23.md) all arrived directly. Two relays worked in simulation. | Allowing extra hops does not prove they occurred. Range and physical multi-hop payment reliability remain open. |

## Recalculate from the repository

Run this from the repository root. It uses only the Python standard library and the redacted measurements. This checks arithmetic. It cannot independently authenticate the original experiments.

```sh
python3 - <<'PY'
import csv
from pathlib import Path
from statistics import median

def rows(name):
    with (Path("docs/results") / (name + ".csv")).open(newline="") as stream:
        return list(csv.DictReader(stream))

for p in rows("short-turbo-mainnet"):
    prefix = "≈" if p["receive_precision"] == "approximate" else ""
    print(p["stage"], "send to local debit", p["send_to_debit_s"], "s,",
          p["receive_start"], "to credit", prefix + p["receive_to_credit_s"], "s")
payments = rows("payments")
for preset in ("Medium Fast", "Long Fast"):
    times = [int(p["offer_s"]) for p in payments if p["preset"] == preset]
    print(preset, len(times), "transfers, median seconds", median(times))
for p in rows("signet-2026-12-22"):
    print(p["rail"], p["direction"], p["start"], "to", p["end"], p["seconds"], "s")
trials = rows("mailbox-gaps-2026-12-23")
for case in ("1", "2"):
    pair = {r["encoder"]: int(r["reply_fragments"]) for r in trials
            if r["trial"] == "gaps" and r["example"] == case}
    print("Example", case, "fragment reduction", f"{1-pair['gaps']/pair['base']:.1%}")
hops = rows("long-fast-hops-2026-12-23")
print("Exchanges with a relay", sum(int(r["request_relays"]) + int(r["reply_relays"]) > 0
                                     for r in hops), "of", len(hops))
PY
```

## What a replication should report

Record the software revision, firmware, radio preset, frame size, window, hop observation, cache state and pairing status. Count every started trial, including timeouts and unresolved outcomes. Keep first attempts separate from later recovery. Record local debit and recipient credit separately. Publish aggregate times, retries and transmissions. Remove identifiers, locations, endpoints and wallet data using the [privacy checklist](../SECURITY.md#before-sharing-a-report).
