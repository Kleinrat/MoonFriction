"""Generated v1 CSV packages across four CLIs and the public MoonBit JS export.

Build the JS API and native binary first. Use Python 3.12, frictionless==5.21.0 and
duckdb==1.3.2. Use --output FILE to save results and --replay FILE to re-run
all unexpected cases and reduced witnesses. Pass --baseline-cli PATH for the
November regression.
"""
import argparse
from copy import deepcopy
import csv
from datetime import date, datetime
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile

from interop_matrix import check, reduce_failure

HERE = Path(__file__).resolve().parent
SNAPSHOT = HERE.parent / "docs/benchmarks/native-exchange.json"
HOSTS = ("native", "native-external", "node", "node-external", "api")
PINS = {"frictionless": "5.21.0", "duckdb": "1.3.2"}
DAY = "%Y年%m月%d日"


def scalar(name, values, field, path="rows.csv", dialect=None):
    fields = [dict(name="n", type="integer"), dict(name="值", **field)]
    table = dict(name="items", path=path, encoding="utf-8", schema=dict(fields=fields))
    if dialect:
        table["dialect"] = dialect
    rows = [[str(i), v] for i, v in enumerate(values, 1)]
    return dict(name=name, resources=[table], data={path: rows})


def columns():
    days = [date(y, m, d) for y, m, d in
            [(1900, 2, 28), (1999, 12, 31), (2000, 2, 29), (2021, 1, 1), (2024, 2, 29)]]
    for name, fmt, invalid in [
        ("default-date", "default", "1900-02-29"),
        ("day-first", "%d/%m/%Y", "31/04/2000"),
        ("unicode-date", DAY, "2023年02月29日"),
        ("compact", "%Y%m%d", "20240230"),
        ("ordinal", "%Y-%j", "2024-367"),
        ("iso-week", "%G-W%V-%u", "2024-W54-1"),
    ]:
        mask = "%Y-%m-%d" if fmt == "default" else fmt
        if name == "iso-week":
            values = ["%04d-W%02d-%d" % tuple(d.isocalendar()) for d in days]
        else:
            values = [d.strftime(mask) for d in days]
        check([datetime.strptime(v, mask).date() for v in values] == days, mask)
        try:
            datetime.strptime(invalid, mask)
        except ValueError:
            pass
        else:
            raise ValueError(invalid)
        yield scalar(name, values, dict(type="date", format=fmt)), invalid, "type"

    # strptime accepts a space instead of the zero in a one-digit 12-hour clock.
    # Validate with the independent reader, including an out-of-range mutation.
    clock = "%I:%M %p"
    slots = [" 1:30 AM", " 9:05 PM", "12:00 AM", "08:00 PM"]
    yield scalar("padded-clock", slots, dict(type="time", format=clock)), "13:00 PM", "type"

    for name, kind, rule, legal, bad in [
        ("required", "string", True, ["0", "无", "ok"], ""),
        ("minLength", "string", 2, ["e\u0301", "汉字", "🚀a"], "🚀"),
        ("maxLength", "string", 1, ["🚀", "中", "é"], "e\u0301"),
        ("pattern", "string", "[a-z]+", ["a", "xyz", "ab"], "123"),
        ("enum", "integer", [1, 2, 3], ["01", "２", "3"], "004"),
        ("unique", "integer", True, ["９５", "٠١", "𝟡6"], "095"),
        ("minimum", "number", -1.5, ["-1.50", ".25", "1e1"], "-1.51"),
        ("maximum", "number", 2, ["2", "2.00", "2e0"], "2.01"),
        ("maxLength", "array", 2, ["[]", "[1]", "[1,2]"], "[1,2,3]"),
        ("minLength", "object", 1, ['{"x":0}', '{"a":1}', '{"b":true}'], "{}"),
    ]:
        field = dict(type=kind, constraints={name: rule})
        yield scalar(kind + "-" + name, legal, field), bad, name

    boolean = dict(type="boolean", trueValues=["是"], falseValues=["否"])
    yield scalar("boolean", ["是", "否", "是"], boolean), "maybe", "type"
    words = ['a,"b"', "🚀|岸", '上行\n"下行"']
    field = dict(type="string", constraints=dict(enum=words))
    for name, dialect in [
        ("double-quote", None),
        ("escape", dict(delimiter="|", escapeChar="\\", doubleQuote=False)),
    ]:
        yield scalar(name, words, field, "./数据//./表 1.csv", dialect), words[-1] + "!", "enum"


