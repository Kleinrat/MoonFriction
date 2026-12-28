"""Independent v1 package replay for Native and Node. Requires Frictionless 5.21.0.

Run with --freeze-only --output FILE to record inputs and reader observations
before building a candidate. Then use --binary FILE [--frozen FILE] [--output FILE].
All data are synthetic. No MoonFriction source or other test generators are imported.
"""
import argparse
import csv
from datetime import date, datetime
from hashlib import sha256
from importlib.metadata import version
import io
import json
from pathlib import Path
import subprocess
import tempfile

from frictionless import Package


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def sheet(rows):
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows(rows)
    return stream.getvalue()


def table(name, path, fields, **keys):
    return dict(name=name, path=path, encoding="utf-8", schema=dict(fields=fields, **keys))


def one(label, value, kind="string", *, path="rows.csv", raw=False, fmt=None, rules=None,
        warn=None, valid=True, year_xsd=None, logical=None):
    field = dict(name="值", type=kind)
    if fmt:
        field["format"] = fmt
    if rules:
        field["constraints"] = rules
    resource = table("items", path, [dict(name="n", type="integer"), field])
    data = "n,值\r\n1," + value if raw else sheet([["n", "值"], [1, value]])
    return dict(label=label, resources=[resource], files={path: data}, valid=valid,
                warnings=[warn] if warn else [], year_xsd=year_xsd, logical=logical)


def examples():
    # The six previous differences are controls. The holdout below is separate.
    case = one("full-date", "2024-1-1", "date", warn="date-unpadded")
    case["files"]["rows.csv"] = sheet([["n", "值"], [1, "2020-02-29"], [2, "2024-1-1"],
                                         [3, "2023-12-31"]])
    yield case
    yield one("ambiguous", "01/02/2024", "date", fmt="any", warn="date-ambiguous",
              logical="2024-01-02")
    yield one("expanded-year", "20241", "year", valid=False, year_xsd=True)
    yield one("hidden-directory", "甲", path=".hidden/data.csv")
    yield one("unclosed", '"unfinished\r\n', raw=True, warn="csv-unclosed-quote")
    yield one("after-quote", '"value"tail\r\n', raw=True, warn="csv-trailing-text")


def dates():
    for day in (date(1, 1, 1), date(2000, 2, 29), date(2400, 12, 9), date(9999, 9, 30)):
        original = f"{day.year:04}-{day.month}-{day.day}"
        for match in (True, False):
            target = day if match else day.replace(day=3)
            yield one(f"calendar-{day.year}-{int(match)}", original, "date",
                      rules=dict(enum=[target.isoformat()]), valid=match,
                      logical=day.isoformat(), warn="date-unpadded")
    for i, raw in enumerate(("1900-2-29", "2100-2-29", "2024-2-30", "2024-0-7",
                             "2024-4-31", "2024-13-1", "0000-01-01", "2024-1-0")):
        try:
            datetime.strptime(raw, "%Y-%m-%d")
        except ValueError:
            yield one(f"bad-calendar-{i}", raw, "date", valid=False)
        else:
            raise AssertionError(raw)
    for sep in ("/", "-", "."):
        for month, day in ((1, 11), (12, 3)):
            raw = f"{month}{sep}{day:02}{sep}2028"
            iso = date(2028, month, day).isoformat()
            for flip in (False, True):
                other = date(2028, day, month).isoformat()
                yield one(f"ambiguous-{'/-.'.index(sep)}-{month}-{int(flip)}", raw, "date",
                          fmt="any", rules=dict(enum=[other if flip else iso]),
                          valid=not flip, logical=iso, warn="date-ambiguous")
    for i, (raw, fmt, iso) in enumerate([
        ("29/02/2000", "any", "2000-02-29"), ("09/09/2023", "any", "2023-09-09"),
        ("12/03/2028", "%d/%m/%Y", "2028-03-12"), ("12/03/2028", "%m/%d/%Y", "2028-12-03"),
        ("2000年02月29日", "%Y年%m月%d日", "2000-02-29"),
    ]):
        yield one(f"explicit-{i}", raw, "date", fmt=fmt, logical=iso,
                  rules=dict(enum=[iso if fmt == "any" else raw]), path="资料 集//./观测.csv")
    yield one("too-early", "2024-2-29", "date", rules=dict(minimum="2024-03-01"),
              warn="date-unpadded", valid=False, logical="2024-02-29")
    yield one("upper-inclusive", "2024-3-1", "date", rules=dict(maximum="2024-03-01"),
              warn="date-unpadded", logical="2024-03-01")
    yield one("bad-any", "31/04/2023", "date", fmt="any", valid=False)


