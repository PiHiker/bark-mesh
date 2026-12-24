# Fewer fragments for a mailbox reply with scattered matches

December 23, 2026 · [Two-radio data](mailbox-gaps-2026-12-23.csv) · [Offline results](mailbox-sweep-2026-12-23.csv)

![Two generated replies each fell from 62 to 36 data fragments](mailbox-gaps-2026-12-23.svg)

## Two physical radios

Two generated replies reused hundreds of short pieces of a cached proof. The previous decoder reconstructed both exactly. In the second run, each reply needed **36 data fragments instead of 62**, a 42% reduction. These are targeted examples of favorable inputs. They do not measure real payments.

| Run and example | Data fragments | All transmissions | Retries | Time to checked reply |
| --- | ---: | ---: | ---: | ---: |
| Closer spacing · 1 | 62 → 47 | 70 → 53 | 0 → 0 | 11.83 → 8.43 s |
| Closer spacing · 2 | 62 → 48 | 73 → 54 | 2 → 0 | 15.01 → 10.33 s |
| Spacing plus gap search · 1 | 62 → 36 | 70 → 44 | 0 → 2 | 10.41 → 7.34 s |
| Spacing plus gap search · 2 | 62 → 36 | 70 → 41 | 0 → 0 | 13.52 → 8.32 s |

Each run had its own control. We tested the control first on example 1 and last on example 2. Total transmissions include the 152-byte synthetic request, ACKs and retries. Two missing receptions in each run triggered retransmissions, once on the control and once on the new encoder. Timing starts at the request on Station A and ends after checking the reconstructed bytes. It excludes pairing, upstream services, wallet work and the final idle wait.

Two stock Meshtastic 2.8.3 Alpha radios used Short Turbo, zero hops, 219-byte frames, slim headers, hybrid TLS and windows of 16 and 12. Test containers had no network route or wallet mounts. Each side received the same synthetic in-memory source. The two examples use the first two eligible seeds from the first sweep, 1370001 and 1370002.

## How the search works

1. The earlier encoder probed large sources every 16 bytes. For sources up to 128 KiB, it can now check every 8 bytes within the existing 16,384-entry budget. Sources above 128 KiB and up to 256 KiB retain 16-byte spacing.
2. Short matching pieces can still fall between probes. The second change uses the unmatched pieces of the reply to build a reverse index, then scans the source once. It preserves existing matches. A single unmatched tail skips this step. The index holds at most 16,384 keys and runs after the previous index has been released.
3. The sender keeps a replacement only when it saves a whole estimated data fragment. Replies use the same range instructions, digest checks and decoder. The extra search is limited to the sparse path for large pure mailbox replies up to 64 KiB. It adds no radio requests.

## Offline checks

Each comparison used 252 independent synthetic inputs from `test/day_sweep.py`. The CSV gives each family's first seed and number of consecutive cases. Both versions encoded every input and the earlier decoder checked the full result. Fragment estimates assume one unpadded TLS record and 211 data bytes per frame. For larger messages actual record boundaries can add overhead.

| Change | Replies with fewer fragments | Unchanged | More | Estimated fragments on 96 scattered inputs | Mean CPU on those inputs |
| --- | ---: | ---: | ---: | ---: | ---: |
| Closer spacing | 50 | 202 | 0 | 5,819 → 5,152 | 45.8 → 46.8 ms |
| Gap search after closer spacing | 96 | 156 | 0 | 5,165 → 3,513 | 49.4 → 70.2 ms |

The two comparisons used different seeds. The 156 other examples in each covered 13 patterns, including new random bytes, repeated tails, reordered blocks and multiple rounds. **Neither change reduced the case with about 7 KiB of new bytes.** The counts reflect the test mix. The frequency of reusable pieces in live payments remains unknown.

After deployment, four public Signet round-time queries over the two radios and Tor used 13 transmissions and 393 BarkMesh bytes with no retries or reconnections. This verifies the route. Those queries do not exercise mailbox compression.

## Larger offline validation

We generated 583,720 synthetic replies across 20 patterns, reserving every fifth batch for validation. The baseline already used closer spacing. The experiment compared three ways to find 32-byte matches in a cached source. A reply qualified if the baseline used a fresh range result larger than eight data fragments and the raw reply was over 16 KiB and at most 64 KiB. The unchanged decoder checked the reconstructed bytes.

Of 116,740 reserved replies, 99,229 qualified. They took 4,784,884 estimated data fragments with the baseline. We counted each candidate directly, including regressions.

| Where to search | Data fragments | Replies with fewer | Replies with more |
| --- | ---: | ---: | ---: |
| Whole reply | 4,042,627 | 25,618 | 11,902 |
| Ends of unmatched regions | 4,784,232 | 653 | 1 |
| Throughout unmatched regions | 3,953,160 | 25,620 | 0 |

Searching throughout the gaps saved **17.38% of eligible validation fragments**. The corresponding reduction on the 396,933 eligible search inputs was 17.36%. The estimate describes an experimental search against the earlier encoder. The current implementation also skips some cases to control CPU use. These results cannot predict a live payment time or be added to the two-radio savings above.

The [aggregate data by family](gap-holdout-2026-12-23.csv) labels the three candidates `target`, `edge` and `gaps`. To reproduce the percentage, filter for `holdout` and `gaps`, sum each fragment column and divide the difference by the sum of `base_fragments`. Baseline rows include all replies. Candidate CPU columns cover the additional search only.
