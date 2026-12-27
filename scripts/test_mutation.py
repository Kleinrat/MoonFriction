"""Test isolated MoonBit and host mutants against independent oracles."""
import argparse
import base64
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import random
import shutil
import subprocess
import tempfile

import differential as diff
import differential_cases as cases
from minimize import minimize, reductions, row_ids, signature

ROOT = diff.ROOT
KINDS = ("schema", "datetime", "relations")


@dataclass(frozen=True)
class Change:
    kind: str
    file: str
    old: str
    new: str
    direction: str
    code: str


CHANGES = {
    "required-first": Change("schema", "validate", "if f.required {",
                             "if f.required && number > 1 {", "missing", "required"),
    "unique-second": Change("schema", "validate", "if duplicate {",
                            "if duplicate && number > 2 {", "missing", "unique"),
    "upper-exclusive": Change("schema", "validate", "compare_decimal(x, hi) > 0",
                              "compare_decimal(x, hi) >= 0", "extra", "maximum"),
    "utf16-length": Change("schema", "structured", "TextValue(text) => Some(text.iter().count())",
                           "TextValue(text) => Some(text.length())", "extra", "maxLength"),
    "leap-century": Change("datetime", "temporal", "year % 4 == 0 && (year % 100 != 0 || year % 400 == 0)",
                           "year % 4 == 0", "missing", "type"),
    "fk-first-only": Change("relations", "keys", "positions.map(p => {\n    match row[p]",
                            "[positions[0]].map(p => {\n    match row[p]", "missing", "foreign-key"),
    "fk-reject-null": Change("relations", "keys", "!key.contains(Missing) && !self.keys.contains(key)",
                             "!self.keys.contains(key)", "extra", "foreign-key"),
    # Keep the rejection, message and exception type. Lose only the error
    # code that loadBundle callers rely on when classifying a truncated file.
    "utf16-code": Change("csv", "cli", "error.message += ' in ' + file;\n      throw error;",
                         "error.message += ' in ' + file;\n      delete error.code;\n      throw error;",
                         "missing", "ERR_ENCODING_INVALID_ENCODED_DATA"),
}
# This edit has no effect in the generated domain. All data rows are 1-based.
CONTROL = Change("schema", "validate", "if f.required {",
                 "if f.required && number >= 1 {", "", "")


def field(name, kind, **constraints):
    return dict(name=name, type=kind, constraints=dict(required=False, unique=False, **constraints))


def boundary(rng, index):
    limit = rng.randint(-500, 500) * 72 + index
    scalar = rng.choice(["🙂", "𝄞", "𠮷", "🚲"])
    fields = [field("label", "string", maxLength=1), field("qty", "number", maximum=limit),
              field("key", "integer"), field("note", "string")]
    fields[2]["constraints"]["unique"] = True
    fields[3]["constraints"]["required"] = True
    rows = [["A", str(limit-1), "001", "yes"], ["中", str(limit-2), "2", "no"],
            ["B", str(limit-3), "3", "ok"], ["C", str(limit-4), "4", "ok"]]
    mode = index % 6
    if mode == 0:
        rows[rng.randrange(4)][0] = scalar
    elif mode == 1:
        rows[rng.randrange(4)][1] = str(limit) + ".000"
    elif mode == 2:
        rows[1][2] = "+1"
    elif mode == 3:
        rows[0][3] = "NA"
    elif mode == 4:
        rows[-1][1] = f"{limit * 10**18 + 1}e-18"
    return cases.package([("data", dict(fields=fields, missingValues=["", "NA"]), rows)])