def joins(calendar):
    # Both components of the orphan still occur, just in different tuples.
    region = '东,"岸"\n🚀'
    key = ["地区", "编号"]
    parts = ["./数据 集//./甲.csv", "数据 集/乙.csv"]
    paths = [parts, "订单/./例.csv"]
    resources = []
    for i, name in enumerate(["cities", "orders"]):
        kind = dict(type="integer")
        if calendar:
            kind = dict(type="date", format=DAY if i else "default")
        fields = [dict(name=key[0], type="string"), dict(name=key[1], **kind)]
        schema = dict(fields=fields)
        if i:
            schema["foreignKeys"] = [dict(fields=key, reference=dict(resource="cities", fields=key))]
        else:
            schema["primaryKey"] = key
        resources.append(dict(name=name, path=paths[i], schema=schema, encoding="utf-8"))
    if calendar:
        ids = ["2024-02-29", "2023-12-31", "2020-01-01"]
        refs = [date.fromisoformat(v).strftime(DAY) for v in ids]
        repeat = ids[0]
    else:
        ids = [str(2**53 + i) for i in range(3)]
        refs = ["00" + v for v in ids]
        repeat = refs[0]
    data = {parts[0]: [[region, ids[0]], ["e\u0301", ids[1]]],
            parts[1]: [["é", ids[0]], [region, ids[2]]],
            paths[1]: [["é", refs[0]], ["e\u0301", refs[1]], [region, refs[0]]]}
    label = "date" if calendar else "integer"
    for code, path, bad in [("foreign-key", paths[1], refs[1]), ("primary-key-duplicate", parts[1], repeat)]:
        yield dict(name=label + "-join", resources=resources, data=data), path, bad, code


def pairs():
    for case, bad, code in columns():
        yield case, next(iter(case["data"])), bad, code
    yield from joins(False)
    yield from joins(True)


def differences():
    # Keep the historical seven inputs, including the now-matching hidden directory.
    yield scalar("full-date", ["2020-02-29", "2024-1-1", "2023-12-31"], dict(type="date")), "type", 2
    yield scalar("explicit-zone", ["2024-01-01T12:00:00"], dict(type="datetime")), "type", 1
    yield scalar("ambiguous", ["01/02/2024"], dict(type="date", format="any")), "type", 1
    yield scalar("expanded-gYear", ["20241"], dict(type="year")), None, 1
    yield scalar("hidden-directory", ["甲"], dict(type="string"), ".hidden/data.csv"), None, 0
    for name, raw in [("unclosed", '"unfinished'), ("after-quote", '"value"tail')]:
        case = scalar(name, [], dict(type="string"))
        case["data"]["rows.csv"] = "n,值\r\n1," + raw + "\r\n"
        yield case, "csv", 1


