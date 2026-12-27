"""Test mixed calendar directives with Frictionless 5.21.0 and four real CLI paths.

Run after sh scripts/build.sh, using Python 3.12 and scripts/requirements-reference.txt:
python scripts/test_calendar_combinations.py --binary ./moonfriction --output results.json
Use --case NAME from that report to repeat one package. No external fixture files.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

import frictionless

from test_native_exchange import HERE, check, reference, scalar, write

HOSTS = ("native", "native-external", "node", "node-external")
PATHS = ("./日 历//./主表.csv", "班次/./明细.csv")
DIALECT = dict(delimiter="|", escapeChar="\\", doubleQuote=False)
ORDINAL = "%Y-%m-%d (%j)"
ZONED = "%Y年%m月%d日（第%j天） %H:%M%z"


def parse(kind, fmt, raw):
    parsed = datetime.strptime(raw, fmt)
    return parsed.date() if kind == "date" else parsed


def joins():
    # In every pair the second child has a different region and instant. Swapping
    # just the latter leaves two known components but no matching composite key.
    for name, fmt, samples in [
        ("ordinal", ORDINAL, ["2024-03-01 (060)", "2023-12-31 (366)"]),
        ("zoned", ZONED, ["2024年03月01日（第060天） 00:15+0800", "2023年12月31日（第366天） 23:45-04:00"]),
        ("week", "%Y-%m-%d (%W-%w)", ["2024-03-01 (09-4)", "2024-12-01 (53-3)"]),
        ("no-weekday", "%Y-%m-%d (%W)", ["2024-03-01 (09)", "2024-02-29 (00)"]),
        ("ordinal-over-week", "%Y-%m-%d (%U-%w / %j)", ["2024-03-01 (11-2 / 060)", "2024-04-01 (02-1 / 061)"]),
        ("iso-year", "%Y-%m-%d (%G-W%V-%u)", ["2021-01-01 (2020-W53-7)", "2024-07-01 (2025-W01-1)"]),
    ]:
        zoned = "%z" in fmt
        kind = "datetime" if zoned else "date"
        canonical = "%Y-%m-%dT%H:%M:%S%z" if zoned else "%Y-%m-%d"
        values = [parse(kind, fmt, s) for s in samples]
        if zoned:
            values = [v.astimezone(timezone.utc) for v in values]
        check(values[0] != values[1], name)
        key = ["地区", "时间"]
        resources = []
        for title, path, pattern in [("days", PATHS[0], canonical), ("orders", PATHS[1], fmt)]:
            fields = [dict(name=key[0], type="string"), dict(name=key[1], type=kind, format=pattern)]
            resources.append(dict(name=title, path=path, encoding="utf-8", schema=dict(fields=fields)))
        resources[0]["schema"]["primaryKey"] = key
        resources[1]["schema"]["foreignKeys"] = [dict(fields=key, reference=dict(resource="days", fields=key))]
        resources[1]["dialect"] = DIALECT
        regions = ['东|"港"\n站', "西站"]
        for mode in ["valid", "foreign-key"] + (["primary-key-duplicate"] if zoned else []):
            parents = [[region, v.strftime(canonical)] for region, v in zip(regions, values)]
            children = [[region, raw] for region, raw in zip(regions, samples)]
            if mode == "foreign-key":
                children[1][1] = samples[0]
            elif mode == "primary-key-duplicate":
                parents.append([regions[0], parse(kind, fmt, samples[0]).strftime(canonical)])
            yield dict(name=f"{name}-{mode}", resources=resources,
                       data={PATHS[0]: parents, PATHS[1]: children}), ([] if mode == "valid" else [mode])


def constraints():
    # Calendar text disagrees with the ordinal even at both inclusive bounds.
    first, second = "2024-03-01 (060)", "2024-02-29 (061)"
    lo, hi = "2024-02-29 (060)", "2024-03-01 (061)"
    for name, kind, fmt, rules, valid, invalid, codes in [
        ("limits", "date", ORDINAL, dict(minimum=lo, maximum=hi, unique=True), [first, second],
         [lo, "2024-03-01 (059)", "2024-02-29 (062)", "2024-02-29 (000)",
          "2024-02-29 (367)", "2024-13-01 (060)", "2024-01-32 (060)"],
         ["unique", "minimum", "maximum", "type", "type", "type", "type"]),
        ("members", "date", ORDINAL, dict(enum=[lo, hi]), [first, second], ["2024-03-01 (062)"], ["enum"]),
        ("zone-unique", "datetime", ZONED, dict(unique=True), ["2024年03月01日（第060天） 00:15+0800"],
         ["2024年02月28日（第059天） 16:15Z", "2024年02月29日（第060天） 00:15+2460"],
         ["unique", "type"]),
        ("week-range", "date", "%Y-%m-%d (%U-%w / %j)", {}, ["2024-03-01 (11-2 / 060)"],
         ["2024-03-01 (54-2 / 060)", "2024-03-01 (11-7 / 060)"], ["type", "type"]),
    ]:
        for suffix, rows, expected in [("valid", valid, []), ("invalid", valid + invalid, codes)]:
            field = dict(type=kind, format=fmt, constraints=rules)
            yield scalar(f"{name}-{suffix}", rows, field, PATHS[0], DIALECT), expected


def typed_rows(case, path, records):
    # Check the reference reader's actual typed fields against strptime on the
    # original text. ISO spelling retains the offset that equality would ignore.
    typed = {}
    for resource, table in zip(frictionless.Package(str(path)).resources, case["resources"], strict=True):
        name = table["name"]
        field = table["schema"]["fields"][1]
        values = []
        for row, raw in zip(resource.read_rows(), records[name], strict=True):
            try:
                value = parse(field["type"], field["format"], raw[1])
            except ValueError:
                value = None
            observed = row[field["name"]]
            check(type(observed) is type(value) and
                  (value is None or observed.isoformat() == value.isoformat()), (name, raw, value, observed))
            values.append((raw[0], value))
        typed[name] = values
    return typed


def expected(case, path, spans, records, codes):
    typed = typed_rows(case, path, records)
    errors, counts = reference(path)
    check(counts == {name: len(rows) for name, rows in records.items()}, counts)
    check([error["code"] for error in errors] == codes, (case["name"], errors, codes))
    if "days" in typed:
        # Verify the complete reference join by typed tuples, including line
        # numbers for the first occurrence of a duplicate primary key.
        first = {}
        issues = []
        for row, key in enumerate(typed["days"], 1):
            if key in first:
                issues.append(("days", row, "primary-key-duplicate"))
            else:
                first[key] = row
        issues += [("orders", row, "foreign-key") for row, key in enumerate(typed["orders"], 1) if key not in first]
        check([(e["resource"], e["row"], e["code"]) for e in errors] == issues, (case["name"], errors, issues))
        for error in errors:
            if error["code"] == "primary-key-duplicate":
                key = typed["days"][error["row"] - 1]
                error["firstOccurrence"] = spans["days"][first[key] - 1]
    for error in errors:
        error["source"] = spans[error["resource"]][error["row"] - 1]
    return errors, {k: [v.isoformat() if v is not None else None for _, v in rows] for k, rows in typed.items()}


def observe(binary, host, path, records, errors):
    native = host.startswith("native")
    external = host.endswith("-external")
    if native:
        command = [binary, "validate", path] + (["--external"] if external else [])
    else:
        command = ["node", HERE / "cli.mjs", "validate-external" if external else "validate", path]
    if external:
        command += ["--memory-mib", "1"]
    proc = subprocess.run(command, capture_output=True, timeout=30,
                          env={**os.environ, "PATH": ""} if native else None)
    try:
        result = json.loads(proc.stderr if proc.returncode == 2 else proc.stdout)
    except json.JSONDecodeError:
        return dict(exit=proc.returncode, stdout=proc.stdout[:512].decode(errors="replace"),
                    stderr=proc.stderr[:512].decode(errors="replace"))
    # External passes may emit duplicates after the per-row failures.
    keys = ("resource", "field", "row", "code", "source", "firstOccurrence")
    observed = [{k: e[k] for k in keys if k in e} for e in result["errors"]]
    def order(error):
        return tuple(error[k] for k in keys[:4])
    # In-memory validation can omit invalid tables from its resources list.
    counts = [dict(name=k, rows=len(rows)) for k, rows in records.items()]
    complete = result.get("complete") is True and result.get("error_count") == len(errors)
    valid = not errors
    if (proc.returncode != int(not valid) or result["ok"] is not valid or
            ((native or external) and not complete) or
            ((valid or external) and result.get("resources") != counts) or
            sorted(observed, key=order) != sorted(errors, key=order)):
        return dict(exit=proc.returncode, report=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--case")
    args = parser.parse_args()
    args.binary = args.binary.resolve()
    report = dict(python=platform.python_version(), frictionless=version("frictionless"),
                  hosts=list(HOSTS), cases=[], mismatches=[], runs=0)
    for case, codes in [*joins(), *constraints()]:
        if args.case and case["name"] != args.case:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            path, payload, spans, records = write(Path(tmp), case)
            errors, values = expected(case, path, spans, records, codes)
            report["cases"].append(dict(name=case["name"], sha256=sha256(payload).hexdigest(),
                                        values=values, errors=errors))
            for host in HOSTS:
                report["runs"] += 1
                mismatch = observe(args.binary, host, path, records, errors)
                if mismatch:
                    report["mismatches"].append(dict(case=case["name"], host=host, **mismatch))
    check(report["cases"], f"Unknown case {args.case}")
    report["valid"] = sum(not c["errors"] for c in report["cases"])
    report["invalid"] = len(report["cases"]) - report["valid"]
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("valid", "invalid", "runs", "mismatches")}, ensure_ascii=False))
    return int(bool(report["mismatches"]))


if __name__ == "__main__":
    raise SystemExit(main())
