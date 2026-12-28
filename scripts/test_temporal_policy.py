"""Compare field-level temporal choices with Frictionless 5.21.0 and both CLIs."""
import csv
from datetime import date, datetime, timedelta, timezone
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import tempfile

from frictionless import Package

CLI = Path(__file__).resolve().with_name("cli.mjs")
POLICY = "x-moonfriction-temporal"
MODES = ("validate", "validate-external")
FIELDS = [
    dict(name="id", type="integer"),
    {"name": "day", "type": "date", POLICY: "unpadded"},
    {"name": "choice", "type": "date", "format": "any", POLICY: "month-first"},
    {"name": "stamp", "type": "datetime", POLICY: "assume-utc"},
    {"name": "yr", "type": "year", POLICY: "four-digits"},
]
NAMES = [f["name"] for f in FIELDS]


def run(path, mode, *args):
    if mode == "validate-external":
        args = (*args, "--max-errors", "500")
    p = subprocess.run(["node", CLI, mode, path, *args], capture_output=True,
                       encoding="utf8", timeout=60)
    assert p.returncode in (0, 1), (p.returncode, p.stderr)
    report = json.loads(p.stdout)
    assert p.returncode == int(not report["ok"]), report
    return report


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf8") as out:
        csv.writer(out).writerows([NAMES, *rows])


def read(path):
    package = Package(str(path))
    assert package.validate().valid
    rows = package.get_resource("events").read_rows()
    results = []
    for row in rows:
        stamp = row["stamp"]
        # Python returns a naive datetime. Attaching UTC is the caller's
        # explicit agreement, not a property of the reference reader.
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        utc = stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        results.append([row["id"], row["day"].isoformat(), row["choice"].isoformat(),
                        utc, f'{row["yr"]:04}'])
    return results


