"""Check exact range instructions on synthetic data, including fallback cases."""
import random
from unittest.mock import patch
from collections import Counter

import arkrelay as relay
import fast


def make_cases():
    rng = random.Random(12041223)
    for size in (0, 1, 31, 32, 33, 63, 64, 65, 127, 128, 129, 4095, 65535, 65536,
                 65537, 131072, 131073, 262144, 262145, 524288):
        source = rng.randbytes(size)
        yield source, source
        yield source[-105:] + source[:170], source
        yield b"x"*size, b"x"*size
        yield b"z"*size, b""
    for _ in range(1500):
        source = rng.randbytes(rng.randrange(1, 2500))
        if rng.randrange(2):
            source = (source[:rng.randint(1, 250)]*100)[:2000]
        body = bytearray()
        for _ in range(rng.randint(1, 15)):
            off = rng.randrange(len(source))
            body += rng.randbytes(rng.randint(0, 22)) + source[off:off+rng.randint(0, 180)]
        yield bytes(body), source
    # Distinct anchors with identical sampled words exceed the probe limit.
    pattern = b"".join(bytes(20)+i.to_bytes(8, "big")+bytes(4) for i in range(60))
    yield pattern, pattern


def main():
    stats = Counter()

    class CheckNative:
        def __init__(self, matcher, expected):
            self.matcher = matcher
            self.expected = expected

        def encode(self, *args):
            result = self.matcher.encode(*args)
            if result is None:
                stats["fallback"] += 1
            elif result != self.expected:
                # Check before local reconstruction could mask an error by
                # discarding this patch in favor of the Python result.
                raise AssertionError("Unexpected native range instructions")
            return result

    for data, source in make_cases():
        for opts in ({}, dict(stride=32), dict(stride=32, half_step=True), dict(stride=32, dense=True)):
            try:
                with patch.object(relay, "MATCHER", None):
                    original = relay.range_patch(data, source, **opts)
            except ValueError:
                continue  # Unsupported size for this indexing method.
            with patch.object(relay, "MATCHER", CheckNative(fast.auto, original)):
                actual = relay.range_patch(data, source, **opts)
            if actual != original:
                raise ValueError("Range instruction mismatch")
            stats["comparisons"] += 1
    if not stats["fallback"]:
        raise ValueError("Expected a bounded fallback")
    print(dict(stats))


if __name__ == "__main__":
    main()
