"""Offline decoder-compatible mailbox experiments on fresh synthetic inputs."""
import argparse
import contextlib
import io
import itertools
import json
import multiprocessing
from pathlib import Path
import random
import resource
import time
import zlib

import overnight as first

r = first.r
FAMILIES = first.FAMILIES + ("chains", "large")


def fixture(family, seed):
    if family in first.FAMILIES:
        return first.fixture(family, seed)
    rng = random.Random(seed)
    new = rng.randbytes
    if family == "chains":
        # Ambiguous anchors with different continuations.
        parts = [new(32) for _ in range(40)]
        blocks = [p+new(44) for _ in range(8) for p in parts]
        source = b"".join(blocks)
        body = b"".join(b+new(1) for b in blocks)
    else:
        source = new(104000)
        body = b"".join(source[i:i+50]+new(2) for i in rng.sample(range(103950),900))
    mailbox = r.Mailbox()
    mailbox.messages.add(checkpoint=seed+1).arkoor.vtxos.append(body)
    return mailbox.SerializeToString(), [first.Outputs(vtxos=[source]).SerializeToString()]


def patch(data, source, step, depth, minimum, lazy):
    table = {}
    for i in range(0,len(source)-31,step):
        key = source[i:i+32]
        table[key] = (*table.get(key,())[-(depth-1):],i) if depth>1 else (i,)
    def match(at):
        best = (0,0,0)
        for offset in table.get(data[at:at+32],()):
            start,end = r.extend_match(data,source,offset,at)
            start = max(start,last)
            if end-start > best[0]:
                best = (end-start,start,offset+start-at)
        return best
    result = bytearray()
    last = pos = 0
    while pos+32 <= len(data):
        size,start,off = match(pos)
        if size<minimum or (lazy and match(pos+1)[0]>size):
            pos += 1
            continue
        if last<start:
            result.extend(r.RANGE.pack(r.LITERAL,start-last)+data[last:start])
        result.extend(r.RANGE.pack(off,size))
        last = pos = start+size
    if last<len(data):
        result.extend(r.RANGE.pack(r.LITERAL,len(data)-last)+data[last:])
    return bytes(result)


def split(stream):
    codec = zlib.compressobj(9,wbits=-15)
    out = bytearray()
    pos = last = 0
    while pos<len(stream):
        off,n = r.RANGE.unpack_from(stream,pos)
        pos += 8
        if off==r.LITERAL:
            if n>=512:
                for end in (pos,pos+n):
                    out.extend(codec.compress(stream[last:end])+codec.flush(zlib.Z_BLOCK))
                    last = end
            pos += n
    return bytes(out)+codec.compress(stream[last:])+codec.flush()


def run(spec):
    family,seed = spec
    raw,entries = fixture(family,seed)
    cache = r.RecentRegistrations()
    cache.store = object()
    for entry in entries:
        cache.remember(entry,persist=False)
    real = cache.mailbox_sources()
    sources = cache.range_sources(real)
    kwargs = dict(protocol=3,mailbox_sources=real,compact=True)
    values = {}
    def record(name,op,wire,start):
        elapsed = time.process_time_ns()-start
        assert len(wire)<=r.RPC_LIMIT
        decoded = r.decode_reply(r.READ,op,wire,cache,**kwargs)
        if decoded!=raw or first.digest(decoded)!=first.digest(raw):
            raise ValueError((family,seed,name))
        values[name] = [r.fragments(len(wire)),len(wire),elapsed//1000]
    with contextlib.redirect_stdout(io.StringIO()):
        start = time.process_time_ns()
        op,baseline = r.encode_reply(r.READ,raw,cache,**kwargs)
        record("baseline",op,baseline,start)
        if real:
            start = time.process_time_ns()
            retry = r.mailbox_range_delta(raw,real)
            record("single",r.FRESH_RESULT,retry,start)
            # Select by aligned encoder, without knowing the synthetic source.
            key = retry[1:33]
            source = sources[key][1]
            header = key+first.digest(raw)
            for step,depth,minimum,lazy in itertools.product((1,8,16,32),(1,4,8),(32,40,48,64),(False,True)):
                if len(source)>65536 and step<8:
                    continue
                start = time.process_time_ns()
                stream = patch(raw,source,step,depth,minimum,lazy)
                cost = time.process_time_ns()-start
                for mode in ("ordinary","split"):
                    start = time.process_time_ns()-cost
                    bits = split(stream) if mode=="split" else zlib.compress(stream,9,wbits=-15)
                    wire = min(r.RANGE_FINE+header+stream,r.RANGE_PACKED+header+bits,key=len)
                    record(f"{step}/{depth}/{minimum}/{int(lazy)}/{mode}",r.FRESH_RESULT,wire,start)
        else:
            start = time.process_time_ns()
            record("fallback",op,baseline,start)
    return family,seed,values,resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out",type=Path)
    parser.add_argument("--batches",type=int,default=100)
    parser.add_argument("--workers",type=int,default=8)
    args = parser.parse_args()
    if not __debug__ or r.CHUNK!=203 or r.RPC_LIMIT!=131072:
        parser.error("Use BM_FRAME_BYTES=219 BM_LARGE_RPC=1 with assertions enabled")
    started = time.monotonic()
    count = peak = 0
    with r.radio_encoding(type("Link",(),dict(slim=True,session_proofs=True))()), \
            multiprocessing.get_context("fork").Pool(args.workers) as pool, args.out.open("x") as f:
        for i in range(args.batches):
            phase = "holdout" if i%5==4 else "search"
            for family,seed,values,rss in pool.map(run,[(name,500000+10*i+j) for j,name in enumerate(FAMILIES)]):
                count += len(values)
                peak = max(peak,rss)
                print(json.dumps([phase,family,seed,values],separators=(",",":")),file=f)
            f.flush()
            print(i+1,count,peak,round(time.monotonic()-started,2),flush=True)