def write(root, case):
    manifest = root / "datapackage.json"
    text = json.dumps(dict(resources=case["resources"]), ensure_ascii=False)
    manifest.write_bytes(text.encode())
    inputs, spans, records = [], {}, {}
    for table in case["resources"]:
        name = table["name"]
        paths = table["path"]
        header = [f["name"] for f in table["schema"]["fields"]]
        dialect = table.get("dialect", {})
        options = dict(delimiter=dialect.get("delimiter", ","), escapechar=dialect.get("escapeChar"),
                       doublequote=dialect.get("doubleQuote", True))
        parts, spans[name], records[name] = [], [], []
        for path in paths if isinstance(paths, list) else [paths]:
            rows = case["data"][path]
            file = root / path
            file.parent.mkdir(exist_ok=True, parents=True)
            if isinstance(rows, str):
                file.write_bytes(rows.encode())
            else:
                with file.open("w", newline="", encoding="utf8") as stream:
                    csv.writer(stream, **options).writerows([header, *rows])
            parts.append(file.read_bytes().decode())
            with file.open(newline="", encoding="utf8") as stream:
                reader = csv.reader(stream, **options, strict=True)
                check(next(reader) == header, path)
                decoded = []
                while True:
                    first = reader.line_num + 1
                    try:
                        row = next(reader)
                    except StopIteration:
                        check(decoded == rows, (path, decoded, rows))
                        break
                    except csv.Error:
                        check(isinstance(rows, str), path)
                        # Strict parsing rejected a deliberately malformed record.
                        # Count the actual logical row recovered by Python's reader.
                        stream.seek(0)
                        header_read, recovered = csv.reader(stream, **options)
                        check(header_read == header and len(recovered) == len(header), recovered)
                        decoded.append(recovered)
                        spans[name].append(dict(path=path, startLine=first, endLine=reader.line_num))
                        break
                    spans[name].append(dict(path=path, startLine=first, endLine=reader.line_num))
                    decoded.append(row)
                records[name].extend(decoded)
        inputs.append(dict(name=name, parts=parts))
    payload = json.dumps(dict(descriptor=text, inputs=inputs), ensure_ascii=False).encode()
    return manifest, payload, spans, records


def reference(manifest):
    import frictionless

    check(version("frictionless") == PINS["frictionless"], version("frictionless"))
    # Only the reference process must be on Python 3.12 (older interpreters
    # rejected space padding for %I). The main driver can use another version.
    check(datetime.strptime(" 9:05 PM", "%I:%M %p").hour == 21, "Use Python 3.12 for the reference")
    tables = json.loads(Path(manifest).read_bytes())["resources"]
    report = frictionless.Package(str(manifest)).validate().to_descriptor()
    check(not report["errors"] and len(report["tasks"]) == len(tables), report)
    errors = []
    for task, table in zip(report["tasks"], tables):
        check(task["name"] == table["name"], task)
        for error in task["errors"]:
            raw = error["type"]
            if raw == "constraint-error":
                code = error["note"].split('"')[1]
            else:
                code = {"type-error": "type", "primary-key": "primary-key-duplicate",
                        "foreign-key": "foreign-key", "unique-error": "unique"}[raw]
            field = error.get("fieldName")
            if raw in ("foreign-key", "primary-key"):
                fields = error["fieldNames"] if raw == "foreign-key" else table["schema"]["primaryKey"]
                field = ", ".join(fields)
            errors.append(dict(code=code, resource=task["name"], field=field, row=error["rowNumber"]-1))
    check(report["valid"] is (not errors), report)
    return errors, {t["name"]: t["stats"]["rows"] for t in report["tasks"]}


def read_reference(opts, manifest):
    if not opts.reference_python:
        return reference(manifest)
    # Keep the optional second interpreter free of the DuckDB wheel's PYTHONPATH.
    script = "import json, sys, test_native_exchange as t; print(json.dumps(t.reference(sys.argv[1])))"
    return json.loads(subprocess.check_output([opts.reference_python, "-c", script, manifest],
                      cwd=HERE, env={**os.environ, "PYTHONPATH": ""}, timeout=30))


def relations(resources, records):
    import duckdb

    check(version("duckdb") == PINS["duckdb"], version("duckdb"))
    results = []
    for db in (sqlite3.connect(":memory:"), duckdb.connect(":memory:")):
        try:
            for table in resources:
                name = table["name"]
                field = table["schema"]["fields"][1]
                calendar = field["type"] == "date"
                kind = "VARCHAR" if calendar else "BIGINT"
                db.execute(f"CREATE TABLE {name}(i INTEGER, region VARCHAR, k {kind})")
                rows = []
                for i, (region, value) in enumerate(records[name], 1):
                    if calendar and name == "orders":
                        value = datetime.strptime(value, field["format"]).date().isoformat()
                    rows.append([i, region, value])
                db.executemany(f"INSERT INTO {name} VALUES (?, ?, ?)", rows)
            dup = db.execute("""SELECT a.i, min(b.i) FROM cities a JOIN cities b
                ON a.k=b.k AND a.region=b.region AND b.i<a.i GROUP BY a.i ORDER BY a.i""").fetchall()
            missing = db.execute("""SELECT i FROM orders o WHERE NOT EXISTS
                (SELECT 1 FROM cities c WHERE c.region=o.region AND c.k=o.k) ORDER BY i""").fetchall()
            results.append([("primary-key-duplicate", "cities", i, first) for i, first in dup] +
                           [("foreign-key", "orders", i, None) for i, in missing])
        finally:
            db.close()
    check(results[0] == results[1], results)
    return results[0]


