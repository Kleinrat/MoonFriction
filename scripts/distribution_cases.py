"""Generate the public-package exchange matrix with Frictionless 5.21.0."""
import csv
from dataclasses import dataclass
import io
import json
from pathlib import Path
import shutil


@dataclass(frozen=True)
class Case:
    path: Path
    family: str
    expected: int | str  # row count or rejection category
    rows: list | None = None  # independent reader's values for reverse exports

    @property
    def name(self):
        return f"{self.path.parent.name}/{self.path.name}"

    @property
    def reverse(self):
        return self.family in ("reexport", "opposite", "duplicate", "malformed") or (
            self.family == "metadata" and self.path.name == "reexport.json"
        )


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def reference(path, valid=True):
    from frictionless import Package

    package = Package(str(path))
    report = package.validate()
    require(report.valid == valid, f"{path.parent.name}: unexpected reference validity")
    rows = [row.to_dict() for row in package.get_resource("ports").read_rows()]
    return package, rows


def fixture(root, name, chunks, encoding, dialect, fields, **schema):
    folder = root / name
    folder.mkdir()
    paths = []
    for i, chunk in enumerate(chunks, 1):
        path = folder / f"part-{i}.csv"
        path.write_bytes(chunk)
        paths.append(path.name)
    resource = dict(name="ports", format="csv", encoding=encoding, dialect=dialect,
                    schema=dict(fields=fields, **schema), path=paths[0] if len(paths) == 1 else paths)
    manifest = folder / "original.json"
    manifest.write_text(json.dumps(dict(resources=[resource]), ensure_ascii=False), encoding="utf-8")
    return manifest


def utf16(root, order, other):
    codec = "utf-16-" + order
    expected = ["id", "北港"]
    text = "id\r\n北港\r\n"
    signed = ("\ufeff" + text).encode(codec)
    swapped = ("\ufeff" + text).encode("utf-16-" + other)

    def make(name, chunks, labels=None, encoding="utf-16" + order):
        field = dict(name="label", type="string")
        if labels:
            field["constraints"] = dict(enum=labels, required=True)
        return fixture(root, name, chunks, encoding, dict(header=False), [field])

    for bom in (True, False):
        path = make(f"control-{order}-{bom}", [signed if bom else text.encode(codec)], expected)
        require(reference(path)[1] == [dict(label=value) for value in expected], path.name)
        yield Case(path, "utf16", 2)

    for n in range(3):
        parts = [signed] * n + [swapped] + ([signed] * (2 - n) if n else [])
        error = f"bom:part-{n + 1}.csv"
        path = make(f"wrong-{order}-{n + 1}", parts)
        if n == 0:
            # The independent reader accepts this input but silently loses a row.
            require(len(reference(path)[1]) == 1, "Revisit reference BOM behavior")
        yield Case(path, "opposite", error)
        alias = make(f"alias-{order}-{n + 1}", parts, encoding=codec.upper())
        yield Case(alias, "alias", error)

    # A scalar crosses offset 4096. The U+FFFE at offset 65536 is data.
    value = "\ufeff" + "x" * 2045 + "🎯" + "y" * 30719 + "\ufffe港"
    chunk = ("\ufeff" + value + "\r\n北港\r\n").encode(codec)
    require(chunk[4094:4098] == "🎯".encode(codec) and chunk[65536:65538] == "\ufffe".encode(codec),
            "Incorrect chunk boundary")
    yield Case(make("chunk-" + order, [chunk], [value, "北港"]), "chunk", 2)
    mixed = make("auto-mixed-" + order, [signed, swapped, text.encode("utf-16-le")], expected, "UTF-16")
    yield Case(mixed, "auto", 6)
    yield Case(make("truncated-" + order, [signed, signed[:-1]]), "malformed", "malformed")
    high = signed + "\ud800".encode(codec, errors="surrogatepass")
    yield Case(make("high-surrogate-" + order, [signed, high]), "malformed", "malformed")


