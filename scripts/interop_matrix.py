"""Reproduce import regressions, reduce disagreements, and compare typed keys."""

import argparse
import csv
from datetime import datetime, timedelta
from io import StringIO
import json
from pathlib import Path
import subprocess
import tempfile

from exchange_writers import check, exchange, CLI

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "docs/benchmarks/interop-v1.json"
NOV = "b2f5e1534883ca317d0a9ec5519853f921a5d31a"
MODES = ("validate", "validate-external")


def write_table(root, title, field, values, path="rows.csv", raw=None, **schema):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("w", encoding="utf8", newline="") as f:
        if raw is not None:
            f.write("t\n" + raw + "\n")
        else:
            csv.writer(f).writerows([["t"]] + [[v] for v in values])
    return dict(
        name=title, path=path, encoding="utf-8", schema=dict(fields=[dict(name="t", **field)], **schema)
    )


def pack(root, *tables):
    manifest = root / "datapackage.json"
    manifest.write_text(json.dumps(dict(resources=list(tables)), ensure_ascii=False), encoding="utf8")
    return manifest


def read(cli, manifest, mode="validate", *flags, warnings=None):
    p = subprocess.run(["node", cli, mode, manifest, *flags], capture_output=True, timeout=30)
    check(p.returncode in (0, 1), (mode, p.returncode, p.stderr[:200]))
    report = json.loads(p.stdout)
    errors = [[e["code"], e["row"]] for e in report["errors"]]
    check(
        report["ok"] is (not errors)
        and (errors or report.get("complete", True))
        and p.returncode == int(bool(errors)),
        report,
    )
    if warnings is not None:
        observed = [[e["code"], e["row"]] for e in report.get("warnings", [])]
        check(observed == warnings and report.get("warning_count", 0) == len(warnings),
              (mode, flags, report, warnings))
    return errors


def reference_read(manifest):
    import frictionless

    report = frictionless.Package(str(manifest)).validate()
    check(
        not report.errors
        and len(report.tasks) == len(json.loads(manifest.read_text(encoding="utf8"))["resources"]),
        report,
    )
    return [[e.type, e.row_number - 1] for t in report.tasks for e in t.errors]


def expected(kind, mask, value):
    try:
        parsed = datetime.strptime(value, mask)
    except ValueError:
        return None
    return {"date": parsed.date(), "time": parsed.timetz(), "datetime": parsed}[kind]


def calendar_cases():
    # Vary one dimension at a time so the old commit and the current validator
    # get exactly the same file, including the negative control groups.
    for mask in ["%Y", "%Y-%m", "%Y年%m月%d日", "%Y%m%d", "%Y-%j", "%G-W%V-%u"]:
        dates = [
            datetime(y, m, d)
            for y, m, d in [(1900, 1, 1), (2000, 2, 29), (2023, 12, 31), (2024, 12, 31)]
        ]
        if mask == "%G-W%V-%u":
            yield "date", mask, ["%04d-W%02d-%d" % tuple(d.isocalendar()) for d in dates]
        else:
            yield "date", mask, [d.strftime(mask) for d in dates]
    yield "date", "%Y-%j", ["2020-366", "2023-366", "2024-366", "2100-366", "2023-001"]
    yield "date", "%Y-%j", ["2022-000", "2024-367", "9999-366"]
    yield "date", "%Y年%m月%d日", ["1900年02月29日", "2024年04月31日"]
    for mask in ("%f", "%H:%M.%f", "%f%H:%M:%S"):
        yield (
            "time",
            mask,
            [
                d.strftime(mask)
                for d in [datetime(2020, 1, 1, 13, 22, 44, 123456), datetime(2023, 1, 1, 23, 58, 0, 7)]
            ],
        )
    yield "time", "%f", ["4", "0070", "123456"]
    yield "time", "%f", ["1234567", "-1", "a"]
    yield "datetime", "%Y%m%d-%f", ["20240229-000123", "20240101-1"]
    yield (
        "datetime",
        "%Y年%m月%d日_%f_%H%M%S%z",
        ["2024年02月29日_123_123020+0800", "2024年02月29日_4_120000-0400"],
    )


