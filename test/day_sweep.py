"""Offline mailbox experiments against the current encoder. Synthetic inputs only."""
import argparse
import contextlib
import io
import json
import lzma
import multiprocessing as mp
import random
import resource
import time
import zlib
from pathlib import Path

import overnight as first
import sweep_round2 as second

r = first.r
FAMILIES = second.FAMILIES + ("boundary", "interleaved", "distant", "scattered")
COLUMNS = ("cases", "bytes", "fragments", "wins", "losses", "saved_if_smaller",
           "encode_us", "decode_us", "over_100ms", "max_encode_us")


def fixture(family, seed):
    if family in second.FAMILIES:
        return second.fixture(family, seed)
    rng = random.Random(seed)
    new = rng.randbytes
    source = new(rng.randint(25000, 54000))
    pools = [source]
    if family == "boundary":
        # Vary literal length across several fragment boundaries.
        body = source + new(rng.randint(6700, 7500))
    elif family == "interleaved":
        pools += [new(24000),new(17000)]
        body = b"".join(p[i:i+64]+new(rng.randint(1,9))
                        for i in range(0,16000,64) for p in pools)
    elif family == "distant":
        part = new(rng.randint(700,4000))
        body = source[:20000]+part+new(34000)+part
    else:
        source = new(rng.randint(68000,190000))
        pools = [source]
        body = b"".join(source[i:i+rng.randint(32,70)]+new(rng.randint(1,6))
                        for i in rng.sample(range(len(source)-70),800))
    mail = r.Mailbox()
    mail.messages.add(checkpoint=seed+1).arkoor.vtxos.append(body)
    return mail.SerializeToString(), [first.Outputs(vtxos=[p]).SerializeToString() for p in pools]


def split_patch(stream):
    # Prototype only. Keep each exact 8-byte instruction apart from literal bytes.
    instructions, literals = bytearray(), bytearray()
    pos = 0
    while pos<len(stream):
        offset,n = r.RANGE.unpack_from(stream,pos)
        instructions.extend(stream[pos:pos+8])
        pos += 8
        if offset==r.LITERAL:
            literals.extend(stream[pos:pos+n])
            pos += n
    return bytes(instructions),bytes(literals)


def join_patch(instructions, literals):
    out = bytearray()
    pos = 0
    for i in range(0,len(instructions),8):
        offset,n = r.RANGE.unpack_from(instructions,i)
        out.extend(instructions[i:i+8])
        if offset==r.LITERAL:
            out.extend(literals[pos:pos+n])
            pos += n
    if pos!=len(literals):
        raise ValueError("literal length")
    return bytes(out)


