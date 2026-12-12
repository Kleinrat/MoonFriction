"""Run independent differential tests against the built MoonBit library and monitor."""
import argparse
from collections import Counter
from contextlib import contextmanager
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import random
import sqlite3
import subprocess
import time

import differential_cases as cases

SIZES = {"csv": 10000, "datetime": 10000, "schema": 20000, "relations": 10000, "monitor": 50000}
ROOT = Path(__file__).resolve().parents[1]


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def write(file, data):
    file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


@contextmanager
def worker(out, script=Path(__file__).with_suffix(".mjs")):
    with subprocess.Popen(["node", script, out],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8") as proc:
        def run(kind, inputs):
            proc.stdin.write(encode([dict(kind=kind, input=x) for x in inputs]) + "\n")
            proc.stdin.flush()
            results = json.loads(proc.stdout.readline())
            if len(results) != len(inputs):
                raise RuntimeError("Missing responses")
            for result in results:
                if "csv" in result:
                    result["cells"] = cases.read_csv(result.pop("csv"))
                if "errors" in result:
                    result["errors"].sort()
            return results
        try:
            yield run
        finally:
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError("Node worker failed")


def generate(seed, kind, i):
    rng = random.Random(f"{seed}/{kind}/{i}")
    return getattr(cases, kind + "_case")(rng)


def oracle(kind, job):
    return getattr(cases, kind + "_oracle")(job)


def difference(expected, actual):
    # Retain the same differing fields and verdict direction while reducing.
    keys = sorted(k for k in expected.keys() | actual.keys() if expected.get(k) != actual.get(k))
    return keys, expected.get("ok"), actual.get("ok"), expected.get("error"), actual.get("error")


def shrink(kind, job, expected, actual, evaluate):
    target = difference(expected, actual)
    attempts = 0
    while attempts < 100:
        for smaller in cases.reductions(kind, job):
            attempts += 1
            wanted = oracle(kind, smaller)
            observed = evaluate(smaller)
            if difference(wanted, observed) == target:
                job, expected, actual = smaller, wanted, observed
                break
            if attempts >= 100:
                break
        else:
            break
    return dict(kind=kind, input=job, expected=expected, actual=actual, attempts=attempts)


def self_test(run, out):
    # Simulate a validator that fails to report required cells, after the
    # production API has processed the unmodified input.
    field = dict(name="qty", type="integer", constraints=dict(required=True, unique=False))
    schema = dict(fields=[field], missingValues=["", "NA"])
    job = cases.package([("data", schema, [["3"], ["NA"], ["19"]])])
    expected = oracle("schema", job)
    def drop_required(x):
        result = run("schema", [x])[0]
        errors = [e for e in result["errors"] if e[-1] != "required"]
        return dict(ok=not errors, errors=errors)
    actual = drop_required(job)
    if actual == expected or run("schema", [job])[0] != expected:
        raise RuntimeError("Required-cell fault injection failed")
    reduced = shrink("schema", job, expected, actual, drop_required)
    if cases.read_csv(reduced["input"]["resources"][0]["csv"]) != [["qty"], ["NA"]]:
        raise RuntimeError("Could not shrink injected error to the single missing value")
    write(out / "self-test.json", dict(reduced, injected="drop-required"))
    return dict(injected="drop-required", detected=True, original_rows=3, reduced_rows=1)


def frictionless_verdict(job):
    import frictionless
    schema = frictionless.Schema.from_descriptor(job["descriptor"]["resources"][0]["schema"])
    rows = cases.read_csv(job["resources"][0]["csv"])
    resource = frictionless.Resource(data=rows, schema=schema)
    # The extra whole-row completeness rule is outside individual field constraints.
    return resource.validate(frictionless.Checklist(skip_errors=["blank-row"])).valid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "work/0360/diff")
    parser.add_argument("--seed", type=int, default=360036)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--frictionless", action="store_true", help="Compare first 200 schema cases with Frictionless 5.21.0")
    parser.add_argument("--kind", choices=SIZES)
    parser.add_argument("--index", type=int)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.index is not None and (not args.kind or args.index < 0):
        parser.error("--index requires --kind and a nonnegative index")
    out = args.out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    report = dict(seed=args.seed, python=platform.python_version(), sqlite=sqlite3.sqlite_version,
                  node=subprocess.check_output(["node","-v"],text=True).strip(),
                  cases=0, mismatches=0, suites={})
    with worker(out) as run:
        if args.replay:
            saved = json.loads(args.replay.read_text(encoding="utf8"))
            kind, job = saved["kind"], saved["input"]
            expected = oracle(kind, job)
            actual = run(kind, [job])[0]
            print(encode(dict(expected=expected, actual=actual)))
            return int(actual != expected)
        if args.index is None:
            report["self_test"] = self_test(run, out)
        if args.frictionless:
            report["frictionless"] = dict(version=version("frictionless"), checked=0, mismatches=0)
        for kind in ([args.kind] if args.kind else SIZES):
            start = time.monotonic()
            metrics = Counter()
            hashes = set()
            digest = hashlib.sha256()
            n = 100 if args.quick else SIZES[kind]
            indices = [args.index] if args.index is not None else range(n)
            for base in range(0, len(indices), 128):
                batch = indices[base:base+128]
                jobs = [generate(args.seed, kind, i) for i in batch]
                truth = [oracle(kind, x) for x in jobs]
                responses = run(kind, jobs)
                for i, job, expected, actual in zip(batch, jobs, truth, responses):
                    key = hashlib.sha256(encode(job).encode()).digest()
                    if key in hashes:
                        raise RuntimeError(f"Repeated input {kind}/{i}")
                    hashes.add(key)
                    digest.update(key)
                    metrics["cases"] += 1
                    metrics["accepted" if expected["ok"] else "rejected"] += 1
                    if kind == "monitor":
                        metrics["deliveries"] += len(job["frames"])
                        metrics["revisions"] += sum(x["revision"] > 0 for x in job["frames"])
                        metrics["flagged_deliveries"] += expected["flagged"]
                        metrics.update(x["status"] for x in expected["timeline"])
                    if kind == "csv":
                        metrics["encoding_" + job["encoding"]] += 1
                        metrics["cells"] += sum(map(len, expected.get("cells", [])))
                    elif kind in ("schema", "datetime", "relations"):
                        metrics.update("error_" + e[-1] for e in expected["errors"])
                    if kind == "schema" and args.frictionless and i < 200:
                        verdict = frictionless_verdict(job)
                        report["frictionless"]["checked"] += 1
                        if verdict != expected["ok"]:
                            report["frictionless"]["mismatches"] += 1
                            write(out / f"frictionless-{i}.json", dict(index=i, kind=kind, input=job,
                                                                       expected=expected, frictionless=verdict))
                    if actual != expected:
                        metrics["mismatches"] += 1
                        if metrics["mismatches"] <= 3:
                            path = out / f"{kind}-{i}.json"
                            write(path, dict(seed=args.seed, kind=kind, index=i, input=job,
                                             expected=expected, actual=actual))
                            small = shrink(kind, job, expected, actual, lambda x: run(kind, [x])[0])
                            write(out / f"{kind}-{i}.reduced.json", small)
                            print("Mismatch:", path, flush=True)
                    if args.index is not None:
                        print(encode(dict(input=job,expected=expected,actual=actual)))
                if base % 5120 == 0:
                    print(kind, metrics["cases"], round(time.monotonic()-start, 2), flush=True)
            stats = dict(metrics, distinct=len(hashes), sha256=digest.hexdigest(),
                         mismatches=metrics["mismatches"], seconds=round(time.monotonic()-start, 2))
            report["suites"][kind] = stats
            report["cases"] += len(hashes)
            report["mismatches"] += metrics["mismatches"]
            print(kind, encode(stats), flush=True)
            if args.index is None:
                write(out / "report.json", report)
    return int(report["mismatches"] > 0 or report.get("frictionless", {}).get("mismatches", 0) > 0)


if __name__ == "__main__":
    raise SystemExit(main())
