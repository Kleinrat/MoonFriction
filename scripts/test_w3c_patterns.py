"""Check a native MoonFriction CLI against W3C metadata or local boundary cases.

See docs/W3C-PATTERNS.md. Upstream XML stays in the user's pinned, unmodified ZIP.
Only --download requests network access. No upstream programs are run.
"""
import argparse
from collections import Counter
import csv
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import platform
import re
import subprocess
import tempfile
import urllib.request
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import elementpath
import xmlschema


REV = "7bc3365c652a322f3d762021b3879eb92dae7e30"
URL = f"https://codeload.github.com/w3c/xsdtests/zip/{REV}"
DIGEST = "18716b830d4a1ddda36d0d8aa60c2de463bcf793b12109010aaa0678f244ef06"
LIMIT = 32 * 1024 * 1024
META = ("msMeta/Regex_w3c.xml", "ibmMeta/regularExpression.testSet")
DATA = re.compile(r"\.\./(msData/regex|ibmData/(valid|instance_invalid)/D6_G)/[\w.-]+\.(xsd|xml)")
TS = "{http://www.w3.org/XML/2004/xml-schema-test-suite/}"
HREF = "{http://www.w3.org/1999/xlink}href"
XS = "{http://www.w3.org/2001/XMLSchema}"
ENGINES = {"1.0": xmlschema.XMLSchema10, "1.1": xmlschema.XMLSchema11}
MODES = {"default": [], "strict": ["--strict"], "xsd": ["--pattern-mode", "xsd"]}
SURROGATES = {"reM77", "reN75", "HighSurrogates"}


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def archive(path, download):
    fetch = download and not path.exists()
    source = (urllib.request.build_opener(NoRedirect).open(URL, timeout=90)
              if fetch else path.open("rb"))
    with source:
        data = source.read(LIMIT + 1)
    require(len(data) <= LIMIT and sha256(data).hexdigest() == DIGEST,
            "W3C archive size or SHA-256 mismatch. Refusing to parse or replace it.")
    if fetch:
        with path.open("xb") as cache:
            cache.write(data)
    return ZipFile(BytesIO(data))


def xml_document(bundle, node):
    ref = node.attrib[HREF]
    require(DATA.fullmatch(ref), ref)
    return bundle.read(f"xsdtests-{REV}/{ref[3:]}")


def official(test, version):
    choices = [e.attrib["validity"] for e in test.findall(TS + "expected")
               if e.get("version") in (None, version, "Unicode_6.0.0")]
    require(choices in (["valid"], ["invalid"]), test.attrib)
    return choices[0] == "valid"


def expected(group, version):
    if not official(group.find(TS + "schemaTest"), version):
        return "descriptor"
    instance = group.find(TS + "instanceTest")
    if instance is None:
        return "schema-only"
    # reS17 retains a 4.0 version attribute on the instance and labels
    # both 4.0 and 6.0 outcomes. Use the labeled 6.0 result consistently.
    require(instance.get("version") in (None, version, "Unicode_4.0.0"), group.attrib)
    return "match" if official(instance, version) else "pattern"


def strings(instance):
    if instance is None:
        return []
    root = ET.fromstring(instance)
    if root.tag == "{a}root":
        require(len(root) and all(e.tag == "{a}string" for e in root), root.tag)
        return [e.text or "" for e in root]
    require(root.tag == "doc", root.tag)
    if "value" in root.attrib:
        return [root.attrib["value"]]
    require(len(root) and all(e.tag == "elem" and not len(e) for e in root), root.tag)
    return [e.get("att", e.text or "") for e in root]


def groups(bundle, skipped):
    for meta in META:
        suite = ET.fromstring(bundle.read(f"xsdtests-{REV}/{meta}"))
        for group in suite.findall(TS + "testGroup"):
            name = group.attrib["name"]
            if any(c.get("status") not in ("accepted", "stable")
                   for c in group.iter(TS + "current")):
                skipped[name] = "status"
                continue
            if name.startswith("reZ"):
                skipped[name] = "bulk-character-lists"
                continue
            schema = xml_document(bundle, group.find(".//" + TS + "schemaDocument"))
            root = ET.fromstring(schema)
            patterns = list(root.iter(XS + "pattern"))
            base = root.find(".//" + XS + "restriction").attrib["base"]
            if base not in ("xs:string", "xsd:string", "string") or len(patterns) != 1:
                skipped[name] = "other-type-or-multiple-patterns"
                continue
            instances = group.findall(".//" + TS + "instanceDocument")
            require(len(instances) <= 1, name)
            instance = xml_document(bundle, instances[0]) if instances else None
            versions = ("1.1",) if group.get("version") == "1.1" else ("1.0", "1.1")
            targets = {v: expected(group, v) for v in versions}
            historical = {e.get("version"): e.attrib["validity"]
                          for e in group.iter(TS + "expected")
                          if e.get("version", "").startswith("Unicode_")}
            yield name, patterns[0].attrib["value"], schema, instance, targets, historical


