# What happens if an acknowledgement goes missing?

December 23, 2026 · Local simulation, 16/12 windows · [Comparison data](retry-comparison.csv)

Each of three experiments used a different set of 215,040 confirmation cases after 107,520 exploratory cases. Compare rows within their own experiment. These are deliberately difficult links. They do not predict the percentage of real payments that will complete. The [physical follow-up](short-turbo-recovery-2026-12-23.md) used a separate set of synthetic messages.

| Retry policy | Completion | Within 60 s | Recovered vs standard | Lost vs standard | Frame change |
| --- | ---: | ---: | ---: | ---: | ---: |
| Standard, first comparison | 87.98% | 70.46% | — | — | — |
| Repeated early probes | 82.99% | 79.66% | 569 | 11,298 | −3.59% |
| Only the first timeout shorter | 86.96% | 78.95% | 1,025 | 3,214 | −0.47% |
| Longer initial wait to tolerate jitter | 87.39% | 76.22% | 714 | 1,988 | −0.49% |
| Standard, final comparison | 87.81% | 70.46% | — | — | — |
| One confirmed gap only | 88.69% | 70.59% | 1,891 | 0 | +1.05% |
| At most one extra fragment | 91.60% | 70.84% | 8,153 | 0 | +4.57% |
| Full sixth attempt | 92.23% | 70.93% | 9,508 | 0 | +5.36% |

**Why the aggressive timer failed.** In the first comparison, all 11,298 regressions occurred in the timed-outage model. In a separate 16-fragment example with 20 seconds of complete silence, the current timer delivered in 22.82 s. Repeated early probes left no attempt to fill the gaps after the receiver finally responded. The aggressive timer appeared to send fewer frames partly because it stopped failed transfers earlier.

**Reserving later retries.** A second experiment put the next probe back near the standard deadline if the first early probe went unanswered. With five attempts, 2,057 current successes were lost and 794 cases recovered. Granting one extra attempt after silence rescued 7,248 cases but still lost 905.

**A narrow last retry.** In the last comparison all previously successful cases took the same time as before. Only failed windows could spend a sixth attempt. Retrying a single pending fragment recovered about 86% of the full sixth attempt's gains. Extra frames include later data from transfers that would otherwise stop early. The model cannot predict how that extra airtime might affect other users, and gives no guarantee on a deployed radio. The physical follow-up checked for duplicate delivery.

**Reading the CSV.** Each set includes an overall row and a breakdown by independent drops, burst loss, queue pressure, outages and jitter. Each model gives equal weight to seven nominal loss rates from 0% to 20% and six traffic patterns. The paired time saving is measured in seconds for transfers completed by both policies. Timing excludes Tor, pairing, wallet work and settlement. The unit of recovery is a radio transfer. Never retry a payment because a radio acknowledgement was lost.
