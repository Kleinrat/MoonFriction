"""Test the unpacked validation CLI from an unrelated directory, with an empty PATH."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import quote


def field(name, kind="string", **options):
    return dict(name=name, type=kind, **options)


def reference(fields, target, resource=""):
    return dict(fields=fields, reference=dict(resource=resource, fields=target))


IDS = dict(fields=[field("id", "integer")], primaryKey="id")
EXTERNAL = ("--external", "--temp-dir", "scratch", "--memory-mib", "1")
MODES = ((), EXTERNAL)


def table(path, schema=IDS, name="items", **metadata):
    return dict(name=name, schema=schema, path=path, **metadata)


def span(path, start, end=None):
    return dict(path=path, startLine=start, endLine=end or start)


class Host:
    def __init__(self, exe, root):
        self.exe = exe
        self.root = root
        self.scratch = root / "scratch"
        self.scratch.mkdir()
        self.sentinel = self.scratch / "keep"
        self.sentinel.write_bytes(b"existing file")
        self.calls = 0
        self.node_calls = 0

    def put(self, name, value):
        path = self.root / "bundle" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not isinstance(value, (bytes, str)):
            value = json.dumps(value, ensure_ascii=False)
        path.write_bytes(value.encode("utf-8") if isinstance(value, str) else value)
        return name

    def package(self, *resources, **metadata):
        self.put("datapackage.json", dict(resources=resources, **metadata))
        return "validate", "bundle/datapackage.json"

    def standalone(self, schema, data, dialect=None):
        self.put("schema.json", schema)
        self.put("records.csv", data)
        args = ("validate-schema", "bundle/schema.json", "bundle/records.csv")
        if dialect is not None:
            self.put("dialect.json", dialect)
            args += ("--dialect", "bundle/dialect.json")
        return args

    def call(self, *args, status=0, text=False, node=False):
        if node:
            command = ["node", Path(__file__).resolve().with_name("cli.mjs"), *args]
            self.node_calls += 1
        else:
            command = [self.exe, *args]
            self.calls += 1
        result = subprocess.run(command, env=None if node else {**os.environ, "PATH": ""},
                                cwd=self.root, capture_output=True, timeout=30)
        assert result.returncode == status, (
            command, status, result.returncode, result.stdout[:600], result.stderr[:600])
        assert list(self.scratch.iterdir()) == [self.sentinel], args
        assert self.sentinel.read_bytes() == b"existing file"
        if status == 2:
            assert not result.stdout, args
            data = json.loads(result.stderr.decode("utf-8"))
            assert data["ok"] is False and data["complete"] is False, data
            assert data.get("message") or data.get("errors"), data
            if node:
                assert data["error"] == data["message"], data
            return data
        assert not result.stderr, (args, result.stderr[:600])
        raw = result.stdout.decode("utf-8")
        return raw if text else json.loads(raw)

    def check(self, args, count=0, *, rows=None, limit=None, modes=MODES):
        options = () if limit is None else ("--max-errors", str(limit))
        reports = []
        for mode in modes:
            data = self.call(*args, *mode, *options, status=int(count > 0))
            assert data["ok"] is (count == 0) and data["complete"] is True, data
            assert data["error_count"] == count, data
            assert len(data["errors"]) == min(count, 100 if limit is None else limit), data
            if rows is not None:
                assert data["resources"] == [dict(name=k, rows=v) for k, v in rows.items()], data
            reports.append(data)
        return reports


def infer(host):
    path = "bundle/sample.csv"
    sample = ('\ufeff编号,note,qty,price,paid\r\n001,"北,站🚊",1,0.25,true\r\n'
              '002,"two\r\nlines",2,10,false\r\n')
    host.put("sample.csv", sample)
    result = host.call("infer", path)
    assert result["ok"] and result["complete"]
    assert result["sampled_rows"] == result["total_rows"] == 2
    assert any(item["field"] == "编号" for item in result["hints"])
    schema = host.call("infer", path, "--schema-only", text=True)
    assert json.loads(schema) == result["schema"] == dict(fields=[
        field("编号"), field("note"), field("qty", "integer"),
        field("price", "number"), field("paid", "boolean")])
    host.put("generated.json", schema)
    host.check(("validate-schema", "bundle/generated.json", path), rows={"table": 2})
    assert (host.root / path).read_bytes() == sample.encode()

    prefix = "qty\n" + "20\n" * 100
    host.put("sample.csv", prefix + "bad\n")
    draft = host.call("infer", path)
    assert (draft["sampled_rows"], draft["total_rows"]) == (100, 101)
    assert draft["schema"] == dict(fields=[field("qty", "integer")]) and draft["hints"]
    host.put("generated.json", draft["schema"])
    for report in host.check(("validate-schema", "bundle/generated.json", path), 1):
        error, = report["errors"]
        assert (error["code"], error["row"]) == ("type", 101)
    # Syntax, width and byte checks must continue beyond the sample.
    for data in ("id,id\n1,2\n", "id,\n1,2\n", prefix + "1,2\n", prefix + '"open',
                 prefix.encode() + b"\xf0\x9f"):
        host.put("sample.csv", data)
        host.call("infer", path, "--schema-only", status=2)


def constraints(host):
    rules = dict(fields=[
        field("id", "integer"),
        field("day", "date", format="%Y年%m月%d日", constraints=dict(minimum="2024-02-29")),
        field("启用", "boolean", trueValues=["是"], falseValues=["否"]),
        field("price", "number", constraints=dict(minimum=0.01)),
        field("code", constraints=dict(maxLength=2, pattern="^甲.*$")),
        field("alias", constraints=dict(required=True, unique=True)),
        field("limit", "integer", constraints=dict(maximum=10)),
        field("state", constraints=dict(enum=["ok", "pending"])),
    ], missingValues=["", "NA"], primaryKey="id")
    rules["x-moonfriction-rowRules"] = [dict(left="id", op="<=", right="limit")]
    data = ("id,day,启用,price,code,alias,limit,state\n"
            "１,2024年02月29日,是,0.01,甲😀,a,10,ok\n"
            "１,2023年02月29日,maybe,0.009,甲甲甲,a,11,no\n"
            "0002,2024年02月28日,否,０.５,乙,NA,-1,pending\n")
    expected = [(2, "type", "day"), (2, "type", "启用"), (2, "minimum", "price"),
                (2, "maxLength", "code"), (2, "unique", "alias"), (2, "maximum", "limit"),
                (2, "enum", "state"), (3, "minimum", "day"), (3, "pattern", "code"),
                (3, "required", "alias"), (3, "row-rule", "id")]
    for report in host.check(host.standalone(rules, data), len(expected)):
        actual = [(e["row"], e["code"], e["field"]) for e in report["errors"]]
        assert sorted(actual) == sorted(expected), actual
    n = 9007199254740993
    bounds = field("id", "integer", constraints=dict(minimum=n, maximum=n))
    args = host.standalone(dict(fields=[bounds]), f"id\n{n-1}\n{n}\n{n+1}\n")
    for report in host.check(args, 2):
        assert {(e["code"], e["row"]) for e in report["errors"]} == {("minimum", 1), ("maximum", 3)}

    schema = dict(fields=[field("id", "integer"), field("parent", "integer"), field("note")],
                  primaryKey="id", foreignKeys=[reference("parent", "id")])
    dialect = dict(header=False, delimiter="||", commentChar="#", skipInitialSpace=True, nullSequence="NA")
    data = '# title\r\n１|| 2|| first\r\n2|| NA|| ok\r\n3|| ７|| "two\nlines"\r\nNA|| NA|| empty\n'
    for report in host.check(host.standalone(schema, data, dialect), 2, rows={"table": 4}):
        errors = {e["code"]: e for e in report["errors"]}
        assert errors["primary-key-null"]["row"] == 4
        assert errors["foreign-key"]["row"] == 3
        assert errors["foreign-key"]["source"] == span("records.csv", 4, 5)
    schema["foreignKeys"] = [reference("parent", "id", "other")]
    for report in host.check(host.standalone(schema, data, dialect), 1):
        assert report["errors"][0]["code"] == "foreign-key-scope"


def relationships(host):
    fields = [field("city"), field("sku", "integer"), field("note")]
    key = ["city", "sku"]
    header = "city,sku,note\r\n"
    first = host.put("in/first.csv", header + '甲,009007199254740993,"a\r\nb"\r\n沪,12,first\n')
    second = host.put("in/second.csv", header + '沪,１２,"two\nlines"\n,3,null\n')
    source = host.put("orders.csv", header + '甲,９００７１９９２５４７４０９９３,yes\n沪,12,match\n'
                      '甲,9007199254740992,"bad\nvalue"\n,999,skip\n')
    orders = table(source, dict(fields=fields, foreignKeys=[reference(key, key, "catalog")]), "orders")
    catalog = table([first, second], dict(fields=fields, primaryKey=key), "catalog")
    for report in host.check(host.package(orders, catalog), 3, rows={"orders": 4, "catalog": 4}):
        findings = {e["code"]: e for e in report["errors"]}
        duplicate = findings["primary-key-duplicate"]
        assert (duplicate["field"], duplicate["row"]) == ("city, sku", 3)
        assert duplicate["source"] == span(second, 2, 3)
        assert duplicate["firstOccurrence"] == span(first, 4)
        assert findings["primary-key-null"]["row"] == 4
        assert findings["foreign-key"]["source"] == span(source, 4, 5)
    # No PK on the target. Projection still needs the text column to compare tuples.
    host.put(source, header + '沪,9007199254740993,wrong city\n沪,12,match\n')
    target = table(first, dict(fields=fields), "catalog")
    for report in host.check(host.package(orders, target), 1):
        err, = report["errors"]
        assert (err["code"], err["row"]) == ("foreign-key", 1)
    inline = dict(name="catalog", schema=dict(fields=fields),
                  data=[dict(city="沪", sku=12, note="station")])
    mixed, = host.check(host.package(orders, inline), 1, modes=((),))
    assert mixed["errors"][0]["source"] == span(source, 2)

    # Late type failures invalidate two groups of duplicates. Their discarded
    # samples must not displace the only reportable key finding in the third table.
    tables = [table(host.put(f"{name}.csv", "id\n" + "1\n" * 4 + "x\n"), name=name)
              for name in ("a", "b")]
    tables.append(table(host.put("c.csv", "id\n3\n3\n"), name="c"))
    args = host.package(*tables)
    host.check(args, 3, limit=0)
    for report in host.check(args, 3, limit=3):
        actual = sorted((e["resource"], e["code"], e["row"]) for e in report["errors"])
        assert actual == [("a", "type", 5), ("b", "type", 5), ("c", "primary-key-duplicate", 2)]


def encodings(host):
    resources = []
    for encoding in ("utf-8", "utf-16le", "utf-16be"):
        # The first 4096-byte read ends in the middle of a scalar or surrogate pair.
        prefix = "\ufeffid,label\r\n1,"
        pad = (4094 - len(prefix.encode(encoding))) // len("x".encode(encoding))
        label = "x" * pad + "🚊"
        first = (prefix + label + "\r\n").encode(encoding)
        second = "\ufeffid,label\n２,北站\n".encode(encoding)
        assert first[4094:4098] == "🚊".encode(encoding)
        schema = dict(fields=[field("id", "integer"), field("label", constraints=dict(enum=[label, "北站"]))])
        parts = [host.put(encoding + "/甲.csv", first), host.put(encoding + "/乙.csv", second)]
        raw = first + second
        resources.append(table(parts, schema, encoding, encoding=encoding.upper(), bytes=len(raw),
                               hash="sha256:" + hashlib.sha256(raw).hexdigest()))
    rows = {item["name"]: 2 for item in resources}
    host.check(host.package(*resources), rows=rows)
    for changes, message in [(dict(bytes=len(raw) - 1), "size"),
                             (dict(hash="sha256:" + hashlib.sha256(second + first).hexdigest()), "checksum")]:
        args = host.package({**resources[-1], **changes})
        for mode in MODES:
            assert message in host.call(*args, *mode, status=2)["message"].lower()
    digest = hashlib.md5(raw, usedforsecurity=False).hexdigest()
    for value in (digest, "md5:" + digest):
        host.check(host.package({**resources[-1], "hash": value}), rows={"utf-16be": 2})

    for encoding, raw in [("utf-8", b"id\n\xed\xa0\x80"), ("utf-16le", b"i\0d\0\n\0\x00\xd8"),
                          ("utf-16be", b"\0i\0d\0\n\0"), ("unknown", b"")]:
        args = host.package(table(host.put("bad.csv", raw), encoding=encoding, dialect={"header": False}))
        for mode in MODES:
            error = host.call(*args, *mode, status=2)
            assert encoding in error["message"].lower(), error


def bindings(host):
    first = host.put(".incoming/part A.csv", "# received\nid\n1\n")
    second = host.put(".incoming/b.csv", "id\n01\n")
    schema = host.put(".incoming/schema.json", IDS)
    dialect = host.put(".incoming/dialect.json", dict(commentChar="#"))
    args = host.package(table(first, schema, dialect=dialect, scheme="multipart", extrapaths=[second]))
    grants = ("--bind-hidden", first, "--bind-hidden", second, "--bind-hidden", schema, "--bind-hidden", dialect)
    policies = [(), ("--strict",), ("--compat-frictionless",), ("--reference-frictionless",)]
    # A safe v1 path must reach the same typed key check as an exact binding.
    for flags in policies:
        for report in host.check(args + flags, 1, rows={"items": 2}):
            err, = report["errors"]
            assert err["code"] == "primary-key-duplicate" and err["row"] == 2
            assert err["source"] == span(second, 2) and err["firstOccurrence"] == span(first, 3)
    for invalid in (grants[:-2], grants + grants[:2], grants + ("--bind-hidden", ".incoming/unused.csv"),
                    grants + ("--profile-schemas", "bundle/.incoming/schema.json")):
        host.call(*args, *invalid, status=2)
    for report in host.check(args + grants, 1, rows={"items": 2}):
        err, = report["errors"]
        assert err["code"] == "primary-key-duplicate" and err["row"] == 2
        assert err["source"] == span(second, 2) and err["firstOccurrence"] == span(first, 3)
    host.put(second, "id\n2\n")
    host.check(args + grants, rows={"items": 2})
    for flags in policies:
        host.check(args + flags, rows={"items": 2})
    for sensitive in (".Git/config", "data/.ssh/id.csv", ".env", "data/.env.local"):
        for flags in policies:
            reports = host.check(host.package(table(sensitive)) + flags, 1)
            assert all(report["errors"][0]["field"] == "path/data" for report in reports)
    collision = host.package(table(["__mf_bound__/0/part A.csv", first]))
    host.call(*collision, "--bind-hidden", first, status=2)

    host.put("data/.items.csv", "id\n3\n")
    host.check(host.package(table("./data/./.items.csv")), rows={"items": 1})
    for name in ("../out.csv", "/absolute.csv", "C:/drive.csv", "data\\other.csv", "data/\0.csv"):
        for report in host.check(host.package(table(name)), 1):
            assert report["errors"][0]["field"] == "path/data"
    if os.name != "nt":
        outside = host.root / "outside"
        outside.mkdir()
        (outside / "items.csv").write_bytes(b"id\n1\n")
        bundle = host.root / "bundle"
        (bundle / "link.csv").symlink_to(outside / "items.csv")
        (bundle / ".link").symlink_to(outside, target_is_directory=True)
        host.put(".ssh/private.csv", "id\n1\n")
        (bundle / "public.csv").symlink_to(bundle / ".ssh" / "private.csv")
        for name, extra in (("link.csv", ()), ("public.csv", ()), (".link/items.csv", ()),
                            (".link/items.csv", ("--bind-hidden", ".link/items.csv"))):
            args = host.package(table(name))
            for mode in MODES:
                for flags in policies:
                    host.call(*args, *extra, *mode, *flags, status=2)


def profiles(host):
    schema = host.put("refs/schema.json", dict(fields=[field("id", "integer"), field("label")]))
    data = host.put("items.csv", "1;北站\n2;东站\n")
    resource = table(data, schema, dialect=host.put("refs/dialect.json", dict(delimiter=";", header=False)))
    # The custom profile checks the original locator, before resolving the schema.
    profile = dict(type="object", required=["title"], properties={
        "resources": dict(type="array", items=dict(properties={"schema": dict(type="string")}))})
    host.put("profiles.json", {"station-list": profile})
    flags = ("--profile-schemas", "bundle/profiles.json")
    args = host.package(resource, profile="station-list", title="Stations")
    for report in host.check(args, 1):
        assert report["errors"][0]["code"] == "unsupported"
    host.check(args + flags, rows={"items": 2})
    args = host.package(resource, profile="station-list")
    for report in host.check(args + flags, 1):
        assert report["errors"][0]["field"] == "profile"

    base = "https://datapackage.org/profiles/2.0/"
    v2 = {**IDS, "$schema": base + "tableschema.json"}
    host.put(schema, v2)
    for args, field_name in [(host.package(resource), "schema.$schema"),
                             (host.standalone(v2, "id\n1\n"), "$schema")]:
        for report in host.check(args, 1):
            err, = report["errors"]
            assert (err["code"], err["field"]) == ("unsupported", field_name)
    args = host.package(table(data), **{"$schema": base + "datapackage.json"})
    host.check(args, 1, limit=0)
    for report in host.check(args, 1):
        assert report["errors"][0]["code"] == "unsupported"


def framing(host):
    rules = dict(fields=[field("id", "integer"), field("note")])
    first = host.put("one.csv", "id,note\n1,ok\n")
    args = host.package(table([first, "two.csv"], rules))
    for text, code, row, location in [
        ("", "header", 0, span("two.csv", 1)),
        ("id,wrong\n2,ok\n", "header", 0, span("two.csv", 1)),
        ('id,note\n2,ok\n3,"unfinished\ntext\n', "csv", 3, span("two.csv", 3, 4)),
    ]:
        host.put("two.csv", text)
        for mode, status in [((), 1), (EXTERNAL, 2)]:
            report = host.call(*args, *mode, status=status)
            err, = report["errors"]
            assert (err["code"], err["row"], err["source"]) == (code, row, location)
    host.put("two.csv", "id,note\n2,too,wide\n3\n")
    for report in host.check(args, 2):
        assert [(e["code"], e["row"]) for e in report["errors"]] == [("row-width", 2), ("row-width", 3)]


def formats(host, validator=None):
    path = host.put("data/北 站 #1%.csv", 'id,note\nx,"two\nlines"\ny,err\n')
    args = host.package(table(path, dict(fields=[field("id", "integer"), field("note")])))
    host.check(args + ("--format", "json"), 2, limit=0)
    for mode in MODES:
        output = host.call(*args, *mode, "--format", "text", "--max-errors", "1", status=1, text=True)
        assert output.startswith("FAIL") and "errors=2" in output and "shown=1" in output
        assert "bundle/" + path + ":2-3" in output and "type" in output
        for limit in (0, 1):
            doc = host.call(*args, *mode, "--format", "sarif", "--max-errors", str(limit), status=1)
            if validator:
                validator.validate(doc)
            run, = doc["runs"]
            assert doc["version"] == "2.1.0" and run["tool"]["driver"]["name"] == "MoonFriction"
            assert run["properties"] == {"errorCount": 2, "reported": limit}
            assert len(run["results"]) == limit + 1
            assert run["results"][-1]["ruleId"] == "moonfriction.truncated"
            if limit:
                item = run["results"][0]
                assert item["ruleId"] == "type" and item["properties"]["row"] == 1
                loc = item["locations"][0]["physicalLocation"]
                assert loc["artifactLocation"]["uri"] == quote("bundle/" + path)
                assert loc["region"] == {"startLine": 2, "endLine": 3}
        host.put("schema.json", dict(fields=[field("id", "integer"), field("note")]))
        for name in ("bundle/" + path, str(host.root / "bundle" / path)):
            report = host.call("validate-schema", "bundle/schema.json", name, *mode,
                               "--format", "sarif", status=1)
            if validator:
                validator.validate(report)
            result = report["runs"][0]["results"][0]
            loc = result["locations"][0]["physicalLocation"]
            expected = Path(name).as_uri() if Path(name).is_absolute() else quote(name)
            assert loc["artifactLocation"]["uri"] == expected, (expected, loc)
            assert result["properties"]["source"] == span(Path(name).name, 2, 3)
    host.put(path, "id,note\n1,valid\n")
    assert host.call(*args, "--format", "text", text=True).startswith("PASS")
    passed = host.call(*args, "--format", "sarif")
    if validator:
        validator.validate(passed)
    assert passed["runs"][0]["results"] == []


def diagnostic_paths(host, validator=None):
    # A schema error has no source location and must not trigger a lookup.
    host.put("invalid.json", dict(fields=[field("id", "unknown-type")]))
    for fmt in ("json", "text", "sarif"):
        host.call("validate-schema", "bundle/invalid.json", "missing/../rows.csv",
                  "--format", fmt, status=1, text=fmt == "text")
    folder = Path("bundle") / "北 站"
    real = host.root.resolve() / folder
    leaf = "订单 #1%.csv"
    host.put("schema.json", IDS)
    host.put(f"北 站/{leaf}", "id\nbad\n")
    host.put("北 站/package.json", dict(resources=[table(leaf)]))
    (real / "deep").mkdir()
    cases = [("./bundle//./北 站", folder), (str(folder / "deep" / ".."), folder),
             (str(real), real)]
    if os.name != "nt":
        # Lexically removing "link/.." points to a different, valid CSV.
        host.put(leaf, "id\n1\n")
        link = Path("bundle/link")
        (host.root / link).symlink_to("北 站/deep", target_is_directory=True)
        (host.root / "alias").symlink_to(folder, target_is_directory=True)
        cases.extend([("alias", Path("alias")), (str(link / ".."), folder),
                      (str(host.root / link / ".."), real)])
    elif real.drive.endswith(":"):
        cases.extend([(real.drive + str(folder), real), (str(real)[2:], real),
                      ("\\\\?\\" + str(real), real)])
    for directory, expected in cases:
        target = expected / leaf
        assert (host.root / target).samefile(real / leaf)
        uri = target.as_uri() if target.is_absolute() else quote(target.as_posix())
        package = ("validate", os.path.join(directory, "package.json"))
        standalone = ("validate-schema", "bundle/schema.json", os.path.join(directory, leaf))
        for args in (package, standalone):
            for mode in MODES:
                report = host.call(*args, *mode, "--format", "sarif", status=1)
                if validator:
                    validator.validate(report)
                result, = report["runs"][0]["results"]
                assert result["properties"]["source"] == span(leaf, 2)
                loc = result["locations"][0]["physicalLocation"]
                assert loc["artifactLocation"]["uri"] == uri, (args, uri, loc)
                text = host.call(*args, *mode, "--format", "text", status=1, text=True)
                assert json.loads(text.splitlines()[-1]).startswith(target.as_posix() + ":2-2 "), text


def spill(host):
    # Wide keys force multiple runs with few rows. The duplicate crosses runs.
    rows = [f"{i}🚊" + "x" * 1024 for i in range(1200)]
    data = "key\n" + "\n".join(rows + [rows[0]]) + "\n"
    args = host.standalone(dict(fields=[field("key")], primaryKey="key"), data)
    report, = host.check(args, 1, modes=(EXTERNAL,))
    stats = report["stats"]
    assert stats["runs"] > 1 and stats["merges"] >= 1 and stats["peakTempBytes"] > 0
    err, = report["errors"]
    assert err["row"] == len(rows) + 1 and err["firstOccurrence"] == span("records.csv", 2)
    # A fatal error after spilling must clean up already materialized files.
    host.put("records.csv", data + '"unfinished')
    err, = host.call(*args, *EXTERNAL, status=2)["errors"]
    assert err["code"] == "csv" and err["row"] == len(rows) + 2
    return stats


def failures(host):
    args = host.package(table(host.put("ok.csv", "id\n1\n")))
    host.put("schema.json", IDS)
    for suffix in {"/", os.sep}:
        for mode in MODES:
            host.call("validate-schema", "bundle/schema.json", "bundle/ok.csv" + suffix,
                      *mode, status=2)
    for options in [("--memory-mib", "1"), ("--external", "--memory-mib", "0"),
                    ("--external", "--temp-dir", "bundle/ok.csv"), ("--external", "--external"),
                    ("--max-errors", "-1"), ("--max-errors", "10001"), ("--format", "xml"),
                    ("--max-errors", "2", "--max-errors", "3"), ("--profile-schemas",)]:
        host.call(*args, *options, status=2)
    for path in ("missing.csv", "https://example.invalid/remote.csv"):
        args = host.package(table(path))
        for mode in MODES:
            host.call(*args, *mode, status=2)


def descriptors(host, compare_node):
    """Use the same bytes for all validators, including escaped member names."""
    manifest = "bundle/datapackage.json"

    def verify(status, finding=None, *, path=manifest, options=(), locator=None):
        reports = [host.call("validate", path, *mode, *options, status=status) for mode in MODES]
        if compare_node:
            reports.append(host.call("validate", path, *options, status=status, node=True))
            # The Node external CLI does not accept binding or profile options.
            if not options:
                reports.append(host.call("validate-external", path, *EXTERNAL[1:], status=status, node=True))
        for report in reports:
            assert report["ok"] is (status == 0), report
            if status == 0:
                assert report["resources"] == [dict(name="items", rows=1)], report
            elif status == 2:
                if locator:
                    assert Path(locator).name in report["message"], report
            else:
                error, = report["errors"]
                assert tuple(error[k] for k in ("code", "resource", "field", "row")) == finding, report
                if locator:
                    assert locator in error["message"], error
                assert error == reports[0]["errors"][0], reports

    root = ("json", "", "", 0)
    verify(2, path="bundle/missing.json", locator="missing.json")
    for raw in ("{", '{"resources":[],"resources":[]}', r'{"resources":[],"res\u006furces":[]}',
                r'{"meta":{"😀":1,"\ud83d\ude00":2},"resources":[]}'):
        host.put("datapackage.json", raw)
        verify(1, root)
    verify(1, root, options=("--bind-hidden", ".entry.csv"))
    # Truncation only affects the summary. Even a preflight diagnostic must
    # reach a requested JSONL file and must not overwrite an existing file.
    flags = ("--errors-jsonl", "findings.jsonl", "--max-errors", "0")
    summary = host.call("validate", manifest, *EXTERNAL, *flags, status=1)
    assert summary["error_count"] == 1 and summary["errors"] == [], summary
    output = host.root / "findings.jsonl"
    previous = output.read_bytes()
    assert json.loads(previous)["code"] == "json"
    host.call("validate", manifest, *EXTERNAL, *flags, status=2)
    assert output.read_bytes() == previous
    host.put("datapackage.json", b'{"bad":"\xff"}')
    verify(2, locator="datapackage.json")
    host.put("datapackage.json", "null")
    verify(1, ("descriptor", "", "", 0))

    data = host.put("valid.csv", "id\n42\n")
    (host.root / "bundle" / "references").mkdir()
    for key, valid, escaped in [
        ("schema", IDS, r'{"fields":[{"name":"id","type":"string","t\u0079pe":"integer"}]}'),
        ("dialect", dict(delimiter=","), r'{"delimiter":";","delim\u0069ter":","}'),
    ]:
        locator = "references/" + key + ".json"
        resource = {**table(data), key: locator}
        descriptor = json.dumps(dict(resources=[resource]))
        host.put("datapackage.json", "\ufeff" + descriptor)
        verify(2, locator=locator)  # missing reference
        host.put(locator, b"\xff")
        verify(2, locator=locator)
        for raw in ("{", "null", "[]", "1", '{"x":1,"x":2}', escaped):
            host.put(locator, raw)
            verify(1, ("descriptor", "items", key, 0), locator=locator)
        host.put(locator, "\ufeff" + json.dumps(valid))
        verify(0)
        host.put("datapackage.json", descriptor.replace(json.dumps(locator), escaped))
        verify(1, root)

    # An invalid grant, missing file or malformed configuration is not data.
    host.package(table("missing.csv"))
    verify(2, locator="missing.csv")
    host.package(table(data, "../outside.json"))
    verify(1, ("descriptor", "items", "schema", 0))
    host.package(table(data, host.put(".hidden/rules.json", "{")))
    verify(1, ("descriptor", "items", "schema", 0), options=("--bind-hidden", ".hidden/rules.json"),
           locator=".hidden/rules.json")
    profiles = ("--profile-schemas", "bundle/registry.json")
    host.package(table(data))
    verify(2, options=profiles, locator="registry.json")
    # Validate the profile against the original manifest before following a
    # missing locator, even when the profile belongs only to the resource.
    host.package(table(data, "missing.json", profile="inventory"))
    verify(1, ("unsupported", "items", "profile", 0))
    host.package(table(data), profile="inventory")
    verify(2, options=profiles)
    for raw in ("{", "null"):
        host.put("registry.json", raw)
        verify(2, options=profiles)
    host.put("registry.json", r'{"inventory":{},"inv\u0065ntory":{}}')
    verify(1, ("descriptor", "", "profile", 0), options=profiles)
    host.put("registry.json", {"inventory": {"type": "object"}})
    verify(0, options=profiles)

    for raw in ("{", r'{"fields":[],"fi\u0065lds":[]}'):
        for report in host.check(host.standalone(raw, "id\n1\n"), 1):
            assert report["errors"][0]["code"] == "json", report
        for report in host.check(host.standalone(IDS, "id\n1\n", raw), 1):
            error, = report["errors"]
            assert (error["code"], error["field"]) == ("descriptor", "dialect"), report


LOCAL = (1, "observed", "datetime-no-zone")
FRAGMENT = (1, "route", "topojson-fragment")
REJECTED = [(1, "observed", "type"), (1, "route", "type")]
ALIAS = "--compat-frictionless"
STRICT = "--strict"


def policy_commands(args, compare_node):
    for mode in MODES:
        yield False, args + mode
    if compare_node and args[0] == "validate":
        yield True, args
        yield True, ("validate-external", args[1], *EXTERNAL[1:])


def policy_report(host, command, node, resource, *, flags=(), path="records.csv",
                  warnings=(), errors=(), rows=1):
    report = host.call(*command, *flags, status=int(bool(errors)), node=node)
    assert report["ok"] is (not errors) and "fieldPolicy" not in report and "policyNotice" not in report, report
    if not node or command[0] == "validate-external":
        assert report["complete"] and report["error_count"] == len(errors), report
    if not errors:
        assert report["resources"] == [dict(name=resource, rows=rows)], report
    if warnings:
        assert report["warning_count"] == len(warnings), report
    else:
        assert "warning_count" not in report and "warnings" not in report, report
    for items, expected in [(report["errors"], errors), (report.get("warnings", []), warnings[:100])]:
        assert sorted((e["row"], e["field"], e["code"]) for e in items) == sorted(expected), report
        for e in items:
            assert e["resource"] == resource and e["message"] and e["source"] == span(path, e["row"] + 1), e
    return report


def policy_formats(host, command, report, validator):
    errors = report["errors"]
    warnings = report.get("warnings", [])
    status = int(bool(errors))
    text = host.call(*command, "--format", "text", text=True, status=status)
    assert text.startswith("FAIL" if errors else "PASS") and f"errors={len(errors)}" in text, text
    doc = host.call(*command, "--format", "sarif", status=status)
    if validator:
        validator.validate(doc)
    run, = doc["runs"]
    props = dict(errorCount=len(errors), reported=len(errors))
    if warnings:
        count = report["warning_count"]
        props.update(warningCount=count, warningsReported=len(warnings))
        assert f"warnings={count}" in text and f"warnings_shown={len(warnings)}" in text, text
        lines = text.splitlines()
        for warning in warnings:
            line = warning["source"]["startLine"]
            assert any("warning" in s and warning["code"] in s and f"bundle/records.csv:{line}-" in s
                       for s in lines), warning
    else:
        assert "warnings=" not in text, text
    assert run["properties"] == props and len(run["results"]) == len(errors) + len(warnings), run
    for level, items in [("error", errors), ("warning", warnings)]:
        results = [item for item in run["results"] if item["level"] == level]
        assert [item["properties"] for item in results] == items, results
        for item in results:
            diagnostic = item["properties"]
            assert item["ruleId"] == diagnostic["code"] and item["message"]["text"] == diagnostic["message"]
            loc = item["locations"][0]["physicalLocation"]
            assert loc["artifactLocation"]["uri"] == "bundle/records.csv", loc
            line = diagnostic["row"] + 1
            assert loc["region"] == dict(startLine=line, endLine=line), loc


def packaged_example(host, compare_node):
    # Use only the extracted files, an unrelated cwd and (for native) an empty PATH.
    manifest = host.exe.parent / "examples/frictionless-import/datapackage.json"
    assert host.root != manifest.parent and (manifest.parent / "events.csv").is_file()
    for node, command in policy_commands(("validate", manifest), compare_node):
        policy_report(host, command, node, "events", path="./events.csv", warnings=[LOCAL, FRAGMENT])
        policy_report(host, command, node, "events", path="./events.csv", flags=(STRICT,), errors=REJECTED)


def frictionless_policy(host, compare_node, validator):
    schema = dict(fields=[field("observed", "datetime"), field("route", "geojson", format="topojson")])
    stamp = "2014-01-01T06:00:00"
    shape = '{"type":"LineString","arcs":[42]}'
    full = '{"type":"Topology","objects":{"p":{"type":"LineString","arcs":[0]}},"arcs":[[[0,0],[1,1]]]}'
    broken = '{"type":"Topology","objects":{"p":' + shape + '},"arcs":[]}'

    def data(value, obj):
        return 'observed,route\n' + value + ',"' + obj.replace('"', '""') + '"\n'

    standalone = host.standalone(schema, data(stamp, shape))
    package = host.package(table("records.csv", "schema.json"))
    for args, resource in [(standalone, "table"), (package, "items")]:
        for node, command in policy_commands(args, compare_node):
            host.put("schema.json", schema)
            host.put("records.csv", data(stamp, shape))
            default = policy_report(host, command, node, resource, warnings=[LOCAL, FRAGMENT])
            alias = policy_report(host, command, node, resource, flags=(ALIAS,), warnings=[LOCAL, FRAGMENT])
            assert alias["warnings"] == default["warnings"]
            strict = policy_report(host, command, node, resource, flags=(STRICT,), errors=REJECTED)
            if not node:
                policy_formats(host, command, default, validator)
                policy_formats(host, command + (STRICT,), strict, validator)
            for left in (STRICT, ALIAS, "--reference-frictionless"):
                for right in (STRICT, ALIAS, "--reference-frictionless"):
                    host.call(*command, left, right, status=2, node=node)

            # A full topology cannot be downgraded to a fragment. A failed
            # calendar check or nonintegral arc reference cannot be a warning.
            for flags in [(), (ALIAS,), (STRICT,)]:
                host.put("records.csv", data("2014-02-29T06:00:00", broken))
                policy_report(host, command, node, resource, flags=flags, errors=REJECTED)
                host.put("records.csv", data(stamp + "Z", full))
                clean = policy_report(host, command, node, resource, flags=flags)
                if not node and not flags:
                    policy_formats(host, command, clean, validator)
            host.put("records.csv", data(stamp, shape.replace("42", "42.5")))
            mixed = policy_report(host, command, node, resource, warnings=[LOCAL], errors=[REJECTED[1]])
            if not node:
                policy_formats(host, command, mixed, validator)
            host.put("records.csv", data("bad", shape))
            policy_report(host, command, node, resource, warnings=[FRAGMENT], errors=[REJECTED[0]])

            # Constraints are parsed under the same policy as the data. UTC
            # and local times remain distinct, even with equal wall clocks.
            host.put("schema.json", dict(fields=[
                field("observed", "datetime", constraints=dict(enum=[stamp])),
                field("route", "geojson", format="topojson", constraints=dict(enum=[json.loads(shape)]))]))
            host.put("records.csv", data(stamp, shape))
            policy_report(host, command, node, resource, warnings=[LOCAL, FRAGMENT])
            strict = host.call(*command, STRICT, status=1, node=node)
            assert strict["errors"] and all(e["row"] == 0 for e in strict["errors"]), strict
            assert "warnings" not in strict and "warning_count" not in strict, strict
            host.put("records.csv", data(stamp + "Z", full))
            policy_report(host, command, node, resource, errors=[(1, "observed", "enum"), (1, "route", "enum")])

            # The same cell can be well-formed but below a local time bound.
            host.put("schema.json", dict(fields=[field("observed", "datetime", constraints=dict(minimum=stamp))]))
            host.put("records.csv", "observed\n2014-01-01T05:59:59\n" + stamp + "\n")
            policy_report(host, command, node, resource, errors=[(1, "observed", "minimum")],
                          warnings=[LOCAL, (2, "observed", "datetime-no-zone")])
            # A field-level agreement takes priority and emits no warning.
            agreed = field("observed", "datetime", **{"x-moonfriction-temporal": "assume-utc"})
            host.put("schema.json", dict(fields=[agreed]))
            for flags in [(), (STRICT,)]:
                policy_report(host, command, node, resource, flags=flags, rows=2)

            # Warning samples have their own cap. A real error after the cap
            # still fails the run, and is independent of the warning count.
            host.put("schema.json", dict(fields=[field("observed", "datetime")]))
            host.put("records.csv", "observed\n" + (stamp + "\n") * 101 + "bad\n")
            many = policy_report(host, command, node, resource, errors=[(102, "observed", "type")],
                                 warnings=[(i, "observed", "datetime-no-zone") for i in range(1, 102)])
            if not node:
                policy_formats(host, command, many, validator)
            if not node or command[0] == "validate-external":
                hidden = host.call(*command, "--max-errors", "0", node=node, status=1)
                assert hidden["error_count"] == 1 and hidden["errors"] == [], hidden
                assert hidden["warning_count"] == 101 and hidden["warnings"] == many["warnings"], hidden

    # A logical row in the second shard spans two physical lines. The source
    # must preserve its descriptor spelling even when the host normalizes IO.
    first = host.put("first.csv", "observed,note\n" + stamp + "Z,ok\n")
    last = host.put("./data/./second.csv", 'observed,note\n' + stamp + ',"two\nlines"\n')
    schema = dict(fields=[field("observed", "datetime"), field("note")])
    package = host.package(table([first, last], schema))
    for node, command in policy_commands(package, compare_node):
        report = host.call(*command, node=node)
        assert report["warning_count"] == 1 and report["ok"] and report["errors"] == [], report
        item, = report["warnings"]
        assert (item["row"], item["code"], item["source"]) == (2, LOCAL[2], span(last, 2, 3)), item


def reference_import(host, compare_node):
    # Run the packaged binary on every OS. Check normalized values via constraints,
    # and require evidence for a physical line that could contain another row.
    path = ".incoming/.nested/events.csv"
    schema = dict(fields=[field("day", "date"),
                          field("choice", "date", format="any",
                                constraints=dict(enum=["2024-01-02"])),
                          field("y", "year"), field("note")])
    args = host.package(table(path, schema))
    ref = ("--reference-frictionless",)
    date_warnings = [(1, "day", "date-unpadded"), (1, "choice", "date-ambiguous")]
    header = "day,choice,y,note\r\n"
    plain = "2024-02-29,2024-01-02,"
    for node, command in policy_commands(args, compare_node):
        host.put(path, header + "2024-2-29,01/02/2024,2024,ok\r\n")
        for flags in [(), ref]:
            policy_report(host, command, node, "items", path=path, flags=flags, warnings=date_warnings)
        policy_report(host, command, node, "items", path=path, flags=(STRICT,),
                      errors=[(1, "day", "type"), (1, "choice", "type")])
        host.put(path, header + "2024-02-29,1/ 2/2024,2024,ok\r\n")
        for flags in [(), ref]:
            policy_report(host, command, node, "items", path=path, flags=flags, warnings=date_warnings[1:])
        policy_report(host, command, node, "items", path=path, flags=(STRICT,), errors=[(1, "choice", "type")])
        host.put(path, header + "2024-02-29,1. 2.2024,2024,ok\r\n")
        policy_report(host, command, node, "items", path=path, flags=ref, errors=[(1, "choice", "type")])
        host.put(path, header + plain + "20241,ok\r\n")
        policy_report(host, command, node, "items", path=path)
        policy_report(host, command, node, "items", path=path, flags=ref, errors=[(1, "y", "type")])
        for raw, code, last in [('"snow"tail', "csv-trailing-text", 2),
                                ('"snow\r\n2024-03-01,2024-01-02,2024,other', "csv-unclosed-quote", 3)]:
            host.put(path, header + plain + "2024," + raw + "\r\n")
            for flags in [(), (STRICT,)]:
                status = 2 if not node and "--external" in command else 1
                bad = host.call(*command, *flags, node=node, status=status)
                assert bad["errors"][0]["code"] == "csv" and "csvRecovery" not in bad, bad
            report = host.call(*command, *ref, node=node)
            warning, = report["warnings"]
            assert report["ok"] and report["resources"] == [dict(name="items", rows=1)], report
            assert warning["code"] == code and warning["source"] == span(path, 2, last), warning
            audit = report["csvRecovery"]
            assert audit["complete"] and audit["repairCount"] == audit["affectedParts"] == 1, audit
            assert audit["inputPhysicalLines"] == last and audit["outputDataRows"] == 1, audit
            assert audit["possibleRowLoss"] is (last > 2) and audit["possibleAbsorbedLines"] == last - 2, audit
            assert bool(audit.get("warning")) is (last > 2), audit


def run(exe, schema=None, compare_node=False, check_example=False):
    validator = None
    if schema:
        from jsonschema.validators import validator_for
        data = json.loads(schema.read_bytes())
        validator = validator_for(data)(data)
    with tempfile.TemporaryDirectory(prefix="mf-validation-") as tmp:
        host = Host(exe, Path(tmp))
        for case in (infer, constraints, relationships, encodings, bindings, profiles, framing, failures):
            case(host)
        descriptors(host, compare_node)
        frictionless_policy(host, compare_node, validator)
        reference_import(host, compare_node)
        if check_example:
            packaged_example(host, compare_node)
        formats(host, validator)
        diagnostic_paths(host, validator)
        stats = spill(host)
        return dict(calls=host.calls, node_calls=host.node_calls, spill=stats,
                    packaged_example=check_example)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--compare-node", action="store_true",
                        help="Also compare descriptor and field diagnostics with both built Node CLI modes")
    parser.add_argument("--packaged-example", action="store_true",
                        help="Require the unpacked frictionless-import example alongside the executable")
    if not __debug__:
        parser.error("Enable Python assertions")
    parser.add_argument("--sarif-schema", type=Path, help="Check reports against the SARIF 2.1.0 schema")
    options = parser.parse_args()
    print(json.dumps(run(options.binary.resolve(), options.sarif_schema, options.compare_node,
                         options.packaged_example), sort_keys=True))