def compile_schema(engine, source):
    try:
        return engine(source, allow="none", defuse="always", use_fallback=False)
    except xmlschema.XMLSchemaParseError:
        return None


def independent(version, schema, instance):
    parsed = compile_schema(ENGINES[version], schema)
    if parsed is None:
        return "descriptor"
    if instance is None:
        return "schema-only"
    return "match" if parsed.is_valid(instance, use_location_hints=False) else "pattern"


def native(binary, directory, pattern, values, mode):
    field = dict(name="code", type="string", constraints=dict(pattern=pattern))
    table = dict(fields=[field], missingValues=[])
    package = dict(resources=[dict(name="sales", path="data.csv", schema=table)])
    (directory / "datapackage.json").write_text(json.dumps(package), encoding="utf8")
    with (directory / "data.csv").open("w", encoding="utf8", newline="") as stream:
        writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
        writer.writerow(["code"])
        writer.writerows([value] for value in values)
    command = [binary, "validate", "datapackage.json", *MODES[mode]]
    proc = subprocess.run(command, cwd=directory, capture_output=True, timeout=30)
    require(proc.returncode in (0, 1), (proc.returncode, proc.stderr[:300]))
    data = json.loads(proc.stdout)
    errors = data["errors"]
    require(proc.returncode == int(bool(errors)) and data["ok"] is (not errors)
            and data["complete"] is True and data["error_count"] == len(errors), data)
    if not errors:
        require(data["resources"] == [dict(name="sales", rows=len(values))], data)
        return "match" if values else "schema-only", []
    require(all(e["field"] == "code" and e["resource"] == "sales" for e in errors), data)
    rows = [e["row"] for e in errors]
    if rows == [0] and errors[0]["code"] == "descriptor":
        return "descriptor", rows
    require(all(e["code"] == "pattern" for e in errors)
            and sorted(set(rows)) == rows and 1 <= rows[0] <= rows[-1] <= len(values), data)
    return "pattern", rows


def suite_run(bundle, binary, directory, result):
    results, skipped, differences = result["cases"], {}, {}
    patterns = set()
    for name, pattern, schema, instance, targets, historical in groups(bundle, skipped):
        values = strings(instance)
        patterns.add(pattern)
        require(name not in results, name)
        refs = {v: independent(v, schema, instance) for v in targets}
        for version, got in refs.items():
            if got != targets[version]:
                differences[f"{version}/{name}"] = [targets[version], got]
        # Apply the Table Schema 1.0 reading when W3C supplies two answers.
        target = targets.get("1.0", targets["1.1"])
        actual, rows = native(binary, directory, pattern, values, "default")
        case = dict(w3c=targets, xmlschema=refs, default=actual, values=len(values), rows=rows)
        if historical:
            case["unicode"] = historical
        results[name] = case
        if actual != target:
            result["failures"].append([name, "default", target, actual])
        if name.startswith("d6_"):
            # W3C labels each whole IBM document. Check individual row
            # numbers too, using the actual simple type defined in its XSD.
            simple = compile_schema(ENGINES["1.1"], schema).types["type"]
            expected_rows = [i for i, v in enumerate(values, 1) if not simple.is_valid(v)]
            case["xmlschema_rows"] = expected_rows
            if rows != expected_rows:
                result["failures"].append([name, "rows", expected_rows, rows])
        if name in SURROGATES:
            for mode in ("strict", "xsd"):
                case[mode], _ = native(binary, directory, pattern, values, mode)
                if case[mode] != "descriptor":
                    result["failures"].append([name, mode, "descriptor", case[mode]])
    result.update(revision=REV, archive_sha256=DIGEST, source=URL, excluded=skipped,
                  unique_patterns=len(patterns), reference_differences=differences)
    # The reference engine itself disagrees with W3C. These exceptions never
    # relax any MoonFriction check. Pin direction and identity, not just counts.
    observed = {f"{v}/reV{i}": ["pattern", "match"] for v in ENGINES
                for i in (*range(16, 25), *range(33, 44))}
    observed.update({f"1.1/reK{i}": ["descriptor", "schema-only"] for i in (86, 87)})
    if differences != observed:
        result["failures"].append("Unexpected xmlschema/W3C difference set")
    require((len(results), len(skipped), len(patterns)) == (2478, 120, 1071),
            "Incomplete W3C selection")