def typed_join(root, cli, field, inputs, dates, reference):
    # Row identity comes from separate, single-valued tests. A swapped key
    # must fail, even if that date would be valid somewhere else.
    fmt = "default"
    if field["type"] == "datetime" and "%z" not in field["format"]:
        fmt = "%Y-%m-%dT%H:%M:%S.%f"
    fk = dict(fields="t", reference=dict(resource="known", fields="t"))
    for raw, date in zip(inputs, dates):
        when = (
            date
            if isinstance(date, datetime)
            else datetime.combine(datetime(2000, 1, 1), date)
            if field["type"] == "time"
            else datetime.combine(date, datetime.min.time())
        )
        delta = timedelta(days=1) if field["type"] == "date" else timedelta(microseconds=1)
        other = when + delta
        if field["type"] == "date":
            other = other.date()
        if field["type"] == "time":
            other = other.timetz()
        for key, valid in [(date, True), (other, False)]:
            canonical = (
                key.isoformat(timespec="microseconds")
                if field["type"] == "datetime"
                else key.isoformat()
            )
            parent = write_table(
                root,
                "known",
                dict(type=field["type"], format=fmt),
                [canonical],
                "keys.csv",
                primaryKey="t",
            )
            child = write_table(root, "observed", field, [raw], foreignKeys=[fk])
            manifest = pack(root, parent, child)
            for m in MODES:
                errors = read(cli, manifest, m)
                check(
                    errors == ([] if valid else [["foreign-key", 1]]), (m, field, raw, canonical, errors)
                )
            if reference:
                errors = reference_read(manifest)
                check(errors == ([] if valid else [["foreign-key", 1]]), (field, raw, canonical, errors))