def temporal(rng, index):
    # Combine legal adjacent directives and numeric literals. Exactly one
    # short fraction is surrounded by full-width controls in each such case.
    mode = index % 6
    year = rng.choice([1700, 1800, 1900, 2000, 2100, 2200, 2400])
    if mode == 0:
        kind, fmt = "date", "%Y-%m-%d"
        values = [f"{year}-02-28", f"{year}-02-29", f"{year}-03-{index // 6 + 1:02d}"]
    else:
        offset = mode in (3, 4)
        compact = mode in (2, 4)
        kind = "datetime" if offset or compact else "time"
        prefix = "%Y-%m-%dT" if offset and not compact else ""
        suffix = "%Y%m%d" if compact else str(rng.randrange(10))
        fmt = prefix + "%H:%M:%S" + ("%z" if offset else ".%f") + suffix
        if mode == 5:
            suffix = ""
            fmt = "%H:%M:%S.%f"
        values = []
        for i in range(4):
            fraction = str(rng.randint(100000, 999999))
            if i == 2:
                fraction = fraction[:rng.randint(1, 5)]
            start = f"{year}-03-01T" if prefix else ""
            end = f"{year}0301" if compact else suffix
            zone = rng.choice(["+000000", "-02:03:04"]) if offset else ""
            values.append(f"{start}12:34:{50+i}{zone}.{fraction}{end}")
    f = dict(name="stamp", type=kind, format=fmt, constraints=dict(unique=True))
    return cases.package([("data", dict(fields=[f]), [[v] for v in values])])


def corpus(kind, seed):
    jobs = [diff.generate(seed, kind, i) for i in range(128)]
    if kind != "relations":
        make = temporal if kind == "datetime" else boundary
        jobs.extend(make(random.Random(f"{seed}/boundary/{kind}/{i}"), i) for i in range(72))
    check(len({diff.encode(job) for job in jobs}) == len(jobs), f"Duplicate input in {kind}")
    return jobs


@contextmanager
def engine(source, change=None):
    # Reports may live inside the checkout. During a copy, a concurrent
    # moon test can discover the partial source tree before moon.mod exists.
    with tempfile.TemporaryDirectory(prefix="moonfriction-mutant-") as folder:
        root = Path(folder)
        for name in ("src", ".mooncakes"):
            shutil.copytree(source / name, root / name)
        for name in ("moon.mod", "package.json"):
            shutil.copyfile(source / name, root / name)
        (root / "scripts").mkdir()
        for script in (ROOT / "scripts").glob("*.mjs"):
            shutil.copyfile(script, root / "scripts" / script.name)
        if change:
            file = (root / "scripts" / (change.file + ".mjs") if change.kind == "csv"
                    else root / "src/core" / (change.file + ".mbt"))
            code = file.read_text(encoding="utf8")
            if code.count(change.old) != 1:
                raise RuntimeError("Expected exactly one mutation site in " + file.name)
            file.write_text(code.replace(change.old, change.new), encoding="utf8")
        subprocess.run(["moon", "build", "--target", "js", "--release"], cwd=root, check=True)
        with diff.worker(root, root / "scripts/differential.mjs") as run:
            yield run


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def size(job):
    return dict(rows=sum(len(x) for x in row_ids(job).values()),
                fields=sum(len(t["schema"]["fields"]) for t in job["descriptor"]["resources"]))


def save_witness(out, label, seed, kind, index, job, truth, observed, run, control=None):
    details = dict(seed=seed, index=index, mutant=label if control else None)
    ids = row_ids(job)
    original = dict(kind=kind, input=job, expected=truth, actual=observed,
                    signature=signature(truth, observed, ids), original_rows=ids, **details)
    diff.write(out / (label + ".json"), original)
    evaluate = lambda x: run(kind, [x])[0]
    baseline = (lambda x: control(kind, [x])[0]) if control else None
    small = dict(minimize(kind, job, truth, observed, evaluate, baseline), **details)
    file = label + ".reduced.json"
    diff.write(out / file, small)
    # Re-read the artifact. The saved output is never a substitute for executing both sides.
    saved = json.loads((out / file).read_text(encoding="utf8"))
    check(replay(saved, run, control) == "reproduced", "Lost witness on disk")
    check(saved["signature"] == original["signature"], "Changed mismatch signature")
    for candidate, mapping in reductions(kind, saved["input"], saved["original_rows"]):
        truth = diff.oracle(kind, candidate)
        if signature(truth, evaluate(candidate), mapping) == saved["signature"]:
            check(baseline and baseline(candidate) != truth, "A smaller witness still exists")
    check(size(saved["input"])["rows"] < size(job)["rows"] or not control,
          "Injected fault did not yield a smaller row set")
    return dict(index=index, original=size(job), reduced=size(saved["input"]),
                attempts=saved["attempts"], signature=saved["signature"], replay=file)


