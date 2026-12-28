"""Public package date exchange: calendar oracle, Frictionless reader and both CLIs."""
import argparse
import csv
from datetime import date, datetime
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import tempfile

from frictionless import Package


def formats(d):
    y, m, day = d.year, d.month, d.day
    yield d.isoformat()
    yield f"{y}-{m}-{day}"
    yield f"{y:04}{m:02}{day:02}"
    yield f"{y}/{m}/{day}"
    if day > 12 or day == m:
        yield f"{day}/{m}/{y}"
        yield f"{m}/{day}/{y}"


def read(path):
    resource = Package(str(path)).get_resource("events")
    return [row["day"] for row in resource.read_rows()]


def write(folder, rows, constraints):
    table = folder / "数据 01" / "events.csv"
    table.parent.mkdir(exist_ok=True)
    with table.open("w", newline="", encoding="utf8") as stream:
        csv.writer(stream).writerows([["day"]] + [[v] for v in rows])
    column = dict(name="day", type="date", format="any", constraints=constraints)
    item = dict(name="events", path="./数据 01//./events.csv", schema=dict(fields=[column]))
    path = folder / "datapackage.json"
    path.write_text(json.dumps(dict(resources=[item]), ensure_ascii=False), encoding="utf8")
    return path, table


def run(cli, manifest, mode, *args):
    proc = subprocess.run(["node", cli, mode, manifest, *args], capture_output=True, encoding="utf8")
    report = json.loads(proc.stdout)
    assert proc.returncode == int(not report["ok"]), (proc.returncode, proc.stderr, report)
    return report


def logical_keys(folder, cli, samples, fmt="any"):
    # Re-reading preserved CSV alone cannot detect day/month swaps. A separate
    # ID per input binds every date to the exact ISO day from the calendar.
    key = ["id", "day"]
    resources = []
    for name, fmt in [("calendar", "default"), ("events", fmt)]:
        schema = dict(fields=[dict(name="id", type="integer"), dict(name="day", type="date", format=fmt)])
        if name == "calendar":
            schema["primaryKey"] = key
        else:
            schema["foreignKeys"] = [dict(fields=key, reference=dict(resource="calendar", fields=key))]
        resources.append(dict(name=name, path=name + ".csv", schema=schema))
        with (folder / (name + ".csv")).open("w", newline="", encoding="utf8") as stream:
            writer = csv.writer(stream)
            writer.writerow(key)
            for i, (text, d) in enumerate(samples, 1):
                writer.writerow([i, d.isoformat() if name == "calendar" else text])
    manifest = folder / "join.json"
    manifest.write_text(json.dumps(dict(resources=resources)), encoding="utf8")
    for mode in ["validate", "validate-external"]:
        assert run(cli, manifest, mode)["ok"]
    if fmt != "any":
        assert read(manifest) == [d for text, d in samples]
    with (folder / "events.csv").open("a", newline="", encoding="utf8") as stream:
        csv.writer(stream).writerow([1, "19000102" if fmt == "any" else "2020 01 2"])
    for mode in ["validate", "validate-external"]:
        errors = run(cli, manifest, mode)["errors"]
        assert [(e["code"], e["resource"], e["row"], e["source"]["startLine"]) for e in errors] == [
            ("foreign-key", "events", len(samples)+1, len(samples)+2)], errors


