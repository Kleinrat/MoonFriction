#!/usr/bin/env python3
"""Independent volume-window checks using rational medians and absolute deviations.

Expected values use only the Python standard library. All numeric inputs fit the public Int32 interface.
"""
from fractions import Fraction
from statistics import median
from pathlib import Path
from itertools import product
import json
import random
import subprocess
import sys

ROOT=Path(__file__).parent
I32=2**31-1
FRIENDLY={"threshold":"Invalid volume history or thresholds","negative":"Negative sample total","partition":"Invalid volume partition","sum":"Partition counts must sum to the sample total"}

def key_order(group):
    # Componentwise lexical ordering of UTF-16 code units, NOT Python Unicode
    # scalar order, UTF-8 byte ordering, input order, or length-first ordering.
    return tuple(c.encode("utf-16-be") for c in group)

def sample(pairs=(), total=None):
    # Accept ordered tuples incl. invalid duplicates (never normalize them).
    if total is None: total=sum(n for _,n in pairs)
    return {"total":total,"partitions":[{"group":list(k),"count":n} for k,n in pairs]}

def valid_history(previous,current,min_history,min_drop,mad_multiplier):
    if not (2<=min_history<=64 and len(previous)<=64 and 1<=min_drop and 0<=mad_multiplier<=100):
        return FRIENDLY["threshold"]
    expected_width=None
    for s in [*previous,current]:
        if s["total"]<0: return FRIENDLY["negative"]
        seen=set()
        remaining=s["total"]
        for part in s["partitions"]:
            k=tuple(part["group"])
            n=part["count"]
            if expected_width is None: expected_width=len(k)
            if not k or len(k)!=expected_width or any(v=="" for v in k) or k in seen or n<=0 or n>remaining:
                return FRIENDLY["partition"]
            seen.add(k)
            remaining-=n
        if remaining: return FRIENDLY["sum"]
    return None

def as_map(sample):
    return {tuple(p["group"]):p["count"] for p in sample["partitions"]}

def exact_score(group,counts,observed,min_drop,mad_multiplier):
    m=median(map(Fraction,counts))
    mad=median(abs(Fraction(n)-m) for n in counts)
    drop=m-observed
    return {"group":list(group),"observed":observed,"median":float(m),"mad":float(mad),"drop":float(drop),
            "alert":drop>=min_drop and drop>mad_multiplier*mad}

def oracle(previous,current,min_history,min_drop,mad_multiplier):
    bad=valid_history(previous,current,min_history,min_drop,mad_multiplier)
    if bad: return {"error":bad}
    n=len(previous)
    if n<min_history: return {"ready":False,"history_size":n,"drops":[]}
    prior=list(map(as_map,previous))
    now=as_map(current)
    groups=set(now).union(*(m.keys() for m in prior))
    total=exact_score((),[s["total"] for s in previous],current["total"],min_drop,mad_multiplier)
    drops=[exact_score(k,[m.get(k,0) for m in prior],now.get(k,0),min_drop,mad_multiplier) for k in sorted(groups,key=key_order)]
    return {"ready":True,"history_size":n,"total":total,"drops":[d for d in drops if d["alert"]]}

V=[]
def add(name,previous,current,min_history=3,min_drop=1,mad_multiplier=3):
    # Inputs fit Int32, including invalid signed boundary values.
    assert all(-2**31<=s["total"]<=I32 and all(-2**31<=p["count"]<=I32 for p in s["partitions"]) for s in [*previous,current])
    V.append(dict(name=name,previous=previous,current=current,min_history=min_history,min_drop=min_drop,mad_multiplier=mad_multiplier,
                  expected=oracle(previous,current,min_history,min_drop,mad_multiplier)))

a=lambda n:sample([(("a",),n)]) if n else sample()
b=lambda n:sample([(("b",),n)]) if n else sample()
add("all-empty-cold",[],sample())
add("all-empty-ready",[sample(),sample()],sample(),min_history=2)
add("warmup-even-with-large-loss",[a(I32)],sample())
add("half-median-and-mad",[a(1),a(5),a(6),a(10)],a(2),mad_multiplier=1)
add("strict-mad-boundary",[a(1),a(5),a(6),a(10)],a(3),mad_multiplier=1)
add("absolute-boundary",[a(4),a(4)],a(3),min_history=2,min_drop=1,mad_multiplier=100)
add("absolute-threshold-suppression",[a(4),a(4)],a(3),min_history=2,min_drop=2,mad_multiplier=0)
add("max-int-unchanged",[a(I32),a(I32)],a(I32),min_history=2,mad_multiplier=100)
add("max-int-loss",[a(I32),a(I32)],sample(),min_history=2,mad_multiplier=100)
add("max-int-mad-no-overflow",[a(I32),sample(),a(I32),sample()],sample(),min_history=2,mad_multiplier=100)
add("max-int-sum-valid",[sample([(("a",),I32-1),(("b",),1)])]*2,a(1),min_history=2)
add("max-int-min-drop",[a(I32),a(I32)],sample(),min_history=2,min_drop=I32)
add("zero-fill-and-total-mask",[a(5),b(5),a(5)],b(5))
add("current-only-group",[a(5),a(5)],b(5),min_history=2)
add("window-64",[a(i%8) for i in range(64)],a(1),min_history=64,mad_multiplier=0)
add("cold-window-63",[a(i%8) for i in range(63)],sample(),min_history=64)
keys=[("a","b,c"),("a,b","c"),("a","b"),("ab","a"),("a","ab"),("a","a"),
      ("a","😀"),("a","\ue000"),("a","\U00010000"),("a","é"),("a","e\u0301"),("a"," "),
      ("a",'"quoted"'),("a","tab\tvalue"),("a","line\nvalue"),("a","a\r\nb"),("a","\\")]