def replay(saved, run, control):
    job, kind = saved["input"], saved["kind"]
    if kind == "csv":
        truth = diff.oracle(kind, job)
        check(control and control(kind, [job])[0] == truth == saved["expected"], "Clean decoder changed")
        observed = csv_result(run, job)
        if observed == truth:
            return "agrees"
        if truth == dict(ok=False, error="encoding") and observed == saved["actual"] == dict(
                ok=False, error="unclassified-decoder"):
            return "reproduced"
        return "changed"
    check(kind in KINDS, "Unknown suite")
    ids = row_ids(job)
    mapping = saved["original_rows"]
    check({k: len(v) for k, v in ids.items()} == {k: len(v) for k, v in mapping.items()},
          "Invalid row map")
    truth = diff.oracle(kind, job)
    actual = run(kind, [job])[0]
    if control:
        check(control(kind, [job])[0] == truth, "Pristine module also failed on mutant witness")
    if actual == truth:
        return "agrees"
    if (signature(truth, actual, mapping) == saved["signature"] and
            truth == saved["expected"] and actual == saved["actual"]):
        return "reproduced"
    return "changed"


def csv_result(run, job):
    # differential.mjs only classifies the exact Node decoder code. A worker
    # crash or a different exception must not count as a detected mutation.
    result = run("csv", [job])[0]
    if "exception" in result:
        message = result["exception"].splitlines()[0]
        check(message.startswith("TypeError") and "x.csv" in message and job["encoding"] in message,
              result["exception"])
        return dict(ok=False, error="unclassified-decoder")
    return result


def decoder_mutation(out, label, baseline, run):
    witnesses = []
    total = hits = 0
    for encoding in ("utf-16be", "utf-16le"):
        complete = "c0\r\n北\r\n".encode(encoding)
        for raw in (complete, complete + b"\xff", b"\xff"):
            job = dict(encoding=encoding, data=base64.b64encode(raw).decode(),
                       width=1, dialect=dict(header=True, delimiter=",", doubleQuote=True), chunk=1)
            total += 1
            truth = diff.oracle("csv", job)
            check(baseline("csv", [job])[0] == truth, ("Clean decoder", job, truth))
            observed = csv_result(run, job)
            if raw == complete:
                check(truth["ok"] and observed == truth, ("Valid UTF-16 changed", job))
                continue
            check(truth == dict(ok=False, error="encoding") and
                  observed == dict(ok=False, error="unclassified-decoder"), (job, truth, observed))
            hits += 1
            if len(raw) == 1:
                name = f"{label}-{encoding}.reduced.json"
                diff.write(out / name, dict(kind="csv", mutant=label, input=job, expected=truth, actual=observed))
                check(replay(json.loads((out / name).read_bytes()), run, baseline) == "reproduced", name)
                witnesses.append(name)
    return dict(kind="csv", site="scripts/cli.mjs", cases=total, mismatches=hits,
                code=CHANGES[label].code, replay=witnesses)


def self_test():
    # A reducer comparing only {ok,errors} would confuse a different record,
    # diagnostic code or field with the original failure.
    clean = dict(ok=True, errors=[])
    def bad(i, field="x", code="type"):
        return dict(ok=False, errors=[["data", i, field, code]])
    a, b = {"data": [1, 2]}, {"data": [2]}
    target = signature(clean, bad(2), a)
    check(signature(clean, bad(1), b) == target, "Renumbered witness rejected")
    for other in [signature(clean, bad(1), a), signature(clean, bad(1, "y"), b),
                  signature(clean, bad(1, code="required"), b), signature(bad(1), clean, b)]:
        check(other != target, "Switched witnesses")
    one = cases.package([("data", dict(fields=[field("x", "string")]), [["x"]])])
    check(not list(reductions("schema", one, row_ids(one))), "Deleted final row or column")
    try:
        row_ids(dict(resources=[dict(name="data", csv="x\n")]))
    except ValueError:
        return
    raise AssertionError("Empty witness accepted")


