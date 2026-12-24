# Radio retry and window simulation

December 23, 2026 · [All 22 policies and link models](transport-2026-12-23.csv)

![Transport completion and the 60-second target](transport-2026-12-23.svg)

**Keep the current 16/12 windows and normal timers.** No shortlisted setting consistently improved speed and completion across the five link models. These are simulated stress cases, separate from the physical Long Fast test.

| Policy | Completed | Completed by 60 s | Paired time saved | Frames per case | Retransmits per case |
| --- | ---: | ---: | ---: | ---: | ---: |
| Current A16/B12 | 87.964% | 70.48% | +0.00 s | 78.75 | 6.62 |
| Fixed 15/15 | 87.986% | 70.98% | +0.91 s | 78.41 | 7.00 |
| Adaptive steps | 88.077% | 69.52% | -4.48 s | 80.30 | 6.67 |
| 16/16 with early probes | 83.305% | 80.25% | +16.77 s | 75.90 | 7.08 |

Time saved compares the same cases where both policies finished. Negative values mean slower transfers. The 60-second column includes all attempts in its denominator. Frame and retransmission counts include failures. Abandoning a transfer early can reduce the reported frame count.

## What changed

- **Fixed 15/15** gained just 0.022 percentage points of overall completion. It was 2.74 seconds slower on matched successes under queue pressure, where completion also fell from 90.00% to 89.05%.
- **Adaptive steps** started at 16/12, reduced a window by two after retries and grew it by two after consecutive clean windows. It gained 0.113 percentage points of completion but cost 4.48 seconds per matched success.
- **Early probes at 16/16** made the 60-second target more often but reduced completion during outages from 88.67% to 64.90%. Across the full held-out set the policy gained 1,589,684 successes and lost 4,159,493 others compared with the current settings.

## How to interpret the study

Across 82,082 rounds, 16 seeds per round and 210 cases per seed, 275,795,520 synthetic scenarios were each evaluated under 22 policies. This produced 6,067,501,440 policy runs. Every fifth round was reserved for evaluation, yielding 55,157,760 held-out scenarios per policy. Selection used the other rounds. Within each family the scorer prioritized completion, followed by completion by 60 seconds, matched time saved and then fewer frames.

The model equally weights six traffic patterns, seven nominal loss rates (0, 1, 3, 5, 10, 15 and 20%) and five conditions (independent loss, burst loss, queue pressure, temporary outage and jitter). Nominal rates are inputs. Queue pressure and outages can cause additional losses. Common seeds match scenarios, but changing the number or timing of packets can change which packets are lost.

The five-attempt baseline waits 10 seconds for one unconfirmed fragment and 20 seconds for more than one, per attempt. An early probe uses a shorter deadline based on pending fragments, followed by backoff. Each link uses assumed airtime and acknowledgement timing. This model ends at the last radio acknowledgement. It excludes real RF propagation, repeater contention, connection setup, slim ACK piggybacking, Tor, wallet processing and settlement. Completion percentages are not predictions of real payment success.

A [follow-up experiment](retry-notes.md) kept those timers and varied the retry budget. The [Short Turbo radio test](short-turbo-recovery-2026-12-23.md) checked one extra fragment under controlled loss.