def run(spec):
    family,seed = spec
    raw,entries = fixture(family,seed)
    cache = r.RecentRegistrations()
    cache.store = object()
    for data in entries:
        cache.remember(data,persist=False)
    real = cache.mailbox_sources()
    refs = cache.range_sources(real)
    kwargs = dict(protocol=3,mailbox_sources=real,compact=True)
    rows = {}
    digest = first.digest(raw)

    def record(name,wire,start,decode):
        mark = time.process_time_ns()
        restored = decode()
        stop = time.process_time_ns()
        if len(wire)>r.RPC_LIMIT or restored!=raw or first.digest(restored)!=digest:
            raise ValueError((family,seed,name))
        rows[name] = (len(wire),r.fragments(len(wire)),(mark-start)//1000,(stop-mark)//1000)

    with contextlib.redirect_stdout(io.StringIO()):
        start = time.process_time_ns()
        op,wire = r.encode_reply(r.READ,raw,cache,**kwargs)
        record("baseline",wire,start,lambda:r.decode_reply(r.READ,op,wire,cache,**kwargs))
        # These whole-message candidates include the empty-cache control.
        for level in (1,6,9):
            start = time.process_time_ns()
            wire = b"\0"+zlib.compress(raw,level,wbits=-15)
            record("existing/whole/"+str(level),wire,start,lambda:r.unpack_fresh(wire,r.raw_limit()))
        if refs:
            # Score dense single slots and the full negotiated combination independently.
            for group,options in (("slot",real),("combined",{k:v for k,v in refs.items() if k not in real})):
                if not options:
                    continue
                start = time.process_time_ns()
                key = r.large_delta(raw,options)[1:33]
                source = options[key][1]
                header = key+digest
                select_ns = time.process_time_ns()-start
                for step,depth,minimum,lazy in ((1,1,32,False),(4,1,32,False),(8,4,32,True),
                                                 (16,1,48,False),(16,8,40,True),(32,1,64,False)):
                    if len(source)//step>65536:
                        continue
                    label = f"{group}/{step}-{depth}-{minimum}-{int(lazy)}"
                    start = time.process_time_ns()
                    patch = second.patch(raw,source,step,depth,minimum,lazy)
                    cost = time.process_time_ns()-start+select_ns
                    for level,strategy in ((1,0),(6,0),(9,0),(9,zlib.Z_FILTERED),(9,zlib.Z_FIXED)):
                        start = time.process_time_ns()-cost
                        codec = zlib.compressobj(level,zlib.DEFLATED,-15,9,strategy)
                        packed = codec.compress(patch)+codec.flush()
                        wire = min(r.RANGE_FINE+header+patch,r.RANGE_PACKED+header+packed,key=len)
                        record(f"existing/{label}/z{level}-{strategy}",wire,start,
                               lambda:r.restore_ranges(wire,refs,r.raw_limit()))
                    start = time.process_time_ns()-cost
                    wire = b"V"+header+zlib.compress(first.compact(patch),9,wbits=-15)
                    record("prototype/"+label+"/varint",wire,start,
                           lambda:r.restore_ranges(r.RANGE_FINE+wire[1:65]+first.unpack(
                               zlib.decompress(wire[65:],-15)),refs,r.raw_limit()))
                    for mode in ("plain","deflate","lzma2"):
                        start = time.process_time_ns()-cost
                        commands,literals = split_patch(patch)
                        commands = zlib.compress(commands,9,wbits=-15)
                        filters = [dict(id=lzma.FILTER_LZMA2,preset=1,dict_size=131072)]
                        if mode=="lzma2":
                            literals = lzma.compress(literals,format=lzma.FORMAT_RAW,filters=filters)
                        elif mode=="deflate":
                            literals = zlib.compress(literals,9,wbits=-15)
                        wire = bytes([{"plain":1,"deflate":2,"lzma2":3}[mode]])+header+len(commands).to_bytes(4,"big")+commands+literals
                        def decode():
                            end = 69+int.from_bytes(wire[65:69],"big")
                            commands = zlib.decompress(wire[69:end],-15)
                            literal = wire[end:]
                            if wire[0]==3:
                                literal = lzma.decompress(literal,format=lzma.FORMAT_RAW,filters=filters)
                            elif wire[0]==2:
                                literal = zlib.decompress(literal,-15)
                            return r.restore_ranges(r.RANGE_FINE+wire[1:65]+join_patch(commands,literal),
                                                    refs,r.raw_limit())
                        record("prototype/"+label+"/"+mode,wire,start,decode)
    return family,rows,resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out",type=Path)
    parser.add_argument("--until",type=int,required=True,help="Unix stop time")
    parser.add_argument("--workers",type=int,default=8)
    args = parser.parse_args()
    if r.CHUNK!=203 or r.RPC_LIMIT!=131072:
        parser.error("Set BM_FRAME_BYTES=219 BM_LARGE_RPC=1")
    args.out.mkdir(exist_ok=True)
    path = args.out/"summary.json"
    state = json.loads(path.read_text()) if path.exists() else dict(
        started=time.time(),until=args.until,columns=COLUMNS,checks=0,batches=0,
        cases=0,peak_worker_kib=0,totals={},done=False)
    if state["until"]!=args.until or state["done"]:
        parser.error("Incompatible or finished checkpoint")
    start = time.monotonic()
    with r.radio_encoding(type("Link",(),dict(slim=True,session_proofs=True))()), \
            mp.get_context("fork").Pool(args.workers) as pool:
        while True:
            i = state["batches"]
            phase = "holdout" if i%5==4 else "search"
            cases = [(f,2000000+i*len(FAMILIES)+j) for j,f in enumerate(FAMILIES)]
            for family,rows,rss in pool.map(run,cases):
                totals = state["totals"].setdefault(phase+"/"+family,{})
                base = rows["baseline"][1]
                for name,(size,count,enc,dec) in rows.items():
                    row = totals.setdefault(name,[0]*len(COLUMNS))
                    for j,n in enumerate((1,size,count,count<base,count>base,max(0,base-count),
                                          enc,dec,enc>100000)):
                        row[j] += n
                    row[-1] = max(row[-1],enc)
                state["peak_worker_kib"] = max(state["peak_worker_kib"],rss)
                state["cases"] += 1
                state["checks"] += len(rows)
            state["batches"] += 1
            state["done"] = time.time()>=args.until
            if i<5 or state["done"] or time.monotonic()-start>=60:
                state["updated"] = time.time()
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(state,separators=(",",":")))
                tmp.replace(path)
                print(json.dumps({k:v for k,v in state.items() if k not in ("totals","columns")}),flush=True)
                start = time.monotonic()
            if state["done"]:
                return


if __name__=="__main__":
    main()
