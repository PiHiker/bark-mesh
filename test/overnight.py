"""Offline synthetic mailbox sweep. See --help. No wallet, network or disk proof inputs."""
import argparse
import contextlib
import hashlib
import io
import itertools
import json
import lzma
import multiprocessing as mp
import os
from pathlib import Path
import random
import resource
import time
import zlib

import arkrelay as r
from vtxocache import Outputs

FAMILIES = ("tail", "warm", "striped", "rounds", "reorder", "cold", "mixed", "repeat")


def digest(data):
    return hashlib.sha256(data).digest()


def fixture(family, seed):
    rng = random.Random(seed)
    new = rng.randbytes
    pools = [new(30500), new(15500), new(16600), new(10700)]
    if family == "cold":
        pools, body = [], new(37760)
    elif family == "rounds":
        body = pools[2]+new(480)+pools[1]+new(1200)
    elif family == "striped":
        parts = [new(rng.randint(20, 62)) for _ in range(800)]
        pools[0] = b"".join(parts)
        body = b"".join(p+new(1) for p in parts)
    elif family == "reorder":
        parts = [new(rng.choice([33, 48, 65, 112])) for _ in range(480)]
        pools[0] = b"".join(parts)
        rng.shuffle(parts)
        body = b"".join(parts)+new(500)
    elif family == "mixed":
        # 7 KiB of edits, partly present elsewhere in the cache.
        body = pools[0]+pools[2][:5600]+new(1500)
    elif family == "repeat":
        part = new(1700)
        body = pools[0]+part*4+new(800)
    else:
        body = pools[0]+new((7120 if family == "tail" else 1500)+rng.randint(-48,48))
    mailbox = r.Mailbox()
    mailbox.messages.add(checkpoint=seed+1).arkoor.vtxos.append(body)
    entries = [Outputs(vtxos=[p+new(96)]).SerializeToString() for p in pools]
    return mailbox.SerializeToString(), entries


def vint(n):
    data = bytearray()
    while n >= 128:
        data.append(128 | (n & 127))
        n >>= 7
    data.append(n)
    return bytes(data)


def compact(patch):
    out = bytearray()
    i = 0
    while i < len(patch):
        off, n = r.RANGE.unpack_from(patch, i)
        i += 8
        out += vint(n*2+(off == r.LITERAL))
        if off == r.LITERAL:
            out += patch[i:i+n]
            i += n
        else:
            out += vint(off)
    return bytes(out)


def unpack(blob):
    it = iter(blob)
    def number():
        n = 0
        for shift in range(0, 35, 7):
            b = next(it)
            n |= (b & 127) << shift
            if b < 128:
                return n
        raise ValueError("bad integer")
    out = bytearray()
    while True:
        try:
            tag = number()
        except StopIteration:
            break
        n = tag >> 1
        out += r.RANGE.pack(r.LITERAL if tag & 1 else number(), n)
        if tag & 1:
            out += bytes(itertools.islice(it, n))
    return bytes(out)


def patch_for(raw, src, step, width):
    table = {src[i:i+width]:i for i in range(0, len(src)-width+1, step)}
    out = bytearray()
    pos = last = 0
    while pos+width <= len(raw):
        hit = table.get(raw[pos:pos+width])
        if hit is None:
            pos += 1
            continue
        start, end = r.extend_match(raw, src, hit, pos)
        start = max(last, start)
        if start > last:
            out += r.RANGE.pack(r.LITERAL, start-last)+raw[last:start]
        out += r.RANGE.pack(hit+start-pos, end-start)
        pos = last = end
    if last < len(raw):
        out += r.RANGE.pack(r.LITERAL, len(raw)-last)+raw[last:]
    return bytes(out)


