"""Offline synthetic CPU comparison. See docs/results/native-match-2026-12-23.md."""
import argparse
import contextlib
import csv
import io
import multiprocessing
import sys
import time
import zlib
from types import SimpleNamespace
from unittest.mock import patch

import arkrelay as relay
import fast
import mailbox_filter as fixtures


def cache(entries):
    recent = relay.RecentRegistrations()
    recent.store = object()
    for entry in entries:
        recent.remember(entry, persist=False)
    return recent, dict(protocol=3, mailbox_sources=recent.mailbox_sources(), compact=True)


def case(spec):
    family, seed, index, modes = spec
    raw, entries = fixtures.fixture(family, seed)
    outputs = {}
    split = index % len(modes)
    for mode in modes[split:] + modes[:split]:
        codec = zlib
        if mode.endswith("ng"):
            from zlib_ng import zlib_ng as codec
        matcher = {"auto": fast.auto, "auto_ng": fast.auto, "ranges": fast.ranges}.get(mode)
        encoder, args = cache(entries)
        decoder, rx = cache(entries)
        link = SimpleNamespace(slim=True, session_proofs=True)
        with relay.radio_encoding(link), contextlib.redirect_stdout(io.StringIO()):
            with patch.object(relay, "MATCHER", matcher), patch.object(relay, "zlib", codec):
                start = time.process_time_ns()
                op, wire = relay.encode_reply(relay.READ, raw, encoder, **args)
                elapsed = (time.process_time_ns() - start) // 1000
            # Always decode with the original Python code and system zlib.
            if relay.decode_reply(relay.READ, op, wire, decoder, **rx) != raw:
                raise ValueError(f"Decode mismatch on {family} {seed} {mode}")
            outputs[mode] = op, wire, relay.fragments(len(wire)), elapsed

    row = [family, seed]
    for mode in modes:
        op, wire, count, elapsed = outputs[mode]
        ref = "ng" if mode.endswith("ng") else "base"
        if (op, wire) != outputs[ref][:2]:
            raise ValueError(f"Native patch mismatch on {family} {seed} {mode}")
        row.extend([len(wire), count, elapsed, int((op, wire) != outputs["base"][:2])])
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--seed", type=int, default=94120800)
    parser.add_argument("--zlib-ng", action="store_true")
    args = parser.parse_args()
    if relay.CHUNK != 203 or relay.RPC_LIMIT != 131072:
        parser.error("Set BM_FRAME_BYTES=219 and BM_LARGE_RPC=1")
    if args.workers < 1 or args.rounds < 1:
        parser.error("Choose positive worker and round counts")
    modes = ["base", "ranges", "auto"]
    if args.zlib_ng:
        from zlib_ng import zlib_ng
        modes = ["base", "ng", "ranges", "auto", "auto_ng"]
        print("zlib-ng", zlib_ng.ZLIBNG_RUNTIME_VERSION, file=sys.stderr)
    print("Native matcher", fast.auto.name, file=sys.stderr)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    fields = ("bytes", "fragments", "us", "changed")
    writer.writerow(["family", "seed"] + [m+"_"+field for m in modes for field in fields])
    cases = ((f, args.seed+i*len(fixtures.FAMILIES)+j, i, modes)
             for i in range(args.rounds) for j, f in enumerate(fixtures.FAMILIES))
    with multiprocessing.get_context("fork").Pool(args.workers) as pool:
        for row in pool.imap(case, cases):
            writer.writerow(row)


if __name__ == "__main__":
    main()