def local_cases():
    # Independent witnesses. A digit per CSV row, E for invalid grammar.
    yield "count", "Q{65537}", ["Q" * n for n in (65536, 65537, 65538)], "010"
    yield "nested", "(m{257}){257}", ["m" * n for n in (66049, 66048)], "10"
    yield "subtract", "[a-z-[g-j]]{65537}", ["a" * 65537, "a" * 65536 + "g"], "10"
    yield "empty-set", "[A-Z-[A-Z]]*", ["", "K"], "10"
    yield "whole", "Z|BC", ["Z", "BC", "BC\n", "Z1"], "1100"
    yield "wildcard", "X.Y", ["X🙂Y", "X\nY", "X\rY"], "100"
    yield "reversed", "[u-f]", ["u"], "E"
    yield "bad-escape", r"\q", ["q"], "E"
    yield "high", r"\p{IsHighSurrogates}*", ["", "🙂", "K"], "100"
    yield "low", r"\p{IsLowSurrogates}?Z", ["Z", "xZ"], "10"
    yield "private", r"\P{IsHighPrivateUseSurrogates}", ["🙂", "1", ""], "110"


def boundary_run(binary, directory, result):
    for name, pattern, values, expected_bits in local_cases():
        source = ET.Element(XS + "schema")
        element = ET.SubElement(source, XS + "element", name="v")
        simple = ET.SubElement(element, XS + "simpleType")
        restriction = ET.SubElement(simple, XS + "restriction", base="xs:string")
        ET.SubElement(restriction, XS + "pattern", value=pattern)
        case = dict(values=len(values), expected=expected_bits, xmlschema={})
        result["cases"][name] = case
        for version, engine in ENGINES.items():
            schema = compile_schema(engine, ET.tostring(source))
            bits = "E" if schema is None else "".join(
                "1" if schema.elements["v"].type.is_valid(v) else "0" for v in values)
            case["xmlschema"][version] = bits
            if bits != expected_bits:
                result["failures"].append([name, version, expected_bits, bits])
        for mode in MODES:
            expected_bits_mode = expected_bits
            if name in ("high", "low", "private") and mode != "default":
                expected_bits_mode = "E"
            status, rows = native(binary, directory, pattern, values, mode)
            bits = "E" if status == "descriptor" else "".join(
                "0" if i in rows else "1" for i in range(1, len(values) + 1))
            case[mode] = bits
            if bits != expected_bits_mode:
                result["failures"].append([name, mode, expected_bits_mode, bits])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--offline", action="store_true", help="Local boundary probes only")
    group.add_argument("--archive", type=Path, help="W3C ZIP, offline unless --download")
    parser.add_argument("--download", action="store_true", help="Fetch a missing ZIP")
    args = parser.parse_args()
    if args.download and args.offline:
        parser.error("--download requires --archive")
    binary = args.binary.resolve(strict=True)
    if args.output.resolve() == binary or (
            args.archive and args.output.resolve() == args.archive.resolve()):
        parser.error("Use a separate path for --output")
    require((xmlschema.__version__, elementpath.__version__) == ("4.2.0", "5.1.4"),
            "Install xmlschema==4.2.0 elementpath==5.1.4")
    result = dict(source="local", python=platform.python_version(), system=platform.system(),
                  xmlschema=xmlschema.__version__, elementpath=elementpath.__version__,
                  binary_sha256=sha256(binary.read_bytes()).hexdigest(), cases={}, failures=[])
    with tempfile.TemporaryDirectory(prefix="mf-w3c-") as tmp:
        if args.offline:
            boundary_run(binary, Path(tmp), result)
        else:
            with archive(args.archive, args.download) as bundle:
                suite_run(bundle, binary, Path(tmp), result)
    cases = result["cases"]
    summary = dict(groups=len(cases), values=sum(c["values"] for c in cases.values()),
                   default=Counter(c["default"] for c in cases.values()),
                   failures=len(result["failures"]))
    if not args.offline:
        summary.update(xmlschema_differences=len(result["reference_differences"]),
                       version_splits=sum(len(set(c["w3c"].values())) > 1 for c in cases.values()),
                       excluded=len(result["excluded"]), unique_patterns=result["unique_patterns"])
    result["summary"] = summary
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    print(json.dumps(summary))
    if result["failures"]:
        raise SystemExit(f"Unexpected results: {result['failures'][:10]}")


if __name__ == "__main__":
    main()
