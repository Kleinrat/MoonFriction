"""Read the actual CSV produced by both generations of Table Schema tools."""

import csv
from datetime import date
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import tempfile

REQUIRED = {"frictionless": "5.21.0", "tableschema": "1.21.0", "datapackage": "1.15.4"}
CLI = Path(__file__).resolve().with_name("cli.mjs")


def check(condition, why):
    if not condition:
        raise ValueError(why)


def invoke(cli, command, *args):
    run = subprocess.run(["node", cli, command, *args], capture_output=True, timeout=40)
    check(run.returncode == 0, (command, run.stdout[:280], run.stderr[:280]))
    return run.stdout


def exchange(cli=CLI):
    from datapackage import Package
    from tableschema import Table
    import frictionless

    for name, pin in REQUIRED.items():
        check(version(name) == pin, (name, version(name), pin))
    # Preserve the distinction between raw values and typed reader results.
    names = ["code", "count", "day", "note"]
    data = [
        ["001", "2", "2024-02-29", '千岛湖,"清晨"\n船'],
        ["007", "0", "2024-03-01", "🚂"],
        ["1", "4", "2023-12-31", "e\u0301"],
        ["010", "9", "2000-02-29", "É"],
    ]
    target = [[r[0], int(r[1]), date.fromisoformat(r[2]), r[3]] for r in data]
    schema = dict(
        fields=[dict(name=n, type=k) for n, k in zip(names, ("string", "integer", "date", "string"))],
        primaryKey="code",
    )

    def descriptor():
        return dict(
            name="journeys",
            resources=[
                dict(
                    name="rows",
                    profile="tabular-data-resource",
                    path="trips.csv",
                    format="csv",
                    encoding="utf-8",
                    schema=schema,
                )
            ],
        )

    def verify(path):
        current = frictionless.Package(str(path))
        check(current.validate().valid, "Frictionless validation")
        check(
            [list(r.values()) for r in current.resources[0].read_rows()] == target, "Frictionless values"
        )
        other = Package(str(path), strict=True)
        check(other.resources[0].read() == target, "datapackage typed values")
        with (path.parent / "trips.csv").open("r", newline="", encoding="utf8") as src:
            check(list(csv.reader(src, strict=True)) == [names] + data, "CSV cells changed")
        for mode in ["validate", "validate-external"]:
            result = json.loads(invoke(cli, mode, path))
            check(
                result["ok"]
                and result.get("complete", True)
                and result["resources"] == [dict(name="rows", rows=len(data))],
                result,
            )

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        seed = root / "source.csv"
        with seed.open("w", encoding="utf-8", newline="") as out:
            csv.writer(out).writerows([names] + data)
        for writer in ("frictionless", "tableschema", "moonfriction"):
            dest = root / writer
            dest.mkdir()
            manifest = dest / "datapackage.json"
            physical = dest / "trips.csv"
            if writer == "frictionless":
                resource = frictionless.Resource(
                    path=str(seed), schema=frictionless.Schema.from_descriptor(schema), encoding="utf-8"
                )
                resource.write(str(physical))
                frictionless.Package.from_descriptor(descriptor()).to_json(str(manifest))
            elif writer == "tableschema":
                Table(str(seed), schema=schema, encoding="utf-8").save(str(physical))
                Package(descriptor(), base_path=str(dest), strict=True).save(str(manifest))
            else:
                # Exercise the actual writer as well as byte-preserving export.
                invoke(cli, "csv", "normalize", seed, physical)
                manifest.write_bytes(json.dumps(descriptor()).encode())
            verify(manifest)
            copy = dest / "export"
            invoke(cli, "export", manifest, copy)
            verify(copy / "datapackage.json")
            check(physical.read_bytes() == (copy / "trips.csv").read_bytes(), "Byte-preserving export")
            # Exercise the negative path on each independent output. A reader
            # that silently coerces 29 February to 1 March must not pass.
            bad = physical.read_bytes().replace(b"2024-02-29", b"2023-02-29")
            check(bad != physical.read_bytes(), writer)
            physical.write_bytes(bad)
            report = frictionless.Package(str(manifest)).validate()
            check(
                [(e.type, e.row_number) for task in report.tasks for e in task.errors]
                == [("type-error", 2)],
                report,
            )
            from tableschema.exceptions import CastError

            try:
                Package(str(manifest), strict=True).resources[0].read()
            except CastError:
                pass
            else:
                raise ValueError("legacy reader accepted 2023-02-29")
            for mode in ["validate", "validate-external"]:
                proc = subprocess.run(["node", cli, mode, manifest], capture_output=True, timeout=40)
                check(proc.returncode == 1, proc.stderr[:240])
                errors = json.loads(proc.stdout)["errors"]
                check(
                    [(e["code"], e["row"], e["field"]) for e in errors] == [("type", 1, "day")], errors
                )
    return dict(
        invalid_controls=3,
        versions=REQUIRED,
        producers=["frictionless", "tableschema+datapackage", "MoonFriction normalize"],
        checked_stages=["as written", "MoonFriction export"],
        distinct_cells=len(names) * len(data),
        readers=["csv", "frictionless", "datapackage", "MoonFriction", "MoonFriction external"],
    )


if __name__ == "__main__":
    print(json.dumps(exchange(), ensure_ascii=False))