def expected(opts, case, manifest, spans, records):
    errors, counts = read_reference(opts, manifest)
    check(counts == {name: len(locations) for name, locations in spans.items()},
          (case["name"], counts, spans))
    for error in errors:
        check(1 <= error["row"] <= counts[error["resource"]], error)
        error["source"] = spans[error["resource"]][error["row"] - 1]
    if len(records) > 1:
        sql = relations(case["resources"], records)
        check([(e["code"], e["resource"], e["row"]) for e in errors] == [r[:3] for r in sql],
              (case["name"], errors, sql))
        for error, (_, name, _, first) in zip(errors, sql):
            if first:
                error["firstOccurrence"] = spans[name][first - 1]
    return errors


def read_host(opts, host, manifest, payload, records, *, flag=None, protocol=None):
    commands = {
        "native": [opts.binary, "validate", manifest],
        "native-external": [opts.binary, "validate", manifest, "--external", "--memory-mib", "1"],
        "node": ["node", HERE / "cli.mjs", "validate", manifest],
        "node-external": ["node", HERE / "cli.mjs", "validate-external", manifest, "--memory-mib", "1"],
        "api": ["node", HERE / "exchange_api.mjs"],
        "baseline": ["node", opts.baseline_cli, "validate", manifest],
    }
    if flag:
        check(host not in ("api", "baseline"), (host, flag))
        commands[host].append(flag)
    native = host.startswith("native")
    proc = subprocess.run(commands[host], input=payload if host == "api" else None, capture_output=True,
                          env={**os.environ, "PATH": ""} if native else None, timeout=30)
    result = json.loads(proc.stderr if proc.returncode == 2 else proc.stdout)
    errors = [{k: e[k] for k in ("code", "resource", "row", "field", "source", "firstOccurrence")
               if k in e} for e in result["errors"]]
    check(result["ok"] is (not errors), (host, result))
    if not errors or (host.endswith("-external") and result["complete"] and
                      errors[0]["code"] != "descriptor"):
        check(result["resources"] == [dict(name=n, rows=len(rows)) for n, rows in records.items()],
              (host, result))
    # A structural error can stop the stream. This is distinct from a fully
    # scanned invalid package. The JS API bridge itself always exits normally.
    code = errors[0]["code"] if errors else None
    stopped = code == "csv" and host.endswith("-external")
    exit_code = 2 if stopped and native else int(bool(errors) and host != "api")
    check(proc.returncode == exit_code, (host, proc.returncode, result))
    if native or host == "node-external":
        complete = not (stopped or (code == "descriptor" and host == "node-external"))
        check(result["complete"] is complete, (host, result))
        if complete:
            check(result["error_count"] == len(errors), (host, result))
    if protocol is not None and code in ("csv", "descriptor") and host != "api":
        protocol[host] = dict(exit=proc.returncode, complete=result.get("complete"))
    return result, errors


def run(opts, host, manifest, payload, records, protocol=None):
    # Keep the original five-path comparison and its replay on the strict
    # policy of validate_mixed_json. Historical CLIs had no policy flags.
    flag = None if host in ("api", "baseline") else "--strict"
    result, errors = read_host(opts, host, manifest, payload, records, flag=flag, protocol=protocol)
    check("warning_count" not in result and "warnings" not in result, (host, result))
    return errors