def delimited(root, delimiter, style):
    rows = [dict(id=1, label="北" + delimiter + "港"), dict(id=2, label='南"岸🚊')]
    fields = [dict(name="id", type="integer"), dict(name="label", type="string",
              constraints=dict(required=True, enum=[row["label"] for row in rows]))]

    def file_bytes(data, bom, codec):
        stream = io.StringIO(newline="")
        if bom:
            stream.write("\ufeff")
        writer = csv.DictWriter(stream, fieldnames=["id", "label"], delimiter=delimiter, lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(data)
        return stream.getvalue().encode(codec)

    for codec in ("utf-8", "utf-16le", "utf-16be"):
        for bom in (False, True):
            for shards in ((1, 2) if codec == "utf-8" else (1,)):
                parts = [file_bytes(rows if shards == 1 else [rows[i]], bom, codec) for i in range(shards)]
                name = f"semi-{style}-{codec}-{int(bom)}-{shards}"
                path = fixture(root, name, parts, codec, dict(delimiter=delimiter), fields, primaryKey="id")
                package, values = reference(path)
                require(values == rows, name)
                yield Case(path, "flat", 2)
                export = path.with_name("reexport.json")
                package.to_json(str(export))
                dialect = json.loads(export.read_bytes())["resources"][0]["dialect"]
                require(dialect == {"csv": {"delimiter": delimiter}} and reference(export)[1] == rows, name)
                yield Case(export, "reexport", 2, rows)
                if shards == 2:
                    parts[1] = file_bytes([dict(rows[1], id=1)], bom, codec)
                    duplicate = fixture(root, name + "-duplicate", parts, codec,
                                        dict(delimiter=delimiter), fields, primaryKey="id")
                    negative = duplicate.with_name("reexport.json")
                    shutil.copyfile(export, negative)
                    require(reference(negative, valid=False)[1] == [rows[0], dict(rows[1], id=1)], name)
                    yield Case(negative, "duplicate", "duplicate")


def controls(root):
    parts = ["id;label\r\n1;北港\r\n".encode()]
    fields = [dict(name="id", type="integer"), dict(name="label", type="string")]
    nested = dict(delimiter=";")
    for name, dialect in [
        ("same", dict(delimiter=";", csv=nested)),
        ("different", dict(delimiter=";", csv=dict(delimiter="；"))),
        ("extra", dict(csv=dict(delimiter=";", header=True))),
        ("invalid", dict(csv=dict(delimiter=False))),
        ("wrong_name", dict(name="bad Name", csv=nested)),
        ("wrong_title", dict(title=False, csv=nested)),
        ("wrong_desc", dict(description={}, csv=nested)),
        ("nested_name", dict(csv=dict(name="ports", delimiter=";"))),
        ("recurse", dict(csv=dict(csv=nested))),
        ("profile", {"$schema": "https://datapackage.org/profiles/2.0/tabledialect.json", "csv": nested}),
    ]:
        path = fixture(root, "negative-" + name, parts, "utf-8", dialect, fields)
        yield Case(path, "invalid", "unsupported")
    for meta in [dict(name="ports"), dict(title="标题"), dict(description="方言说明"),
                 dict(name="ports/harbor", title="标题", description="方言说明")]:
        name = "metadata-" + "-".join(meta)
        path = fixture(root, name, parts, "utf-8", dict(delimiter=";", **meta),
                       [fields[0], dict(fields[1], constraints=dict(enum=["北港"]))])
        package, rows = reference(path)
        require(rows == [dict(id=1, label="北港")], name)
        export = path.with_name("reexport.json")
        package.to_json(str(export))
        require(reference(export)[1] == rows, name)
        yield Case(path, "metadata", 1)
        yield Case(export, "metadata", 1, rows)


def cases(root, quick):
    all_cases = [
        *utf16(root, "le", "be"), *utf16(root, "be", "le"),
        *delimited(root, ";", "ascii"), *delimited(root, "；", "cn"), *controls(root),
    ]
    require(len(all_cases) == len({case.name for case in all_cases}) == 78, "Incomplete matrix")
    if quick:
        sample = {}
        for case in all_cases:
            if case.family != "metadata" or case.reverse:
                sample.setdefault(case.family, case)
        return list(sample.values())
    return all_cases
