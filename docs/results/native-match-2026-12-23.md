# Faster proof matching in an offline benchmark

December 23, 2026 · [Aggregate data](native-match-2026-12-23.csv) · [Benchmark source](../../test/native/bench.py)

Moving the loop that finds matching runs of proof bytes into C saved about **25 ms of CPU time per synthetic mailbox reply**. Both C paths produced identical bytes to the Python encoder with stock zlib. The [station test](#station-auto-detection) below covers the later opt-in implementation, including local verification.

![Mean CPU time fell from 39.99 ms to 14.40 ms at the same 104,640 estimated data fragments](native-match-2026-12-23.svg)

## What the measurements support

- **Most of the gain came from C.** Mean encoding CPU time fell 63.8% in the portable build and 64.0% with automatic AVX2 selection. The 0.065 ms difference between them is too small to conclude that AVX2 reliably adds speed. The 95th percentile fell from 76.339 ms to 32.424 ms with automatic selection.
- **Keep stock zlib.** Switching to zlib-ng saved 1,656 bytes overall but changed 599 replies. Sixteen replies each needed one more estimated fragment and none needed fewer. Each reply crosses fragment boundaries independently.
- **Radio time remains unmeasured here.** Native matching saved zero fragments. Payment timing also includes radio airtime, retransmissions, upstream calls and wallet verification. The [gap search validation](mailbox-gaps-2026-12-23.md#larger-offline-validation) measures a separate change with a different baseline.

## How we tested

The Linux x86-64 run used Python 3.13.5, system zlib 1.3.1 and optional zlib-ng 2.3.3. Six worker processes each measured process CPU time inside the reply encoder. The test rotated variant order over 120 batches of 20 [synthetic patterns](../../test/mailbox_filter.py), starting at seed 94120800. Each run used fresh encoder and decoder caches populated with the same generated proof history, v3, 219-byte frames and slim headers. Fragment estimates exclude ACKs, loss and retries.

All 12,000 encodings decoded to the original input with the stock decoder. We also compared the opcode and exact encoded bytes against Python for each codec. The CSV uses `base` for Python with zlib, `ng` for Python with zlib-ng, `portable` for C with zlib, and `auto` and `auto_ng` for runtime selection with each codec. The 95th percentile uses the nearest rank.

The C code compares full anchors before accepting a match. It caps the hash table at 1 MiB and falls back to Python after 32 probes. The compiler can select AVX2 on supported x86-64 hosts. We forced the portable path on the same host. Other architectures still need testing. A separate boundary and collision test made 12,560 comparisons including six fallbacks. The standalone C replay passed AddressSanitizer and UndefinedBehaviorSanitizer.

## Portable gap search

**Current default** · [240 generated replies](portable-gaps-2026-12-23.csv) · [Portable source](../../gateway/native/match.c)

The station now loads a self-tested portable C library with `BM_CPU=auto`. Set `BM_CPU=off` to keep Python. Both choices work with an unchanged peer. The earlier AVX2 branch has been removed. The Python encoder still chooses which gaps to search. C looks up the selected 32-byte words in one pass over the source. Python checks each returned offset against the original bytes. If the table exceeds its probe budget or a match is invalid, Python repeats the search.

| Same-run variant | Mean CPU | Median | 95th percentile |
| --- | ---: | ---: | ---: |
| Python (`base`) | 54.22 ms | 55.12 ms | 107.73 ms |
| C matcher with Python gap scan (`ranges`) | 20.13 ms | 17.11 ms | 43.24 ms |
| C matcher with C gap scan (`auto`) | 15.93 ms | 15.92 ms | 27.82 ms |

The C scan saved 20.9% relative to the earlier portable matcher and 70.6% relative to Python. All three variants emitted the same 2,176,521 bytes and 10,446 estimated fragments. Each response decoded exactly. The isolated x86-64 station container used one CPU and 160 MiB of memory, no wallet or network access, 219-byte framing and 12 batches starting at seed 41904100. Four simulated hybrid TLS tests passed. These CPU timings exclude airtime and wallet operations.

The C routines also passed 16,384 gap lookups and 4,097 range checks under ARM64 emulation. No Raspberry Pi hardware timing was measured. The complete container still targets the pinned Linux x86-64 dependencies.

## Station auto-detection

This section records the earlier build at `ed39ba3` before portable gap search. The following settings and chart describe that experiment.

The updated station image includes a 24,008-byte shared library in the tested x86-64 build. `BM_CPU=off` keeps the Python encoder and never loads the library. With `BM_CPU=auto`, the station checks CPU support at startup and uses a self-test that includes duplicate ranges and embedded zeros. On supported x86-64 hosts the optimized routine uses AVX2 instructions. Other CPUs use portable C. A missing or unusable library leaves the station on Python. The operator cannot set a library path. No CPU information travels to the peer.

Before considering a native patch, the sender reconstructs the bytes using the same bounded Python routine as the receiver. An invalid or inexact result triggers a fresh Python encoding. The receiver still checks source age, size limits and both digests. No change to radio negotiation or message format is needed.

We ran [240 fresh synthetic replies](cpu-auto-2026-12-23.csv) on the lab VM in an isolated station container with one CPU, a 160 MiB memory limit, no wallet mounts and networking disabled. The station selected AVX2. All three variants produced exactly 2,176,521 bytes and 10,446 estimated data fragments. All 720 replies decoded correctly.

| Matcher | Mean CPU | Median | 95th percentile |
| --- | ---: | ---: | ---: |
| Python | 62.94 ms | 61.21 ms | 122.43 ms |
| Portable C | 23.41 ms | 19.23 ms | 49.02 ms |
| Auto on AVX2 | 23.67 ms | 19.31 ms | 49.23 ms |

Auto used **62.4% less encoding CPU time** than Python in this run. The two C variants were close. Hardware, load, sample and local verification differ from the first experiment. Compare variants within a run. No physical radio or payment time was measured.

Separate processes with the option off, auto enabled and the library removed produced identical opcodes, lengths, fragment counts and payload digests across 80 additional replies. Four simulated hybrid TLS exchanges passed. All 100 packing tests passed for each combination of `BM_CPU=off|auto` and `BM_LARGE_RPC=0|1`. Tests that check the 16 KiB boundary pin that limit explicitly.

## Reproduce the comparison

The current benchmark compares Python, C range matching and C range matching with native gap scanning. For the previous AVX2 comparison use the benchmark at `ed39ba3`.

From the repository root, use the [Python test dependencies](../testing.md#tests) and GCC on Linux. This smoke test runs one batch without zlib-ng. Leave CPU-specific compiler flags off so the portable path stays available.

```sh
mkdir -p output
gcc -O3 -std=c11 -fPIC -shared -Wall -Wextra -Werror -Wl,-z,relro,-z,now \
  gateway/native/match.c -o output/match.so
export PYTHONPATH=app:output/relay-libs:test BM_LARGE_RPC=1 BM_FRAME_BYTES=219
python3 test/native/equivalence.py
python3 test/native/bench.py >output/native.csv
python3 test/native/bench.py --rounds 12 --seed 41904100 >output/cpu-auto.csv
```

To compare all five variants, install the optional Python wheel in a separate directory. Only the installation step requires package access.

```sh
python3 -m pip install --no-deps --only-binary=:all: --target output/bench-libs zlib-ng==1.1.0
PYTHONPATH="output/bench-libs:$PYTHONPATH" python3 test/native/bench.py \
  --rounds 120 --workers 6 --zlib-ng >output/native-full.csv
```

Each output row represents one reply. Average the `_us` column for each variant and divide by 1,000 to get milliseconds. Sum its `_fragments` column for the chart. The `_changed` flag compares against stock Python with zlib. CPU results will vary with hardware and load.