def years():
    # XSD 1.0 gYear and a four-character Python year have different domains.
    for i, raw in enumerate(("0001", "2028", "9999", "0000", "10000", "987654", "-0001",
                             "2028Z", "2028+14:00", "2028-14:00", "2028+14:01",
                             "01234", "-0000", "123", "20x8", "2028+00:60")):
        four = len(raw) == 4 and raw.isdecimal()
        xsd = raw in {"0001", "2028", "9999", "10000", "987654", "-0001",
                      "2028Z", "2028+14:00", "2028-14:00"}
        yield one(f"year-{i}", raw, "year", valid=four, year_xsd=xsd,
                  logical=int(raw) if four else None)


def quoted():
    # The enum is computed from the independent reader, including physical CR/LF.
    for i, (raw, repair) in enumerate([
        ('"雪,松"尾\n', "trailing-text"), ('"ab""cd"x\r\n', "trailing-text"),
        ('"a\r\nb"tail\r\n', "trailing-text"), ('"a" tail', "trailing-text"),
        ('"x\n第二行', "unclosed-quote"), ('"α,β\r\n', "unclosed-quote"),
        ('"""quote""\n', "unclosed-quote"), ('"x\r\n2,y\r\n', "unclosed-quote"),
        ('"legit\r\nquoted"\r\n', None), ('"含""引号"",逗号"\n', None),
        ('"a\nb""c\nd"\n', None), ('"🚆,é"\r\n', None),
    ]):
        [[expected]] = csv.reader(io.StringIO(raw, newline=""))
        for match in (True, False):
            yield one(f"quoted-{i}-{int(match)}", raw, raw=True, logical=expected,
                      rules=dict(enum=[expected if match else expected + "!"]),
                      warn="csv-" + repair if repair else None, valid=match)


def mixed():
    for i, path in enumerate((".field/.north/data.csv", "资料/.batch/区 A.csv",
                              "./a//.samples/./b.csv", "data/.sheet.csv")):
        for match in (True, False):
            yield one(f"path-{i}-{int(match)}", "站,北\n二", path=path,
                      rules=dict(enum=["站,北\n二" if match else "other"]), valid=match)
    for match in (True, False):
        # A month/day swap still matches an existing single day. Only the full
        # composite key distinguishes the correct interpretation.
        fields = [dict(name="id", type="integer"), dict(name="day", type="date")]
        names = ["id", "day"]
        parent = table("calendar", "master.csv", fields, primaryKey=names)
        link = dict(fields=names, reference=dict(resource="calendar", fields=names))
        child = table("visit", "log/.batch/visits.csv", [fields[0], dict(fields[1], format="any")],
                      foreignKeys=[link])
        files = {"master.csv": sheet([names, [1, "2025-03-05"], [2, "2025-05-03"]]),
                 child["path"]: sheet([names, [1, "03/05/2025" if match else "05/03/2025"],
                                        [2, "05/03/2025"]])}
        yield dict(label=f"composite-{int(match)}", resources=[parent, child], files=files,
                   valid=match, warnings=["date-ambiguous"] * 2)
    for match in (True, False):
        fields = [dict(name="day", type="date"), dict(name="choice", type="date", format="any"),
                  dict(name="y", type="year"), dict(name="note", type="string",
                       constraints=dict(enum=["alphabeta" if match else "alpha"]))]
        event = table("event", ".synthetic/.zone/data.csv", fields)
        text = 'day,choice,y,note\r\n2024-2-29,12/03/2028,1999,"alpha"beta\r\n'
        yield dict(label=f"combined-{int(match)}", resources=[event], files={event["path"]: text},
                   valid=match, warnings=["date-unpadded", "date-ambiguous", "csv-trailing-text"])


