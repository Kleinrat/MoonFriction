"""Compare Python's CSV writer/reader with both MoonFriction validation paths."""

import argparse
import csv
import io
import json
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
HEADER = ["id", "label", "note"]


def csv_text(rows, dialect, quoting, newline):
    output = io.StringIO(newline="")
    csv.writer(output, **dialect, quoting=quoting, lineterminator=newline).writerows(rows)
    return output.getvalue()


def reference(text, dialect):
    reader = csv.reader(io.StringIO(text, newline=""), **dialect, strict=True)
    records = []
    for row in reader:
        start = records[-1][2] + 1 if records else 1
        records.append((row, start, reader.line_num))
    return records


def schema(row=None):
    fields = [{"name": name, "type": "string"} for name in HEADER]
    if row is not None:
        for field, value in zip(fields, row):
            field["constraints"] = {"required": True, "enum": [value]}
    return {"fields": fields, "missingValues": []}


def generated_cases():
    # QUOTE_NONE also escapes the escape character with Python 3.9's writer.
    # The other modes use literal escape characters only when running the reader.
    modes = [
        ("escaped-quotes", {"delimiter": "|", "escapeChar": "\\", "doubleQuote": False},
         {"delimiter": "|", "escapechar": "\\", "doublequote": False}, csv.QUOTE_MINIMAL, "\r\n"),
        ("doubled-quotes", {"delimiter": ";", "escapeChar": "~"},
         {"delimiter": ";", "escapechar": "~"}, csv.QUOTE_ALL, "\n"),
        ("escaped-unquoted", {"delimiter": ";", "escapeChar": "~", "doubleQuote": False},
         {"delimiter": ";", "escapechar": "~", "doublequote": False}, csv.QUOTE_NONE, "\r\n"),
        ("no-escape", {"delimiter": "|", "doubleQuote": False},
         {"delimiter": "|", "doublequote": False}, csv.QUOTE_ALL, "\r"),
    ]
    cases = []
    for title, options, dialect, quoting, newline in modes:
        punctuation = dialect["delimiter"]
        phrases = ["中文🙂", "café", "שָׁלוֹם", "00123", "  保留空格  ", "值" + punctuation,
                   "上行\n下行", "CR\ronly", "CRLF\r\nend"]
        if "escapechar" in dialect:
            phrases += ['say "hello"', '"起首', '末尾"']
        if quoting == csv.QUOTE_NONE:
            phrases += ["~", "双~~符号", "~;\r\n~"]
        for index, word in enumerate(phrases):
            row = [f"{index:03}", word, phrases[(index + 3) % len(phrases)]]
            data = csv_text([HEADER, row], dialect, quoting, newline)
            parsed = reference(data, dialect)
            assert [entry[0] for entry in parsed] == [HEADER, row], (title, index, parsed)
            # One allowed value per column pins every cell independently of the parser.
            cases.append({"name": f"{title}-{index}", "data": data, "dialect": options,
                          "schema": schema(parsed[1][0]), "rows": 1, "errors": []})
    return cases