def check(root):
    manifest = root / "datapackage.json"
    source = root / "events.csv"
    events = dict(name="events", path="events.csv", schema=dict(fields=FIELDS))
    manifest.write_text(json.dumps(dict(resources=[events])), encoding="utf8")
    rows = []
    for i in range(144):
        m, d = i // 12 + 1, i % 12 + 1
        sep = "/-."[i % 3]
        zone = ("", "Z", "+08:00", "-05:30")[i % 4]
        rows.append([i+1, f"2024-{m}-{d}", f"{m:02}{sep}{d:02}{sep}2024",
                     f"2024-{m:02}-{d:02}T00:01:01.000123{zone}", "2024"])
    rows.extend([[145, "2000-2-29", "29/02/2000", "2000-03-01T00:00:00+01:00", "0001"],
                 [146, "2024-1-1", "01/02/2024", "2024-01-01T12:00:00", "9999"]])
    write_csv(source, rows)
    expected = read(manifest)
    assert expected[-1][1:] == ["2024-01-01", "2024-01-02", "2024-01-01T12:00:00Z", "9999"]
    assert all(a == b for _, a, b, *_ in expected[:-1])
    dest = root / "export"
    assert run(manifest, "export", dest)["ok"]
    assert (dest / "events.csv").read_bytes() == source.read_bytes()
    exported = dest / "datapackage.json"
    assert json.loads(exported.read_text())["resources"][0]["schema"]["fields"] == FIELDS
    assert read(exported) == expected

    # Bind every wire spelling to its own canonical tuple. A successful
    # byte-for-byte export alone cannot detect a swapped day and month.
    canonical = [dict(name=f["name"], type=f["type"]) for f in FIELDS]
    lookup = dict(name="calendar", path="calendar.csv",
                  schema=dict(fields=canonical, primaryKey=NAMES))
    events["schema"]["foreignKeys"] = [
        dict(fields=NAMES, reference=dict(resource="calendar", fields=NAMES))]
    manifest.write_text(json.dumps(dict(resources=[lookup, events])), encoding="utf8")
    write_csv(root / "calendar.csv", expected)
    for mode in MODES:
        for flags in ([], ["--strict"], ["--reference-frictionless"]):
            report = run(manifest, mode, *flags)
            assert report["ok"] and not report.get("warning_count"), report

    # Remove just the date overrides. Keep the caller's UTC agreement, so
    # naive datetimes are compared on the same basis in all three policies.
    implicit = [{k: v for k, v in f.items() if k != POLICY or f["type"] != "date"} for f in FIELDS]
    auto = dict(events, schema=dict(events["schema"], fields=implicit))
    implicit_manifest = root / "automatic.json"
    implicit_manifest.write_text(json.dumps(dict(resources=[lookup, auto])), encoding="utf8")
    notices = []
    for i, (_, day, choice, _, _) in enumerate(rows, 1):
        if len(day) < 10:
            notices.append((i, "day", "date-unpadded"))
        month, day = int(choice[:2]), int(choice[3:5])
        if month <= 12 and day <= 12 and month != day:
            notices.append((i, "choice", "date-ambiguous"))
    for mode in MODES:
        for flags in ([], ["--compat-frictionless"], ["--reference-frictionless"]):
            report = run(implicit_manifest, mode, *flags)
            assert report["ok"] and report["warning_count"] == len(notices), report
            observed = [(w["row"], w["field"], w["code"]) for w in report["warnings"]]
            assert observed == notices[:100], observed
        strict = run(implicit_manifest, mode, "--strict")
        assert not strict["ok"] and not strict.get("warning_count"), strict
        assert sorted((e["row"], e["field"], e["code"]) for e in strict["errors"]) == sorted(
            (i, field, "type") for i, field, _ in notices), strict

    for row in expected:
        col = 1 + row[0] % 4
        if col == 4:
            row[col] = "1990"
        elif col == 3:
            instant = datetime.fromisoformat(row[col].replace("Z", "+00:00"))
            row[col] = (instant + timedelta(microseconds=1)).isoformat()
        else:
            row[col] = (date.fromisoformat(row[col]) + timedelta(days=1)).isoformat()
    write_csv(root / "calendar.csv", expected)
    for mode in MODES:
        for descriptor, flags in [(manifest, []), (implicit_manifest, []),
                                  (implicit_manifest, ["--reference-frictionless"])]:
            errors = run(descriptor, mode, *flags)["errors"]
            assert sorted((e["code"], e["resource"], e["row"]) for e in errors) == [
                ("foreign-key", "events", i+1) for i in range(len(rows))], errors

    fields = [dict(f, constraints=c) for f, c in zip(FIELDS, [
        {}, {"unique": True}, {"enum": ["01/02/2024"]},
        {"required": True}, {"minimum": "2000", "maximum": "2024"}])]
    events["schema"] = dict(fields=fields)
    manifest.write_text(json.dumps(dict(resources=[events])), encoding="utf8")
    write_csv(source, [
        [1, "2024-1-1", "01/02/2024", "2024-01-01T12:00:00", "2024"],
        [2, "2024-01-01", "02/01/2024", "", "2025"],
        [3, "2023-2-29", "02/30/2024", "2024-01-01T12:00:00+25:00", "20241"],
        [4, "2000-2-29", "2024-01-02", "2024-01-01T12:00:00Z", "1999"],
    ])
    ref = Package(str(manifest)).validate().to_descriptor()
    assert not ref["errors"]
    failures = []
    for error in ref["tasks"][0]["errors"]:
        code = error["type"].removesuffix("-error")
        if code == "constraint":
            code = next(k for k in ("required", "enum", "minimum", "maximum")
                        if f'"{k}"' in error["message"])
        failures.append((error["rowNumber"] - 1, error["fieldName"], code))
    assert len(failures) == 9, failures
    for mode in MODES:
        errors = run(manifest, mode)["errors"]
        assert sorted((e["row"], e["field"], e["code"]) for e in errors) == sorted(failures), errors
    return dict(reference=version("frictionless"), modes=MODES, matched=len(rows),
                automatic_date_warnings=len(notices), strict_date_rejections=len(notices),
                wrong_keys_rejected=len(rows), diagnostics=len(failures), export_readback=True)


if __name__ == "__main__":
    if not __debug__ or version("frictionless") != "5.21.0":
        raise SystemExit("Use Frictionless 5.21.0 with Python assertions enabled")
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(check(Path(folder)), indent=2))