def fixtures():
    legal = set()
    for case, path, bad, code in pairs():
        if case["name"] not in legal:
            legal.add(case["name"])
            yield case, "valid", None, None
        mutant = deepcopy(case)
        mutant["name"] += "/" + code
        row = mutant["data"][path][-1]
        check(row[-1] != bad, case)
        mutant["change"] = dict(before=row[-1], after=bad)
        row[-1] = bad
        yield mutant, "mutation", code, None
    for case, code, row in differences():
        yield case, "policy", code, row


def policy(code, row, spans):
    if not code:
        return []
    field = {"csv": "", "descriptor": "path/data"}.get(code, "值")
    item = dict(code=code, resource="items", row=row, field=field)
    if row:
        item["source"] = spans["items"][row - 1]
    return [item]


def verdict(opts, case, group, code, row, manifest, spans, records):
    ref = expected(opts, case, manifest, spans, records)
    name = case["name"]
    if group == "policy":
        check(ref == (policy("type", 1, spans) if name == "expanded-gYear" else []), (name, ref))
        return ref, policy(code, row, spans)
    check([e["code"] for e in ref] == ([code] if code else []), (name, ref, code))
    return ref, ref


def observe(opts, root, case, host):
    manifest, payload, spans, records = write(root, case)
    reference_errors = expected(opts, case, manifest, spans, records)
    actual = run(opts, host, manifest, payload, records)
    return dict(reference=reference_errors, observed=actual)


def signature(pair):
    # Allow rows to be renumbered but preserve the diagnostic classes,
    # affected fields, direction of disagreement and differing attributes.
    def shape(errors):
        return [(e["resource"], e["field"], e["code"]) for e in errors]

    ref, actual = pair["reference"], pair["observed"]
    delta = [sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
             for a, b in zip(ref, actual)]
    return shape(ref), shape(actual), delta


def reduce_case(opts, root, case, host, source):
    small = deepcopy(case)
    initial = observe(opts, root, small, host)
    check(initial["reference"] != initial["observed"], (case["name"], initial))
    target = signature(initial)

    def persists():
        return signature(observe(opts, root, small, host)) == target

    # Keep the descriptor and at least one data record per physical part.
    # Retry earlier parts after shrinking later ones (e.g. child before parent).
    changed = True
    while changed:
        changed = False
        for path, rows in small["data"].items():
            if not isinstance(rows, list) or len(rows) < 2:
                continue

            def keep(trial):
                small["data"][path] = trial
                return persists()

            kept = reduce_failure(rows, keep)
            small["data"][path] = kept
            changed |= len(kept) < len(rows)

    if source == "historical":
        row, = small["data"]["rows.csv"]

        def valid_day(chars):
            row[-1] = "".join(chars)
            try:
                datetime.strptime(row[-1], DAY)
            except ValueError:
                return False
            return persists()

        row[-1] = "".join(reduce_failure(row[-1], valid_day))

    result = observe(opts, root, small, host)
    check(signature(result) == target, result)
    return dict(case=case["name"], source=source, host=host, original_rows=sum(map(len, case["data"].values())),
                data=small["data"], **result)