def tail_cases():
    # Pin both encodings. Relying on the writer would silently drop coverage
    # when Python changes its handling of a literal escape before a quote.
    cases = []
    for esc, sep in [(chr(92), ","), ("~", "|")]:
        dialect = dict(delimiter=sep, escapechar=esc, doublequote=False)
        options = dict(delimiter=sep, escapeChar=esc, doubleQuote=False)
        for count in (2, 3, 4, 5):
            for end in ("", "\r", "\n", "\r\n"):
                label = "北" + sep + "站\r\n🙂"
                wire = '"' + label + esc * count + '""'
                raw = sep.join(HEADER) + "\r\n" + sep.join(["A", wire, wire]) + end
                decoded = label + esc * (count // 2) + '"'
                parsed = reference(raw, dialect)
                assert parsed == [(HEADER, 1, 1), (["A", decoded, decoded], 2, 4)], parsed
                cases.append(dict(name=f"tail-{esc}-{count}-{end!r}", data=raw,
                                  dialect=options, schema=schema(parsed[1][0]), rows=1, errors=[]))
    return cases


def package_exchange(folder):
    from frictionless import Package

    # Old and canonical spellings denote the same key. A successful foreign
    # key match alone would miss symmetric corruption, so also constrain its value.
    value = 'a,b' + chr(92) + '"'
    resources = []
    for name, count in [("parent", 3), ("child", 2)]:
        raw = b'id\r\n"a,b' + bytes([92]) * count + b'""\r\n'
        assert reference(raw.decode(), dict(escapechar=chr(92), doublequote=False))[1][0] == [value]
        (folder / (name + ".csv")).write_bytes(raw)
        rules = dict(fields=[dict(name="id", type="string", constraints=dict(enum=[value]))])
        if name == "parent":
            rules["primaryKey"] = "id"
        else:
            rules["foreignKeys"] = [dict(fields="id", reference=dict(resource="parent", fields="id"))]
        resources.append(dict(name=name, path=name + ".csv", schema=rules,
                              dialect=dict(escapeChar=chr(92), doubleQuote=False)))
    descriptor = folder / "datapackage.json"
    descriptor.write_text(json.dumps(dict(resources=resources)), encoding="utf-8")
    package = Package(str(descriptor))
    assert package.validate().valid
    for resource in package.resources:
        assert [row["id"] for row in resource.read_rows()] == [value]
    for mode in ("validate", "validate-external"):
        proc = subprocess.run(["node", ROOT / "scripts/cli.mjs", mode, descriptor],
                              capture_output=True, text=True, encoding="utf-8")
        assert proc.returncode == 0 and json.loads(proc.stdout)["ok"], (mode, proc.stdout, proc.stderr)
    print("Python, Frictionless and both CLIs agree on the exact key and cross-table match.")


def location_cases():
    dialect = {"delimiter": "|", "escapechar": "\\", "doublequote": False}
    options = {"delimiter": "|", "escapeChar": "\\", "doubleQuote": False}
    rows = [HEADER, ["A", "ok", "上\r\n下"], ["B", "bad", '多\n行 "二"'],
            ["C", "bad", "末尾|结束"]]
    data = csv_text(rows, dialect, csv.QUOTE_MINIMAL, "\r\n")
    parsed = reference(data, dialect)
    assert [r[0] for r in parsed] == rows
    rules = schema()
    rules["fields"][1]["constraints"] = {"enum": ["ok"]}
    errors = [["enum", i, "label", start, end]
              for i, (row, start, end) in enumerate(parsed[1:], 1) if row[1] != "ok"]
    cases = [{"name": "multiline-errors", "data": data, "dialect": options,
              "schema": rules, "rows": 3, "errors": errors}]
    tails = [("dangling-escape", "C|x|tail\\"),
             ("unfinished-quote", 'C|x|"line\r\nnext')]
    # reader.line_num counts the physical lines actually consumed, not the EOF cursor.
    for name, ending in [("cr", "\r"), ("lf", "\n"), ("crlf", "\r\n")]:
        tails.extend([
            ("unfinished-" + name, 'C|x|"未闭合' + ending),
            ("unfinished-two-" + name, 'C|x|"跨行' + ending + '末尾' + ending),
            ("unfinished-blank-" + name, 'C|x|"末尾' + ending * 2),
            ("unfinished-escape-" + name, 'C|x|"末尾\\' + ending),
            ("unfinished-space-" + name, 'C|x|"空白' + ending + ' '),
        ])
    for title, tail in tails:
        broken = csv_text(rows[:2], dialect, csv.QUOTE_MINIMAL, "\r\n") + tail
        reader = csv.reader(io.StringIO(broken, newline=""), **dialect, strict=True)
        assert next(reader) == HEADER and next(reader) == rows[1]
        start = reader.line_num + 1
        try:
            next(reader)
        except csv.Error:
            last = reader.line_num
        else:
            raise AssertionError(f"Python did not reject {title}")
        cases.append({"name": title, "data": broken, "dialect": options, "schema": schema(),
                      "rows": 1, "fatal": True, "errors": [["csv", 2, "", start, last]]})
    return cases


def example_cases():
    example = ROOT / "examples/escaped-csv"
    resource = json.loads((example / "datapackage.json").read_text())["resources"][0]
    dialect = {"delimiter": "|", "escapechar": "\\", "doublequote": False}
    with (example / resource["path"]).open(encoding="utf-8", newline="") as source:
        data = source.read()
    parsed = reference(data, dialect)
    assert parsed == [
        (["id", "station", "note"], 1, 1),
        (["S01", "东站", '校准 "A"'], 2, 2),
        (["S02", "北站", '阀门 A|B\n复核 "通过"'], 3, 4),
        (["S03", "北站", "路径 rack\\03"], 5, 5),
    ]
    # Keeping the input byte-for-byte, pin one full row at a time. Other rows
    # must give enum errors for exactly the cells where their text differs.
    result = []
    for index, (expected, _, _) in enumerate(parsed[1:], 1):
        fields = [{"name": key, "type": "string", "constraints": {"enum": [value]}}
                  for key, value in zip(parsed[0][0], expected)]
        errors = [["enum", i, name, start, end]
                  for i, (row, start, end) in enumerate(parsed[1:], 1)
                  for name, value, target in zip(parsed[0][0], row, expected) if value != target]
        result.append({"name": f"example-row-{index}", "data": data, "dialect": resource["dialect"],
                       "schema": {"fields": fields}, "rows": 3, "errors": errors})
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference", action="store_true")
    args = parser.parse_args()
    cases = generated_cases() + tail_cases() + location_cases() + example_cases()
    with tempfile.TemporaryDirectory(prefix="moonfriction-escape-") as folder:
        if args.reference:
            package_exchange(Path(folder))
        path = Path(folder) / "cases.json"
        path.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
        subprocess.run(["node", ROOT / "scripts/test_csv_escape.mjs", path], check=True)


if __name__ == "__main__":
    main()