def run_case(spec):
    family, seed = spec
    raw, entries = fixture(family, seed)
    cache = r.RecentRegistrations()
    cache.store = object()  # Activate combined sources without using disk.
    for entry in entries:
        cache.remember(entry, persist=False)
    sources = cache.mailbox_sources()
    kwargs = dict(protocol=3, mailbox_sources=sources, compact=True)
    def verify(data):
        if data != raw:
            raise ValueError(f"round trip failed {family} {seed}")
    values = {}
    start = time.process_time_ns()
    def record(name, wire, restored):
        nonlocal start
        verify(restored)
        elapsed = (time.process_time_ns()-start)//1000
        values[name] = (len(wire), r.fragments(len(wire)), elapsed)
        start = time.process_time_ns()
    with contextlib.redirect_stdout(io.StringIO()):
        op, wire = r.encode_reply(r.READ, raw, cache, **kwargs)
        record("baseline", wire, r.decode_reply(r.READ, op, wire, cache, **kwargs))
    for level in (0, 3, 6):
        packed = lzma.compress(raw, format=lzma.FORMAT_RAW,
                               filters=[dict(id=lzma.FILTER_LZMA2, preset=level, dict_size=131072)])
        wire = b"\x01"+digest(raw)+packed
        record(f"lzma{level}", wire, r.unpack_fresh(wire, r.raw_limit()))
    for level in (1, 6, 9):
        wire = b"\0"+zlib.compress(raw, level, wbits=-15)
        record(f"deflate{level}", wire, r.unpack_fresh(wire, r.raw_limit()))
    if entries:
        ordered = [sources[k][1] for k in sorted(sources)]
        options = {"first":entries[0], "all":b"".join(ordered)}
        # Bounded subset experiment. Reference by full digest, charge both hashes.
        for i,j in itertools.combinations(range(len(ordered)),2):
            options[f"pair{i}{j}"] = ordered[i]+ordered[j]
        for group, source in options.items():
            h = digest(source)
            headers = h+digest(raw)
            refs = {h:(time.monotonic(),source)}
            for width, step in ((32,32),(32,8),(32,1),(48,4),(64,16)):
                start = time.process_time_ns()
                patch = patch_for(raw, source, step, width)
                cost = time.process_time_ns()-start
                for fmt in ("range","varint"):
                    for level in (0,1,6,9):
                        start = time.process_time_ns()-cost
                        stream = patch if fmt=="range" else compact(patch)
                        bits = zlib.compress(stream,level,wbits=-15) if level else stream
                        wire = (r.RANGE_PACKED if level else r.RANGE_FINE)+headers+bits
                        if fmt == "varint":
                            # An experimental marker would replace the one-byte tag.
                            restored = unpack(zlib.decompress(bits,-15) if level else bits)
                            if restored != patch:
                                raise ValueError("bad patch")
                            decoded = r.RANGE_FINE+headers+restored
                        else:
                            decoded = wire
                        name = f"{group}/{width}-{step}/{fmt}/{level}"
                        record(name,wire,r.restore_ranges(decoded,refs,r.raw_limit()))
    return family,seed,len(raw),values,resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--seed", type=int, default=72100)
    args = parser.parse_args()
    if r.CHUNK != 203 or r.RPC_LIMIT != 131072:
        parser.error("Set BM_FRAME_BYTES=219 BM_LARGE_RPC=1")
    args.directory.mkdir(exist_ok=True)
    start = time.monotonic()
    totals, checks, peak, batches = {}, 0, 0, 0
    with r.radio_encoding(type("Link",(),dict(slim=True,session_proofs=True))()), \
            mp.get_context("fork").Pool(args.workers) as pool, \
            (args.directory/"wins.jsonl").open("x") as log:
        while True:
            cases = [(name,args.seed+batches*8+i) for i,name in enumerate(FAMILIES)]
            for name,seed,size,rows,rss in pool.map(run_case,cases):
                peak = max(peak,rss)
                checks += len(rows)
                base = rows["baseline"]
                phase = "holdout" if batches%5 == 4 else "search"
                group = totals.setdefault(phase+"/"+name,{})
                wins = {}
                for key,(n,frames,cpu) in rows.items():
                    stats = group.setdefault(key,[0]*6)
                    for i,v in enumerate((1,n,frames,cpu,frames<base[1],max(0,base[1]-frames))):
                        stats[i] += v
                    if frames < base[1]:
                        kind = "prototype" if "pair" in key or "varint" in key else "existing"
                        score = (frames,n,cpu,key)
                        wins[kind] = min(score,wins.get(kind,score))
                print(json.dumps([name,seed,size,base,wins]),file=log)
            batches += 1
            log.flush()
            seconds = round(time.monotonic()-start,2)
            done = seconds >= args.seconds
            report = dict(batches=batches, cases=batches*8, checks=checks, seconds=seconds,
                          peak_worker_kib=peak, done=done, next_seed=args.seed+batches*8,
                          columns="samples bytes fragments cpu_us wins saved_fragments", totals=totals)
            if done or batches<=2 or batches%10==0:
                tmp = args.directory/"next.json"
                tmp.write_text(json.dumps(report,separators=(",",":")))
                tmp.replace(args.directory/"summary.json")
                print(json.dumps({k:v for k,v in report.items() if k!="totals"}),flush=True)
            if done:
                return


if __name__ == "__main__":
    main()