pairs=[(k,i+3) for i,k in enumerate(keys)]
sorted_pairs=sorted(pairs,key=lambda kv:key_order(kv[0]))
add("utf16-composite-sorted",[sample(sorted_pairs)]*3,sample())
add("utf16-composite-reversed",[sample(list(reversed(sorted_pairs)))]*3,sample())
add("utf16-composite-mixed",[sample(pairs),sample(sorted_pairs),sample(pairs[::-1])], sample([(("a","b"),pairs[2][1]),(("new","only"),2)]))
add("non-bmp-first-component",[sample([(("😀","a"),5),(("\ue000","a"),5),(("\U00010000","a"),5)])]*2,sample(),min_history=2)
add("disjoint-compound-prefixes",[sample([(("a","ab"),4),(("aa","a"),2)])]*2,sample([(("aa","a"),2)]),min_history=2)
add("first-empty-later-composite",[sample(),sample([(("A","B"),1)]),sample([(("A","B"),1)])],sample())
add("historical-nul-distinct",[sample([(("a\0b",),3),(("a",),3),(("a\0",),3)])]*2,sample(),min_history=2)

for name,prior,curr in [
    ("negative-total",[sample([],total=-1)],sample()),
    ("negative-int32-total",[sample([],total=-2**31)],sample()),
    ("zero-partition",[sample([(("a",),0)])],sample()),
    ("negative-partition",[sample([(("a",),-1)],total=0)],sample()),
    ("negative-int32-partition",[sample([(("a",),-2**31)],total=0)],sample()),
    ("empty-group-vector",[sample([((),1)])],sample()),
    ("empty-component",[sample([(("a",""),1)])],sample()),
    ("blank-component",[sample([(("",),1)])],sample()),
    ("duplicate-non-adjacent",[sample([(("a",),1),(("b",),1),(("a",),1)])],sample()),
    ("duplicate-compound",[sample([(("a","b"),1),(("a","b"),1)])],sample()),
    ("duplicate-non-bmp",[sample([(("😀",),1),(("😀",),1)])],sample()),
    ("same-width-historical-cross-period",[a(1),sample([(("a","b"),1)])],sample()),
    ("same-width-within-sample",[sample([(("a",),1),(("a","z"),1)])],sample()),
    ("current-different-width",[a(2),a(2)],sample([(("a","b"),2)])),
    ("zero-total-positive-partition",[sample([(("a",),1)],total=0)],sample()),
    ("empty-nonzero-total",[sample([],total=1)],sample()),
    ("under-total",[sample([(("a",),1)],total=2)],sample()),
    ("over-total",[sample([(("a",),2)],total=1)],sample()),
    ("int32-overflow-guard",[sample([(("a",),I32),(("b",),1)],total=I32)],sample()),
    ("int32-under-total",[sample([(("a",),I32-1)],total=I32)],sample()),
    ("current-duplicate",[],sample([(("x",),1),(("x",),1)])),
    ("current-zero-partition",[],sample([(("z",),0)])),
    ("current-inconsistent",[],sample([(("x",),3)],total=2)),
    ("duplicate-before-readiness",[sample([(("a",),1),(("a",),1)])],sample()),
    ("invalid-later-when-not-ready",[sample(),sample([(("z",),0)])],sample()),
]:
    add("invalid-"+name,prior,curr)

for name,kw in [
    ("min-history-low",dict(min_history=1)),("min-history-high",dict(min_history=65)),
    ("min-history-negative",dict(min_history=-1)),("min-drop-zero",dict(min_drop=0)),
    ("min-drop-negative",dict(min_drop=-1)),("mad-negative",dict(mad_multiplier=-1)),
    ("mad-high",dict(mad_multiplier=101)),("mad-max-int",dict(mad_multiplier=I32))]:
    add("invalid-policy-"+name,[a(1),a(2)],a(1),**kw)
add("invalid-window-65",[a(1)]*65,sample(),min_history=64)

rng=random.Random(421205)
pool=["a","ab","b","b,c","a,b","β","é","e\u0301","😀","\ue000","\U00010000"," ", "新", "x|y","0001","01"]
for i in range(120):
    width=rng.randrange(1,4)
    keys=list(product(pool[:min(len(pool),8+i%9)],repeat=width))
    rng.shuffle(keys)
    keys=keys[:rng.randrange(1,12)]
    n=rng.choice([0,1,2,3,4,5,7,16,63,64])
    def get():
        choices=[(k,rng.randrange(1,8)) for k in keys if rng.randrange(3)]
        if i%3==0: choices.sort(key=lambda kv:key_order(kv[0]))
        elif i%3==1: choices.sort(key=lambda kv:key_order(kv[0]),reverse=True)
        else: rng.shuffle(choices)
        return sample(choices)
    add(f"random-{i:03}",[get() for _ in range(n)],get(),rng.choice([2,3,7,64]),rng.choice([1,2,3,7,I32]),rng.choice([0,1,2,3,10,100]))

if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Python assertions must be enabled")
    exe = ROOT.parent / "_build/native/release/build/examples/volume-scale/volume-scale.exe"
    if len(sys.argv) == 2:
        exe = Path(sys.argv[1]).resolve()
    for vector in V:
        request = {k:v for k,v in vector.items() if k not in ("name","expected")}
        raw = subprocess.check_output([exe, "--review", json.dumps(request, ensure_ascii=False, separators=(",",":"))])
        got = json.loads(raw)
        assert got == vector["expected"], (vector["name"], got, vector["expected"])
    print("Checked", len(V), "windows including", sum("error" in v["expected"] for v in V), "rejections.")
