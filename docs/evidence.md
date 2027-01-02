# What BarkMesh has demonstrated

BarkMesh tests whether a Bitcoin wallet can stay on a device with no Internet route while a paired gateway relays the calls needed for Ark payments. The wallet still needs a working two-way radio path, a reachable gateway and upstream services. The gateway can read relayed data. The [protocol](../PROTOCOL.md) describes what each participant sees.

## Mainnet results on stock radios

We initialized a fresh wallet through the radio gateway, received 21 sats and sent them back. The gateway ran without a wallet. After that first round trip, we measured eight separate Ark payments using the Short Turbo preset on nearby radios with stock Meshtastic 2.8.3 Alpha firmware.

**Four sends took 6.1–24.5 seconds** from approval to a debit in the sending wallet. We also verified four incoming payments. Each row below pairs a send and a separate receive under the same setup. A dash means that timer was not used.

| Setup | Send to local debit | Inbox check to credit | Gateway alert to credit |
| --- | ---: | ---: | ---: |
| Initial | 24.5 s | 51 s | — |
| Reused session | 15.6 s | 19 s | — |
| Mailbox watch | 15.4 s | — | ≈20 s |
| Shared proof data | 6.1 s | — | ≈6 s |

These are individual observations. The send timer measures only the local debit. It cannot tell us when the recipient received the funds. The receive timers exclude the wait for a check or alert. The last run changed both proof reuse and the gateway’s acknowledgement window, so the data cannot isolate their individual effects.

[Raw measurements and retries](results/short-turbo-mainnet.csv) · [Earlier Medium Fast runs](results/mainnet-timing.csv) · [Recalculate the results](#recalculate-from-the-repository)

## Try it without a wallet

1. Run `make check` with Python 3.13 and SQLite. Then follow the [simulated 10 sat payment](setup.md#verify-your-first-simulated-payment). Look for **Verified**, with 1,010 sats on A and 990 on B. No radios, funds or network access are needed.
2. Inspect the [debit journal](../app/engine.py), [submission tests](../test/test_send_boundary.py) and [security boundaries](../SECURITY.md). A lost radio acknowledgement must never authorize a second wallet payment.
3. Follow the [full offline test instructions](testing.md#tests) for a simulated serial link and the actual TLS helper. The initial dependency installation may need Internet access. For the next experiments, see the [roadmap](../ROADMAP.md).

## Evidence by question

| Question | Recorded observation | Limit of the evidence |
| --- | --- | --- |
| Can Station A start with only a radio route? | [One fresh Mainnet wallet](results/history.md#mainnet-wallet-initialization-over-two-radios) initialized in 98.4 seconds after pairing. A received and returned 21 sats. The return recovered from a USB interruption. | An empty-wallet scan does not measure recovery of a used wallet. The owner recorded this outcome. It has no independent replication here. |
| How long did peer payments take? | [18 paired Signet transfers](results/payments.csv) from offer to verification by both stations. Median 37 s on Medium Fast (14) and 112.5 s on Long Fast (4). | Close-range tests with different acknowledgement settings. [Four later trials](results/renewal-payments.csv) included 61 s and 67 s returns. |
| Can a wallet receive promptly after a wakeup? | In [four Short Turbo Signet observations](results/signet-2026-12-22.csv), Ark took 5.353 s from wake to credit and 7.901 s from send submission to local debit. Lightning took about 28 s and 51 s on its own settlement clocks. | One observation per direction and rail. Receive timing omits the wait before wakeup. Sender timing does not measure remote collection. |
| Can A pay a Lightning invoice on Mainnet? | [One 21-sat send](results/README.md#mainnet-lightning-send) reached `paid` 24.906 s after submission. Bark recorded one 41-sat debit including a 20-sat fee. | The operator confirmed recipient credit separately. Only the sender was timed. |
| Can A receive Lightning on Mainnet? | [Three invoices settled](results/README.md#mainnet-lightning-receive). The automatic check took 54.872 s from alert handling. | The manual sync took 66.33 s on a different payment. One receipt had no timing. We did not record when the payer sent funds. |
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
for p in rows("lightning-mainnet"):
    if p["direction"] == "send":
        assert int(p["amount_sats"]) + int(p["fee_sats"]) == int(p["debit_sats"])
    duration = p["elapsed_s"] + " s" if p["elapsed_s"] else "unmeasured"
    print("Mainnet Lightning", p["direction"], p["start"], "→", p["end"], duration)
payments = rows("payments")
for preset in ("Medium Fast", "Long Fast"):
    times = [int(p["offer_s"]) for p in payments if p["preset"] == preset]
    print(preset, len(times), "transfers, median seconds", median(times))
for p in rows("signet-2026-12-22"):
    print("Signet", p["rail"], p["direction"], p["start"], "→", p["end"], p["seconds"], "s")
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