def suite(args, baseline):
    report = dict(seed=args.seed, baseline={}, mutants={}, controls={})
    inputs = {}
    errors = 0
    for kind in KINDS:
        jobs = corpus(kind, args.seed)
        truth = [diff.oracle(kind, x) for x in jobs]
        inputs[kind] = jobs, truth
        observed = baseline(kind, jobs)
        failed = [i for i, y in enumerate(observed) if y != truth[i]]
        errors += len(failed)
        files = [save_witness(args.out, f"baseline-{kind}-{i}", args.seed, kind, i,
                              jobs[i], truth[i], observed[i], baseline) for i in failed[:4]]
        report["baseline"][kind] = dict(cases=len(jobs), mismatches=len(failed), examples=files,
                                        sha256=hashlib.sha256(diff.encode(jobs).encode()).hexdigest())
        print("baseline", kind, len(failed), "mismatches in", len(jobs), flush=True)
    report["baseline_mismatches"] = errors
    if errors or args.probe_only:
        diff.write(args.out / "report.json", report)
        return int(bool(errors))
    for label, change in [("row-index-control", CONTROL), *CHANGES.items()]:
        kind = change.kind
        if kind == "csv":
            with engine(args.source, change) as run:
                summary = decoder_mutation(args.out, label, baseline, run)
                report["mutants"][label] = summary
                report["baseline"][kind] = dict(cases=summary["cases"], mismatches=0)
                print(label, summary["mismatches"], "mismatches in", summary["cases"], flush=True)
            continue
        jobs, truth = inputs[kind]
        with engine(args.source, change) as run:
            observed = run(kind, jobs)
            hits = []
            for i, actual in enumerate(observed):
                if actual == truth[i]:
                    continue
                delta = signature(truth[i], actual, row_ids(jobs[i]))
                if change is CONTROL:
                    raise AssertionError(f"Negative control failed at {kind}/{i}: {delta}")
                check(any(x[-1] == change.code for x in delta[change.direction]),
                      f"Unexpected mutation effect at {label}/{i}: {delta}")
                hits.append(i)
            if change is CONTROL:
                report["controls"][label] = dict(cases=len(jobs), mismatches=0)
                continue
            check(hits, "Undetected mutant: " + label)
            # Prefer one that flips the verdict, then the first generated case.
            i = min(hits, key=lambda j: observed[j]["ok"] == truth[j]["ok"])
            witness = save_witness(args.out, label, args.seed, kind, i, jobs[i],
                                   truth[i], observed[i], run, baseline)
            report["mutants"][label] = dict(kind=kind, site=f"src/core/{change.file}.mbt",
                                            cases=len(jobs), mismatches=len(hits), **witness)
            print(label, len(hits), "mismatches,", witness["original"], "->", witness["reduced"], flush=True)
    report["detected"] = len(report["mutants"])
    report["injected"] = len(CHANGES)
    diff.write(args.out / "report.json", report)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "work/0380/mutation/run")
    parser.add_argument("--source", type=Path, default=ROOT, help="MoonBit checkout with resolved .mooncakes")
    parser.add_argument("--seed", type=int, default=380038)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--probe-only", action="store_true", help="Run only the unmodified implementation")
    mode.add_argument("--replay", type=Path, help="Rebuild and rerun an exported original or reduced case")
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    self_test()
    with engine(args.source) as baseline:
        if args.replay:
            saved = json.loads(args.replay.read_text(encoding="utf8"))
            label = saved["mutant"]
            if label is None:
                result = replay(saved, baseline, None)
                print("baseline", result)
                return int(result != "agrees")
            with engine(args.source, CHANGES[label]) as run:
                result = replay(saved, run, baseline)
                print(label, result)
                return int(result != "reproduced")
        return suite(args, baseline)


if __name__ == "__main__":
    raise SystemExit(main())