def observe(root, case):
    root.mkdir()
    manifest = root / "datapackage.json"
    manifest.write_bytes(encode(dict(resources=case["resources"])))
    malformed = []
    for path, text in case["files"].items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode())
        try:
            list(csv.reader(io.StringIO(text, newline=""), strict=True))
        except csv.Error:
            malformed.append(path)
    require(bool(malformed) == any(w.startswith("csv-") for w in case["warnings"]), case["label"])
    package = Package(str(manifest))
    report = package.validate()
    errors = []
    for task in report.tasks:
        for e in task.errors:
            code = e.note.split('"')[1] if e.type == "constraint-error" else e.type.removesuffix("-error")
            errors.append([code, task.name, e.row_number - 1])
    require(report.valid == case["valid"] == (not errors), (case["label"], errors))
    values = {}
    for resource, item in zip(package.resources, case["resources"], strict=True):
        csv_rows = csv.reader(io.StringIO(case["files"][item["path"]], newline=""))
        header = next(csv_rows)
        data = []
        for row, source in zip(resource.read_rows(), csv_rows, strict=True):
            cells = dict(zip(header, source, strict=True))
            logical = {}
            for field in item["schema"]["fields"]:
                name, kind = field["name"], field["type"]
                value = row[name]
                if isinstance(value, date):
                    value = value.isoformat()
                if kind == "string":
                    require(value == cells[name], (case["label"], value, cells[name]))
                if kind == "integer":
                    require(value == int(cells[name]), (case["label"], value))
                logical[name] = value
            data.append(logical)
        values[resource.name] = data
    if case.get("logical") is not None:
        require(values["items"][0]["值"] == case["logical"], (case["label"], values))
    return dict(case=case, errors=errors, values=values, strict_csv_rejected=malformed)


def freeze(root):
    require(version("frictionless") == "5.21.0", version("frictionless"))
    controls = list(examples())
    cases = controls + list(dates()) + list(years()) + list(quoted()) + list(mixed())
    records = [observe(root / case["label"], case) for case in cases]
    return dict(reference=version("frictionless"), controls=len(controls), holdout=len(cases)-len(controls),
                sha256=sha256(encode(records)).hexdigest(), records=records)


# SHA-256 of the generated inputs, independently observed rows, errors and
# declared policy before trying the new CLIs. Review reader drift separately.
FROZEN = "1adaff7bc9797f8bc161d533eefa2b416044647d6c443a4cbae0d12284ac41d6"
MODES = {"reference": ["--reference-frictionless"], "default": [], "strict": ["--strict"]}


def notice_locations(record):
    """Derive warning locations and physical line spans from the original CSV."""
    case = record["case"]
    found = []
    if not case["warnings"]:
        return found
    for resource in case["resources"]:
        name, path = resource["name"], resource["path"]
        reader = csv.DictReader(io.StringIO(case["files"][path], newline=""))
        start = 2
        for n, row in enumerate(reader, 1):
            for field in resource["schema"]["fields"]:
                raw = row[field["name"]]
                code = None
                if field["type"] == "date":
                    if field.get("format") == "any":
                        m, d, _ = map(int, raw.replace(".", "/").replace("-", "/").split("/"))
                        if m != d and max(m, d) <= 12:
                            code = "date-ambiguous"
                    elif raw != datetime.strptime(raw, "%Y-%m-%d").date().isoformat():
                        code = "date-unpadded"
                if field["type"] == "string" and path in record["strict_csv_rejected"]:
                    # Each malformed fixture has one string column and one record.
                    code, = [w for w in case["warnings"] if w.startswith("csv-")]
                if code:
                    found.append([code, name, n, field["name"], path, start, reader.line_num])
            start = reader.line_num + 1
    require(sorted(w[0] for w in found) == sorted(case["warnings"]), case["label"])
    return sorted(found)


def expected(record, mode):
    case = record["case"]
    if mode == "reference":
        return record["errors"], notice_locations(record)
    if record["strict_csv_rejected"]:
        return [["csv", case["resources"][0]["name"], 1]], []
    if case.get("year_xsd") is not None:
        return ([] if case["year_xsd"] else [["type", "items", 1]]), []
    if mode == "strict" and case["warnings"]:
        return [["type", w[1], w[2]] for w in notice_locations(record)], []
    return record["errors"], notice_locations(record)


def recovery(report, warnings):
    damaged = [w for w in warnings if w[0].startswith("csv-")]
    if not damaged:
        require("csvRecovery" not in report, "unexpected CSV repair")
        return
    warning, = damaged
    start, end = warning[-2:]
    audit = report["csvRecovery"]
    require(audit["complete"] and audit["repairCount"] == audit["affectedParts"] == 1,
            "CSV recovery counts")
    require(audit["inputPhysicalLines"] == end and audit["outputDataRows"] == 1, "CSV line counts")
    require(audit["possibleAbsorbedLines"] == end - start and
            audit["possibleRowLoss"] is (end > start), "CSV absorbed lines")