def replay(opts, root, report):
    # Never use a saved descriptor or a saved path to direct file operations.
    catalog = {entry[0]["name"]: entry for entry in fixtures()}
    witnesses, unexpected = report["reduced"], report["unexpected"]
    check(report["summary"]["unexpected"] == len(unexpected), "incomplete unexpected cases")
    check(witnesses or unexpected, "no replay inputs in the report")
    if any("data" not in item for item in unexpected):
        # Older reports only pinned the full set of generated inputs.
        digest = sha256()
        for case, _, _, _ in catalog.values():
            digest.update(write(root, case)[1] + b"\n")
        check(digest.hexdigest() == report.get("inputs_sha256"),
              "cannot reproduce legacy inputs: use the original fixture generator")

    failures = []
    for item in unexpected:
        name, host = item["case"], item["host"]
        check(name in catalog and host in HOSTS, ("unknown case or host", name, host))
        case, group, code, row = catalog[name]
        if "data" in item:
            check(case["data"].keys() == item["data"].keys(), ("input paths changed", name))
            case = dict(case, data=item["data"])
        manifest, payload, spans, records = write(root, case)
        if "data" in item or "input_sha256" in item:
            check(sha256(payload).hexdigest() == item.get("input_sha256"),
                  ("cannot reproduce original input", name, host))
        _, wanted = verdict(opts, case, group, code, row, manifest, spans, records)
        check(wanted == item["expected"] and wanted != item["observed"],
              ("unexpected case no longer has the same oracle", name, host, wanted))
        observed = run(opts, host, manifest, payload, records)
        if observed != wanted:
            failures.append(dict(case=name, host=host, expected=wanted, observed=observed))

    for witness in witnesses:
        case = deepcopy(catalog[witness["case"]][0])
        check(case["data"].keys() == witness["data"].keys(), witness)
        case["data"] = witness["data"]
        host = witness["host"]
        check(host in HOSTS or (host == "baseline" and opts.baseline_cli), "supply --baseline-cli")
        result = observe(opts, root, case, host)
        if witness["source"] == "unexpected":
            check(result["reference"] == witness["reference"], (witness, result))
            if result["observed"] != result["reference"]:
                failures.append(dict(case=case["name"], host=host, reduced=True, **result))
            continue
        check(result == {k: witness[k] for k in result}, (witness, result))
        if host == "baseline":
            check(not result["reference"] and result["observed"][0]["code"] == "unsupported", result)
            for current in HOSTS:
                check(not observe(opts, root, case, current)["observed"], current)
    check(not failures, ("still failing", failures))
    return len(unexpected) + len(witnesses)


def check_cli(opts, section, name, manifest, payload, records, target, ref, warnings, flag=None):
    for host in section["hosts"]:
        result, errors = read_host(opts, host, manifest, payload, records, flag=flag)
        check(errors == target, (name, host, flag, errors, target))
        if warnings and warnings[0]["code"].startswith("csv-"):
            check(result.get("csvRecovery") == dict(
                repairCount=1, affectedParts=1, complete=True, inputPhysicalLines=2,
                outputDataRows=1, possibleAbsorbedLines=0, possibleRowLoss=False), (name, host, result))
        else:
            check("csvRecovery" not in result, (name, host, result))
        if warnings:
            check(result["warning_count"] == len(result["warnings"]) == 1, (host, result))
            warning, = result["warnings"]
            check(warning["message"] and {k: warning[k] for k in warnings[0]} == warnings[0],
                  (name, host, flag, warning, warnings))
        else:
            check("warning_count" not in result and "warnings" not in result, (host, result))
    section["packages"] += 1
    if target != ref:
        section["policy_differences"].append(name)
    if warnings:
        section["warnings"].append(dict(case=name, diagnostics=warnings))


