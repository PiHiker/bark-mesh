"""Reproduce the synthetic mailbox fragment comparison without wallet or radio I/O."""
import contextlib
import csv
import io
from random import Random
import sys
from types import SimpleNamespace
from unittest.mock import patch
import zlib

import arkrelay as relay
import day_sweep
from vtxocache import Outputs

FAMILIES = day_sweep.FAMILIES + ("short", "sparse", "broad", "suffix", "reused", "prefix")


def fixture(family, seed):
    if family in day_sweep.FAMILIES:
        return day_sweep.fixture(family, seed)
    rng = Random(seed)
    source = rng.randbytes(rng.randint(70000, 245000))
    if family in ("suffix", "prefix"):
        known = source[:30000]
        extra = rng.randbytes(rng.randint(6500, 7700))
        body = known + extra if family == "suffix" else extra + known
    else:
        bounds = {"short": (32, 40), "broad": (45, 90), "sparse": (25, 57), "reused": (32, 33)}
        parts = []
        for i in rng.sample(range(len(source)-100), 670):
            parts.append(source[i:i+rng.randint(*bounds[family])])
            parts.append(rng.randbytes(rng.randint(1, 7)))
        body = b"".join(parts)
    mail = relay.Mailbox()
    mail.messages.add(checkpoint=seed+1).arkoor.vtxos.append(body)
    return mail.SerializeToString(), [Outputs(vtxos=[source]).SerializeToString()]


def encode(raw, entries, strategy):
    cache = relay.RecentRegistrations()
    cache.store = object()  # Allow combined entries without persistent storage.
    for entry in entries:
        cache.remember(entry, persist=False)
    options = dict(protocol=3, mailbox_sources=cache.mailbox_sources(), compact=True)
    with patch.object(zlib, "Z_FILTERED", strategy), contextlib.redirect_stdout(io.StringIO()):
        op, wire = relay.encode_reply(relay.READ, raw, cache, **options)
        if relay.decode_reply(relay.READ, op, wire, cache, **options) != raw:
            raise ValueError("Mailbox reconstruction failed")
    return relay.fragments(len(wire)), len(wire), op, wire


def main():
    if relay.CHUNK != 203 or relay.RPC_LIMIT != 131072:
        raise SystemExit("Set BM_FRAME_BYTES=219 and BM_LARGE_RPC=1")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("family", "seed", "baseline_frames", "both_frames", "baseline_bytes", "both_bytes"))
    with relay.radio_encoding(SimpleNamespace(slim=True, session_proofs=True)):
        for i in range(600):
            family, seed = FAMILIES[i % len(FAMILIES)], 88291000+i
            raw, entries = fixture(family, seed)
            old = encode(raw, entries, zlib.Z_DEFAULT_STRATEGY)
            new = encode(raw, entries, zlib.Z_FILTERED)
            if new != old and new[0] >= old[0]:
                raise ValueError(f"Changed output without saving a fragment in {family} {seed}")
            writer.writerow((family, seed, old[0], new[0], old[1], new[1]))


if __name__ == "__main__":
    main()
