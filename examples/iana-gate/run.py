"""Run the native consumer in isolation and check its output against SQLite."""

import argparse
from contextlib import closing
import csv
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile

EXAMPLE = Path(__file__).resolve().parent
DATA = EXAMPLE.parent / "iana-tzdb"
MODULE = "Kleinrat/frictionless"


def version(module):
    manifest = (module / "moon.mod").read_text(encoding="utf-8")
    return re.search(r'^version\s*=\s*"([^"]+)"', manifest, re.M)[1]


def prepare(work, local):
    consumer = work / "consumer"
    consumer.mkdir()
    for name in ("moon.mod", "moon.pkg", "main.mbt"):
        shutil.copyfile(EXAMPLE / name, consumer / name)
    members = ["consumer"]
    source = "Mooncakes 0.41.0"
    if local:
        # Keep compiler output and dependency resolution away from the supplied module.
        package = work / "frictionless"
        package.mkdir()
        shutil.copyfile(local / "moon.mod", package / "moon.mod")
        shutil.copytree(local / "src", package / "src")
        members.append("frictionless")
        manifest = consumer / "moon.mod"
        text = manifest.read_text(encoding="utf-8")
        local_version = version(package)
        text = text.replace(MODULE + "@0.41.0", MODULE + "@" + local_version)
        manifest.write_text(text, encoding="utf-8")
        source = "local " + local_version
    (work / "moon.work").write_text("members = " + json.dumps(members) + "\n", encoding="utf-8")
    subprocess.run(["moon", "check", ".", "--target", "native"], cwd=consumer, check=True)
    registry = work / ".mooncakes"
    if local:
        if (registry / MODULE).exists():
            raise RuntimeError("Expected a local workspace dependency")
    elif version(registry / MODULE) != "0.41.0":
        raise RuntimeError("Expected Kleinrat/frictionless@0.41.0")
    if version(registry / "ihb2032/MoonFrame") != "0.9.0":
        raise RuntimeError("Expected ihb2032/MoonFrame@0.9.0")
    print("MoonFrame 0.9.0 +", source)
    return consumer


def read_rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.reader(stream))[1:]


def unchecked(countries, memberships):
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE countries(country TEXT, name TEXT)")
        db.execute("CREATE TABLE memberships(zone TEXT, country TEXT)")
        db.executemany("INSERT INTO countries VALUES (?, ?)", countries)
        db.executemany("INSERT INTO memberships VALUES (?, ?)", memberships)
        rows = db.execute("""
            SELECT country, name, count(zone)
            FROM memberships INNER JOIN countries USING (country)
            GROUP BY country, name ORDER BY country
        """)
        return [list(row) for row in rows]


def exercise(consumer):
    countries = consumer / "countries.csv"
    memberships = consumer / "memberships.csv"

    def check(label, total, errors=()):
        rows = unchecked(read_rows(countries), read_rows(memberships))
        if sum(n for _, _, n in rows) != total:
            raise AssertionError(f"{label}: unexpected SQLite total")
        process = subprocess.run(
            ["moon", "run", ".", "--target", "native", "--frozen"],
            cwd=consumer, stdout=subprocess.PIPE, encoding="utf-8",
        )
        expected_exit = 1 if errors else 0
        if process.returncode != expected_exit:
            raise RuntimeError(f"{label}: unexpected exit {process.returncode}: {process.stdout}")
        result = json.loads(process.stdout)
        if errors:
            found = [(e["resource"], e["row"], e["code"]) for e in result]
            if sorted(found) != sorted(errors):
                raise AssertionError(f"{label}: unexpected diagnostics {found}")
            print(f"{label}: blocked ({len(errors)} errors), unchecked SQLite total {total}")
        else:
            if result != rows:
                raise AssertionError(f"{label}: grouped output differs from SQLite")
            print(f"{label}: verified {len(rows)} groups, {total} memberships")
        return rows

    for path in (countries, memberships):
        shutil.copyfile(DATA / path.name, path)
    baseline = check("IANA 2025b", 423)
    master = read_rows(countries)
    details = read_rows(memberships)
    by_code = dict(master)

    def simulate(remove=None, duplicate=None):
        rows = [row for row in master if row[0] != remove]
        errors = [
            ("memberships", i, "foreign-key")
            for i, (_, code) in enumerate(details, 1) if code == remove
        ]
        if duplicate:
            rows.append([duplicate, by_code[duplicate]])
            errors.append(("countries", len(rows), "primary-key-duplicate"))
        with countries.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows([["country", "name"], *rows])
        return errors

    check("Simulated missing US", 394, simulate(remove="US"))
    check("Simulated duplicate US", 452, simulate(duplicate="US"))
    offset = check("Simulated missing AD + duplicate AE", 423, simulate("AD", "AE"))
    changed = {tuple(row) for row in offset} ^ {tuple(row) for row in baseline}
    if changed != {("AD", by_code["AD"], 1), ("AE", by_code["AE"], 1), ("AE", by_code["AE"], 2)}:
        raise AssertionError("Expected only AD to disappear and AE to double")
    shutil.copyfile(DATA / countries.name, countries)
    if check("Restored IANA 2025b", 423) != baseline:
        raise AssertionError("Restored groups differ from original")

    countries.write_text("country,name\n001,Alpha\n1,Beta\n", encoding="utf-8")
    memberships.write_text("zone,country\na,001\nb,1\nc,1\n", encoding="utf-8")
    check("Synthetic text keys 001 and 1", 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, help="path to a local Kleinrat/frictionless module")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="iana-gate-") as directory:
        exercise(prepare(Path(directory), args.local))


if __name__ == "__main__":
    main()