def suite(opts, root):
    defaults = dict(hosts=[host for host in HOSTS if host != "api"], packages=0,
                    policy_differences=[], warnings=[])
    reference_cli = deepcopy(defaults)
    alias = deepcopy(defaults)
    report = dict(profile="native-v1-exchange/1", readers=PINS, hosts=list(HOSTS),
                  policy="Five strict paths. default_cli repeats all inputs. reference_cli and compat_cli repeat the policy cases with --reference-frictionless and --compat-frictionless.",
                  default_cli=defaults, reference_cli=reference_cli, compat_cli=alias,
                  scope="Local UTF-8 CSV, inline schemas and dialects. No remote, profile or non-CSV tests.",
                  sql="SQLite and DuckDB check composite keys on Python CSV rows. Python converts dates to ISO.",
                  protocol="CLI exit status and scan completeness are distinct. Null means the CLI omits complete.",
                  valid=[], mutations=[], policy_differences=[], policy_matches=[], reduced=[], unexpected=[])
    digest = sha256()
    sql_packages = 0
    for case, group, code, row in fixtures():
        name = case["name"]
        manifest, payload, spans, records = write(root, case)
        digest.update(payload + b"\n")
        sql_packages += int(len(records) > 1)
        ref, wanted = verdict(opts, case, group, code, row, manifest, spans, records)
        warning = {"full-date": "date-unpadded", "explicit-zone": "datetime-no-zone",
                   "ambiguous": "date-ambiguous"}.get(name)
        default_target = ref if warning else wanted
        warnings = policy(warning, row, spans)
        check_cli(opts, defaults, name, manifest, payload, records, default_target, ref, warnings)
        if group == "policy":
            check_cli(opts, alias, name, manifest, payload, records, default_target, ref, warnings,
                      "--compat-frictionless")
            recovery = {"unclosed": "csv-unclosed-quote", "after-quote": "csv-trailing-text"}
            check_cli(opts, reference_cli, name, manifest, payload, records, ref, ref,
                      policy(recovery.get(name, warning), row, spans), "--reference-frictionless")
        protocol = {}
        for host in HOSTS:
            observed = run(opts, host, manifest, payload, records, protocol)
            if observed != wanted:
                report["unexpected"].append(dict(case=name, host=host, expected=wanted, observed=observed,
                                                 data=case["data"], input_sha256=sha256(payload).hexdigest()))
                if group != "policy" and not any(w["source"] == "unexpected" for w in report["reduced"]):
                    report["reduced"].append(reduce_case(opts, root, case, host, "unexpected"))
                    write(root, case)
        if group == "valid":
            report["valid"].append(dict(case=name, rows=sum(map(len, records.values()))))
        elif group == "mutation":
            report["mutations"].append(dict(case=name, change=case["change"], error=wanted[0]))
        else:
            entry = dict(case=name, input=case["data"], frictionless=ref, moonfriction=wanted)
            if protocol:
                entry["cli"] = protocol
            report["policy_matches" if ref == wanted else "policy_differences"].append(entry)
        if name == "full-date" and not report["unexpected"]:
            # A genuine, reviewed difference exercises minimization in normal CI.
            witness = reduce_case(opts, root, case, "native", "policy")
            check(witness["data"] == {"rows.csv": [["2", "2024-1-1"]]}, witness)
            report["reduced"].append(witness)
        if name == "unicode-date" and opts.baseline_cli:
            report["reduced"].append(reduce_case(opts, root, case, "baseline", "historical"))
    report["inputs_sha256"] = digest.hexdigest()
    report["summary"] = dict(valid=len(report["valid"]), mutations=len(report["mutations"]),
                             policy_differences=len(report["policy_differences"]),
                             policy_matches=len(report["policy_matches"]),
                             default_differences=len(defaults["policy_differences"]),
                             reference_differences=len(reference_cli["policy_differences"]),
                             sql=sql_packages,
                             unexpected=len(report["unexpected"]))
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path, required=True)
    p.add_argument("--reference-python", type=Path, help="optional separate Frictionless interpreter")
    p.add_argument("--baseline-cli", type=Path, help="built November CLI to reduce and retest")
    p.add_argument("--output", type=Path)
    p.add_argument("--check", action="store_true")
    p.add_argument("--replay", type=Path, help="repeat all unexpected cases and reduced inputs from --output")
    opts = p.parse_args()
    opts.binary = opts.binary.resolve()
    if opts.reference_python:
        opts.reference_python = opts.reference_python.absolute()
    if opts.output and opts.output.resolve() == SNAPSHOT:
        p.error("review a separate candidate output first")
    if opts.replay and (opts.check or opts.output):
        p.error("--replay is separate from generating or checking the full report")
    with tempfile.TemporaryDirectory(prefix="mf-exchange-") as work:
        root = Path(work)
        if opts.replay:
            count = replay(opts, root, json.loads(opts.replay.read_bytes()))
            print(json.dumps(dict(replayed=count)))
            return
        report = suite(opts, root)
        if opts.output:
            opts.output.parent.mkdir(parents=True, exist_ok=True)
            opts.output.write_bytes((json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode())
        print(json.dumps(report["summary"]))
        check(not report["unexpected"], report["unexpected"][:2])
        replay(opts, root, report)
        if opts.check:
            report["reduced"] = [w for w in report["reduced"] if w["source"] != "historical"]
            check(report == json.loads(SNAPSHOT.read_bytes()), "review the native exchange snapshot diff")


if __name__ == "__main__":
    main()