def probe(args, root, record):
    case = record["case"]
    manifest = root / case["label"] / "datapackage.json"
    commands = {
        "native": [args.binary, "validate", manifest],
        "native-external": [args.binary, "validate", manifest, "--external"],
        "node": ["node", args.cli, "validate", manifest],
        "node-external": ["node", args.cli, "validate-external", manifest],
    }
    counts = [dict(name=name, rows=len(rows)) for name, rows in record["values"].items()]
    results = []
    for mode, flags in MODES.items():
        errors, warnings = expected(record, mode)
        for host, command in commands.items():
            row = dict(label=case["label"], mode=mode, host=host)
            proc = subprocess.run([*command, *flags], capture_output=True, timeout=30)
            try:
                report = json.loads(proc.stdout or proc.stderr)
                observed = [[e["code"], e["resource"], e["row"]] for e in report["errors"]]
                notices = report.get("warnings", [])
                locations = sorted([w["code"], w["resource"], w["row"], w["field"], w["source"]["path"],
                                    w["source"]["startLine"], w["source"]["endLine"]] for w in notices)
                row.update(exit=proc.returncode, ok=report["ok"], errors=observed, warnings=locations)
                stopped = bool(errors and errors[0][0] == "csv" and host.endswith("-external"))
                status = 2 if stopped and host == "native-external" else int(bool(errors))
                require(proc.returncode == status and report["ok"] is (not errors), "status")
                require(sorted(observed) == sorted(errors), "diagnostic code, resource or row")
                if host != "node":
                    require(report["complete"] is (not stopped), "complete")
                if not errors or (host.endswith("-external") and not stopped):
                    require(report["resources"] == counts, "resource counts")
                require(report.get("warning_count", 0) == len(locations), "warning count")
                require(all(w["message"] and w["row"] > 0 for w in notices), "warning detail")
                require(locations == warnings, "warning code or location")
                recovery(report, warnings)
                if "csvRecovery" in report:
                    row["csvRecovery"] = report["csvRecovery"]
            except (ValueError, KeyError, TypeError, AssertionError) as exc:
                row.update(failure=str(exc), expected_errors=errors, expected_warnings=warnings,
                           detail=(proc.stdout + proc.stderr).decode("utf8", "replace")[:1200])
            results.append(row)
    return results


def main():
    from concurrent.futures import ThreadPoolExecutor

    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--binary", type=Path)
    action.add_argument("--freeze-only", action="store_true")
    parser.add_argument("--cli", type=Path, default=Path(__file__).with_name("cli.mjs"))
    parser.add_argument("--frozen", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.freeze_only and not args.output:
        parser.error("--freeze-only requires --output")
    if args.output and args.frozen and args.output.resolve() == args.frozen.resolve():
        parser.error("keep the frozen observations separate from the candidate")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        packet = freeze(root)
        require(packet["sha256"] == FROZEN, ("input or reference drift", packet["sha256"]))
        if args.frozen:
            require(packet == json.loads(args.frozen.read_bytes()), "frozen observations differ")
        summary = {k: v for k, v in packet.items() if k != "records"}
        if args.freeze_only:
            args.output.write_bytes(encode(packet))
            print(json.dumps(summary))
            return
        args.binary = args.binary.resolve(strict=True)
        args.cli = args.cli.resolve(strict=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            runs = list(pool.map(lambda record: probe(args, root, record), packet["records"]))
        results = [item for group in runs for item in group]
        failures = [row for row in results if "failure" in row]
        summary.update(calls=len(results), unexpected=len(failures), modes={})
        for mode in MODES:
            by_host = {}
            for group, record in zip(runs, packet["records"], strict=True):
                for row in group:
                    if row["mode"] != mode:
                        continue
                    counts = by_host.setdefault(row["host"], dict(valid=0, different=0, failures=0))
                    counts["failures"] += int("failure" in row)
                    if "ok" in row:
                        counts["valid"] += int(row["ok"])
                        counts["different"] += int(row["ok"] != record["case"]["valid"])
            summary["modes"][mode] = by_host
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_bytes(encode(dict(summary=summary, frozen=packet, results=results)))
        print(json.dumps(summary))
        for row in failures[:10]:
            print(json.dumps(row))
        if failures:
            raise SystemExit(f"{len(failures)} unexpected results. Use --output for all observations.")


if __name__ == "__main__":
    main()