def check(folder, cli, baseline):
    samples = []
    for y in [1900, 2000, 2023, 2024, 2100]:
        for month, day in [(1, 1), (2, 9), (2, 28), (2, 29), (4, 30), (12, 31)]:
            try:
                d = date(y, month, day)
            except ValueError:
                continue
            samples.extend((text, d) for text in dict.fromkeys(formats(d)))
    leap = date(2024, 2, 29)
    samples.extend((text, leap) for text in ["29 February 2024", "29 Feb 2024", "February 29, 2024",
                                             "Feb 29 2024", "２０２４/2/29", "29\tFebruary\t2024",
                                             "29\u00a0February\u00a02024"])
    values, dates = map(list, zip(*samples))
    path, table = write(folder, values, {})
    assert read(path) == dates and Package(str(path)).validate().valid
    result = {"reference": version("frictionless"), "valid": len(samples), "distinct_dates": len(set(dates))}
    if baseline:
        errors = run(baseline, path, "validate")["errors"]
        result["baseline_rejected"] = len(errors)
        result["baseline_examples"] = [values[e["row"] - 1] for e in errors[:6]]
    for mode in ["validate", "validate-external"]:
        report = run(cli, path, mode)
        assert report["ok"] and report["resources"] == [{"name":"events", "rows":len(values)}], report
    dest = folder / "export"
    assert run(cli, path, "export", dest)["ok"]
    assert (dest / "数据 01/events.csv").read_bytes() == table.read_bytes()
    assert read(dest / "datapackage.json") == dates
    logical_keys(folder, cli, samples)
    result["checked_composite_keys"] = len(samples)
    # Day zero of the first numbered week and the final week can fall in
    # the preceding or following calendar year. Bind each date to its ID.
    result["week_keys"] = {}
    for fmt in ("%Y %W %w", "%Y %U %w"):
        week_rows = []
        for year in [1900, *range(1996, 2025), 2100]:
            for week in (0, 1, 52, 53):
                for weekday in range(7):
                    raw = f"{year} {week:02} {weekday}"
                    week_rows.append((raw, datetime.strptime(raw, fmt).date()))
        logical_keys(folder, cli, week_rows, fmt)
        result["week_keys"][fmt] = len(week_rows)
    result["wrong_key_rejected"] = True
    invalid = ["19000229", "21000229", "20230229", "20240230", "20241301", "20240931",
               "2024029", "2023-2-29", "29 February 2023"]
    values = ["2024-02-29", "20240229", "29 February 2024", "2/29/2024", "2024-3-1"] + invalid
    expected = [("unique", i) for i in (2, 3, 4)] + [("type", i) for i in range(6, len(values)+1)]
    path, _ = write(folder, values, {"unique":True})
    ref = Package(str(path)).validate().to_descriptor()
    observed = [(e["type"].removesuffix("-error"), e["rowNumber"] - 1) for e in ref["tasks"][0]["errors"]]
    assert observed == expected, observed
    for mode in ["validate", "validate-external"]:
        report = run(cli, path, mode)
        errors = report["errors"]
        assert sorted((e["code"], e["row"]) for e in errors) == sorted(expected), errors
        assert all(e["source"]["startLine"] == e["row"] + 1 == e["source"]["endLine"] for e in errors)
    result.update(invalid=len(invalid), duplicates=3)
    # Bind the reference day to a key. A successful parse could still swap day and month.
    variants = [s.replace("/", sep) for sep in ("/", "-", ".")
                for s in ("01/02/2024", "1/2/2024", "1/ 2/2024", " 1/2/2024", "2/1/2024")]
    variants += ["1 / 2 / 2024", "1/2/ 2024", "01- 02-2024", "2/ 29/2023"]
    path, _ = write(folder, variants, {})
    reference = read(path)
    assert len(reference) == len(variants) and reference[0] == date(2024, 1, 2)
    rejected = [i for i, value in enumerate(reference, 1) if value is None]
    assert rejected == [13, 17, 19], reference
    accepted = [(text, value) for text, value in zip(variants, reference) if value is not None]
    for mode in ["validate", "validate-external"]:
        for flags in [(), ("--reference-frictionless",), ("--strict",)]:
            report = run(cli, path, mode, *flags)
            strict = flags == ("--strict",)
            expected = list(range(1, len(variants) + 1)) if strict else rejected
            assert [(e["code"], e["row"]) for e in report["errors"]] == [
                ("type", i) for i in expected], report
            warned = [] if strict else [i for i in range(1, len(variants)+1) if i not in rejected]
            assert [(w["code"], w["row"], w["source"]["startLine"]) for w in report.get("warnings", [])] == [
                ("date-ambiguous", i, i + 1) for i in warned], report
    logical_keys(folder, cli, accepted)
    result.update(ambiguous_reference_choice=str(reference[0]), ambiguous_verified=len(accepted),
                  ambiguous_strict_refused=len(variants), invalid_spacing_or_calendar=len(rejected))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-cli", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Python assertions must be enabled")
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(check(Path(folder), Path(__file__).with_name("cli.mjs"),
                               args.baseline_cli), ensure_ascii=False, indent=2))
