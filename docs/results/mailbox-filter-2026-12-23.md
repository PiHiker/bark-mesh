# One fewer fragment on 102 of 600 synthetic mailbox replies

December 23, 2026 · [Results by message pattern](mailbox-filter-2026-12-23.csv) · [Offline comparison](../../test/mailbox_filter.py)

We tested two changes to the encoder after the [gap search](mailbox-gaps-2026-12-23.md). The first checks bytes near each match before comparing larger slices. It preserved every encoded byte. The second tries filtered DEFLATE on competitive, compressible range patches. It keeps the existing result on ties. Both versions use the same decoder and proof checks.

| Full sample, 20 patterns with 30 messages each | Before | After |
| --- | ---: | ---: |
| Estimated reply data fragments | 26,250 | 26,148 |
| Encoded reply bytes | 5,461,820 | 5,447,171 |
| Mean encoding CPU time per reply | 69.01 ms | 64.82 ms |
| Replies successfully reconstructed | 600 | 600 |

The full sample saved **0.39% of data fragments**. Exactly 102 messages saved one fragment each. The other 498 kept the same bytes. The large-source pattern improved on 22 of 30 inputs and scattered matches on 19 of 30. All 30 examples with about 7 KiB of new tail data still took 35 fragments. Equally weighted synthetic patterns cannot predict the savings for a particular wallet.

## Verify the changes through TLS

We replayed **only the 102 improved pairs** using the Go hybrid TLS helper and simulated serial queues. Each exchange used a 120-byte synthetic request, followed by the original or revised encoded reply. We alternated which version went first by sample index. The original decoder reconstructed every reply with independently populated reference state.

| Selected pairs only | Before | After |
| --- | ---: | ---: |
| Measured reply data fragments | 3,724 | 3,622 |
| All transmissions in both directions | 4,213 | 4,093 |
| Retries during the exchanges | 0 | 0 |

All 102 saved a data fragment. Eighteen also saved an acknowledgement. The 120-transmission saving includes acknowledgements and excludes pairing. This was an offline simulation. It measured neither radio airtime nor payment speed.

## Method and reproduction

We compared the encoder before nearby-byte checks, the checks alone and the checks plus filtered DEFLATE. We rotated the order across batches and used process CPU time around encoding only. The checks alone averaged 63.14 ms. Trying filtered compression added about 1.68 ms, leaving a net 6.1% CPU reduction in this run. Several patterns were slower, including the two-round fixture. The [CSV](mailbox-filter-2026-12-23.csv) gives each mean. CPU timings depend on the machine and workload.

With the [offline dependencies](../testing.md#tests) installed, run from the repository root.

```sh
BM_FRAME_BYTES=219 BM_LARGE_RPC=1 PYTHONPATH=app:output/relay-libs:test python3 test/mailbox_filter.py > output/mailbox-filter.csv
```

The script uses seeds 88291000 through 88291599. It compares default and filtered DEFLATE under the same match search, checks exact reconstruction and rejects any changed output that fails to save a fragment. It reproduces the size comparison only. Each count assumes a 219-byte frame, an 8-byte slim header and 31 bytes for the application envelope and one unpadded TLS record. The script uses synthetic proof entries in memory. It needs no private configuration, wallet or radio.