def reduce_failure(values, predicate):
    # Deterministic delta debugging. Recheck the same error class on every
    # deletion and require a final replay. Never reduce to an empty table.
    values = list(values)
    check(values and predicate(values), "not a counterexample")
    width = max(1, len(values) // 2)
    while width:
        for i in range(0, len(values), width):
            trial = values[:i] + values[i + width :]
            if trial and predicate(trial):
                values = trial
                break
        else:
            width //= 2
    check(
        predicate(values)
        and all(
            not predicate(values[:i] + values[i + 1 :]) for i in range(len(values)) if len(values) > 1
        ),
        "unstable witness",
    )
    return values


def exercise(root, opts):
    findings = []
    failures = []
    matrix = []
    for kind, mask, values in calendar_cases():
        field = dict(type=kind, format=mask)
        oracle = [expected(kind, mask, value) for value in values]
        rejected = [i for i, v in enumerate(oracle, 1) if v is None]
        target = [["type", i] for i in rejected]

        def materialize(rows):
            return pack(root, write_table(root, "rows", field, rows))

        manifest = materialize(values)
        if opts.reference:
            import frictionless

            reader = frictionless.Field.from_descriptor(dict(name="t", **field))
            actual = [reader.read_cell(v)[0] for v in values]
            check(actual == oracle, (field, values, actual, oracle))
            check(reference_read(manifest) == [["type-error", i] for i in rejected], (field, values))
        matrix.append(
            dict(
                field=field,
                inputs=values,
                python=[v.isoformat() if v else None for v in oracle],
                invalid=rejected,
            )
        )
        for label, cli, mode in [("current", opts.cli, mode) for mode in MODES] + [
            (tag, path, "validate")
            for tag, path in [("november", opts.baseline_cli), ("before", opts.previous_cli)]
            if path
        ]:
            errors = read(cli, materialize(values), mode)
            if errors == target:
                continue
            if label != "current" and rejected:
                # Historical evidence here is for false rejection of valid data.
                # An unsupported mask does not prove invalid data was checked.
                continue
            code = errors[0][0] if errors else "missing-error"

            def different(rows):
                need = [
                    ["type", i] for i, val in enumerate(rows, 1) if expected(kind, mask, val) is None
                ]
                observed = read(cli, materialize(rows), mode)
                return observed != need and (observed[0][0] if observed else "missing-error") == code

            small = reduce_failure(values, different)
            # For a single row, retain its acceptance class during further
            # deletions. Invalid dates must never explain a false rejection.
            if len(small) == 1:
                valid = expected(kind, mask, small[0]) is not None

                def keep(chars):
                    candidate = "".join(chars)
                    return (expected(kind, mask, candidate) is not None) == valid and different(
                        [candidate]
                    )

                small = ["".join(reduce_failure(small[0], keep))]
                if opts.reference:
                    cell, error = reader.read_cell(small[0])
                    check(
                        cell == expected(kind, mask, small[0]) and bool(error) != valid,
                        (small, cell, error),
                    )
            if label != "current":
                for m in MODES:
                    check(not read(opts.cli, materialize(small), m), (field, m, small))
            witness = dict(
                source=label,
                mode=mode,
                field=field,
                original=values,
                reduced=small,
                errors=read(cli, materialize(small), mode),
            )
            if label == "current":
                failures.append(witness)
            else:
                check(code in ("type", "unsupported"), witness)
                findings.append(witness)
        if not rejected and not failures:
            typed_join(root, opts.cli, field, values, oracle, opts.reference)
    return matrix, findings, failures


def paths(root, opts):
    cases = []
    good = [
        "./data.csv",
        "d/./data.csv",
        "d//data.csv",
        "数据/./观测 A.csv",
        "data/.hidden.csv",
        "d//./data.csv",
    ]
    unsafe = ["../outside.csv", "d/../data.csv", "/absolute.csv", "C:/volume.csv"]
    for path in good + unsafe + [".hidden/data.csv"]:
        # The invalid cases get no filesystem operations on their descriptor path.
        table = write_table(
            root,
            "rows",
            dict(type="string"),
            ["中文", "🚂"],
            path if path not in unsafe else "fixture.csv",
        )
        table["path"] = path
        manifest = pack(root, table)
        target = [["descriptor", 0]] if path in unsafe else []
        entry = dict(path=path, accepted=not target)
        for m in MODES:
            check(read(opts.cli, manifest, m) == target, (path, m))
            if path == ".hidden/data.csv":
                for flag in ("--strict", "--reference-frictionless"):
                    check(read(opts.cli, manifest, m, flag, warnings=[]) == [], (path, m, flag))
        if opts.reference and path not in unsafe:
            check(not reference_read(manifest), path)
            entry["reference"] = True
        if opts.baseline_cli and path not in unsafe:
            entry["november"] = read(opts.baseline_cli, manifest)
            check(
                entry["november"] == ([] if path in ("data/.hidden.csv", ".hidden/data.csv") else [["descriptor", 0]]), entry
            )
        cases.append(entry)
    return cases


def differences(root, opts):
    # These are reviewed differences, not general exceptions to the oracle.
    cases = []
    for reason, field, value, allowed, ref in [
        ("full-date", dict(type="date"), "2024-1-1", False, True),
        ("explicit-zone", dict(type="datetime"), "2024-01-01T12:00:00", False, True),
        ("ambiguous", dict(type="date", format="any"), "01/02/2024", False, True),
        ("expanded-gYear", dict(type="year"), "20241", True, False),
        ("strict-CSV", dict(type="string"), '"unfinished', False, True),
        ("strict-CSV", dict(type="string"), '"value"tail', False, True),
    ]:
        raw = value if reason == "strict-CSV" else None
        if raw:
            try:
                list(csv.reader(StringIO(raw + "\n"), strict=True))
            except csv.Error:
                pass
            else:
                raise ValueError("invalid CSV control no longer rejected")
        manifest = pack(root, write_table(root, "rows", field, [value], raw=raw))
        entry = dict(input=value, basis=reason, field=field, accepted=allowed)
        # Keep accepted as the historical strict verdict. Re-read exactly
        # the same bytes with each CLI policy, including the default alias.
        default = not raw
        warning = {"full-date": "date-unpadded", "explicit-zone": "datetime-no-zone",
                   "ambiguous": "date-ambiguous"}.get(reason)
        repair = "csv-unclosed-quote" if value == '"unfinished' else "csv-trailing-text"
        entry.update(default_cli=default, reference_cli=ref)
        for flag, accepts, diagnostic in [
            ("--strict", allowed, None), (None, default, warning),
            ("--compat-frictionless", default, warning),
            ("--reference-frictionless", ref, repair if raw else warning)
        ]:
            target = [] if accepts else [["csv" if raw else "type", 1]]
            flags = [flag] if flag else []
            for m in MODES:
                errors = read(opts.cli, manifest, m, *flags, warnings=[[diagnostic, 1]] if diagnostic else [])
                check(errors == target, (entry, m, flag, errors))
        if opts.reference:
            check(reference_read(manifest) == ([] if ref else [["type-error", 1]]), entry)
            if reason == "expanded-gYear":
                from conformance import schema_probe

                check(schema_probe(root, "year", "gYear", None, value) == (True, True), entry)
            entry["reference"] = ref
        cases.append(entry)
    return cases


def constraints(root, opts):
    results = []
    for field, values, code, rows in [
        (dict(type="string", constraints=dict(maxLength=1)), ["🚂", "中", "e\u0301"], "maxLength", [3]),
        (dict(type="integer", constraints=dict(unique=True)), ["1", "01"], "unique", [2]),
        (dict(type="integer", constraints=dict(enum=[1, 2])), ["01", "02", "003"], "enum", [3]),
        (
            dict(type="number", constraints=dict(minimum=1.5, maximum=3)),
            ["1.5", "3", "3.1"],
            "maximum",
            [3],
        ),
        (
            dict(type="boolean", trueValues=["有"], falseValues=["无"]),
            ["有", "无", "maybe"],
            "type",
            [3],
        ),
        (dict(type="object", constraints=dict(minLength=1)), ["{}", '{"k":0}'], "minLength", [1]),
        (dict(type="array", constraints=dict(maxLength=1)), ["[]", "[1,2]"], "maxLength", [2]),
        (dict(type="string", constraints=dict(pattern="[a-z]+")), ["a", "3", "b"], "pattern", [2]),
        (dict(type="duration"), ["P1D", "PT24H", "PX"], "type", [3]),
        (dict(type="string"), ['中,"🌞"\n第二行'], "csv", []),
    ]:
        manifest = pack(root, write_table(root, "rows", field, values))
        expected = [[code, row] for row in rows]
        if opts.reference:
            check([e[1] for e in reference_read(manifest)] == rows, (field, values, rows))
        for m in MODES:
            check(read(opts.cli, manifest, m) == expected, (field, values, expected))
        results.append(dict(field=field, inputs=values, errors=expected))
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cli", type=Path, default=CLI)
    p.add_argument("--baseline-cli", type=Path, help="built CLI at November cutoff commit")
    p.add_argument("--previous-cli", type=Path, help="built CLI at v0.44.4")
    p.add_argument(
        "--reference", action="store_true", help="requires requirements-exchange.txt and xmllint"
    )
    p.add_argument(
        "--output", type=Path, help="write machine-readable evidence including reduced failures"
    )
    p.add_argument("--check", action="store_true", help="compare all evidence with checked-in results")
    opts = p.parse_args()
    if opts.output and opts.output.resolve() == SNAPSHOT.resolve():
        p.error("write a separate candidate file and review the diff first")
    if opts.check and not (opts.reference and opts.baseline_cli and opts.previous_cli):
        p.error("--check requires --reference and both historical binaries")
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        tests, prior, changes = exercise(directory, opts)
        result = dict(profile="v1-import-probes/1", calendar=tests, prior=prior, unexpected=changes)
        if not changes:
            result.update(
                paths=paths(directory, opts),
                differences=differences(directory, opts),
                constraints=constraints(directory, opts),
            )
            if opts.reference:
                result.update(exchange=exchange(opts.cli))
        if opts.baseline_cli and not changes:
            result["november"] = NOV
            check(
                any(d["source"] == "november" and d["field"]["format"] == "%Y年%m月%d日" for d in prior),
                "wrong cutoff baseline",
            )
        if opts.previous_cli and not changes:
            result["before"] = "0.44.4"
            check(
                {"%f", "%Y-%j"} <= {d["field"]["format"] for d in prior if d["source"] == "before"},
                "wrong previous baseline",
            )
    encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if opts.output:
        opts.output.parent.mkdir(exist_ok=True, parents=True)
        opts.output.write_bytes(encoded.encode())
    check(not changes, changes)
    if opts.check:
        check(
            result == json.loads(SNAPSHOT.read_text(encoding="utf8")),
            "review new differences before changing the committed record",
        )
    print(
        json.dumps(
            dict(
                reference=opts.reference,
                calendar=len(tests),
                typed_pairs=sum(sum(v is not None for v in g["python"]) for g in tests),
                paths=len(result["paths"]),
                constraints=len(result["constraints"]),
                reviewed_differences=len(result["differences"]),
                historical_reductions=len(prior),
                unexpected=len(changes),
            )
        )
    )


if __name__ == "__main__":
    main()
