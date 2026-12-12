"""Check Table Schema geography against RFC 7946, Decimal, and Frictionless 5.21.0.

The Table Schema v1 geojson definition links https://geojson.org/, which
identifies RFC 7946 as the current specification:
https://specs.frictionlessdata.io/table-schema/#geojson
https://www.rfc-editor.org/rfc/rfc7946#section-7.1
https://www.rfc-editor.org/rfc/rfc7946#section-3.1.8

Frictionless 5.21.0 accepts conflicting GeoJSON definition members.
Its geopoint default reader uses Decimal, but array/object first use JSON
binary floating point parsing. We record these differences explicitly.
"""
import csv
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import frictionless


CLI = Path(__file__).with_name("cli.mjs")


def check_case(work, name, kind, fmt, value, expected, reference_expected):
    schema = {"fields": [{"name": "location", "type": kind, "format": fmt}]}
    path = work / "datapackage.json"
    path.write_text(json.dumps({"resources": [
        {"name": "geo", "path": "geo.csv", "schema": schema}
    ]}), encoding="utf-8")
    with (work / "geo.csv").open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows([["location"], [value]])
    reference = frictionless.Package(str(path)).validate()
    assert reference.valid == reference_expected, (name, reference.valid, reference_expected)
    result = subprocess.run(["node", CLI, "validate", path], capture_output=True, text=True)
    report = json.loads(result.stdout)
    assert (result.returncode, report["ok"]) == (int(not expected), expected), (name, report)
    if not expected:
        assert [(e["code"], e["row"], e["field"]) for e in report["errors"]] == [
            ("type", 1, "location")], (name, report)
    return expected != reference.valid


def geopoint_oracle(value, fmt):
    # Bounds are existing project/reference geopoint semantics; Table Schema
    # v1 specifies the three physical formats. Decimal preserves all digits.
    try:
        if fmt == "default":
            lon, lat = [Decimal(v.strip()) for v in value.split(",")]
        else:
            data = json.loads(value, parse_float=Decimal, parse_int=Decimal)
            if fmt == "array":
                lon, lat = data
            else:
                assert set(data) == {"lon", "lat"}
                lon, lat = data["lon"], data["lat"]
        return (isinstance(lon, Decimal) and isinstance(lat, Decimal)
                and lon.is_finite() and lat.is_finite()
                and -180 <= lon <= 180 and -90 <= lat <= 90)
    except (ValueError, KeyError, InvalidOperation):
        return False


def check_geopoints(work):
    cases = [
        ("180", "90", True), ("-180", "-90", True), ("0", "0", True),
        ("179.999999999999999999", "-89.999999999999999999", True),
        ("1.8e2", "-9e1", True),
        ("180.00000000000000001", "0", False),
        ("-180.00000000000000001", "0", False),
        ("0", "90.00000000000000001", False),
        ("0", "-90.00000000000000001", False),
        ("1.8000000000000000001e2", "0", False),
        ("181", "0", False), ("0", "-91", False),
    ]
    total = differences = 0
    for fmt in ("default", "array", "object"):
        for index, (lon, lat, ok) in enumerate(cases):
            value = {"default": f"{lon}, {lat}", "array": f"[{lon},{lat}]",
                     "object": f'{{"lon":{lon},"lat":{lat}}}'}[fmt]
            assert geopoint_oracle(value, fmt) == ok
            # A Decimal out of range may become exactly the boundary when
            # Frictionless reads JSON. The default text format never rounds
            # through a float.
            reference_ok = ok or (fmt != "default" and index in range(5, 10))
            differences += check_case(work, (fmt, index), "geopoint", fmt, value, ok, reference_ok)
            total += 1
    # Default string syntax also permits decimal points without adjacent
    # digits on one side; JSON numbers intentionally have a narrower grammar.
    for raw in (".5,5.", "+.50,-5."):
        assert geopoint_oracle(raw, "default")
        differences += check_case(work, raw, "geopoint", "default", raw, True, True)
        total += 1
    return total, differences


def check_geojson(work):
    point = {"type": "Point", "coordinates": [0, 0]}
    feature = {"type": "Feature", "geometry": point, "properties": None}
    valid = [
        point,
        {"type": "MultiPoint", "coordinates": [[0, 0], [1, 1]]},
        {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
        {"type": "MultiLineString", "coordinates": [[[0, 0], [1, 1]]]},
        {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]},
        {"type": "MultiPolygon", "coordinates": [[[[0, 0], [1, 0], [1, 1], [0, 0]]]]},
        {"type": "GeometryCollection", "geometries": [point]},
        feature,
        {"type": "FeatureCollection", "features": [feature]},
    ]
    # Required definition members and compatible foreign members are
    # permitted; the five reserved member names do not cross their
    # respective object types (RFC 7946 §§ 3.1, 3.1.8, 7.1).
    reserved = {
        "coordinates": [], "geometries": [], "geometry": None,
        "properties": None, "features": [],
    }
    # Foreign members and property values can contain dictionaries with
    # reserved names. They are not interpreted as GeoJSON objects (6.1).
    extension = {"type": "Point", "geometry": None, "coordinates": [], "features": []}
    total = differences = 0
    for base in valid:
        kind = base["type"]
        positive = dict(base, station=5, custom=extension)
        if kind == "Feature":
            positive["properties"] = extension
        differences += check_case(work, (kind, "extension"), "geojson", "default",
                                  json.dumps(positive), True, True)
        total += 1
        for key, value in reserved.items():
            if key not in base:
                # Presence is forbidden even if the conflicting value is null.
                for conflicting in (value, None) if value is not None else (None,):
                    bad = dict(base, **{key: conflicting})
                    differences += check_case(
                        work, (kind, key, conflicting), "geojson",
                        "default", json.dumps(bad), False, True)
                    total += 1
    nested = {"type": "FeatureCollection", "features": [
        dict(feature, geometry=dict(point, features=[]))]}
    nested_collection = {"type": "GeometryCollection", "geometries": [
        dict(point, features=[])]}
    for name, bad in (("nested-feature", nested), ("nested-geometry", nested_collection)):
        differences += check_case(work, name, "geojson", "default",
                                  json.dumps(bad), False, True)
        total += 1
    # A Feature's geometry MAY be a valid GeometryCollection (RFC 7946
    # §§3.1.8, 3.2); the reference schema rejects this valid combination.
    # Preserve that valid nested shape, and separately reject its conflict.
    good = dict(feature, geometry={"type": "GeometryCollection", "geometries": [point]})
    bad = dict(feature, geometry=nested_collection)
    differences += check_case(work, "nested-collection-valid", "geojson", "default",
                              json.dumps(good), True, False)
    differences += check_case(work, "nested-collection-conflict", "geojson", "default",
                              json.dumps(bad), False, False)
    return total + 2, differences


if __name__ == "__main__":
    assert frictionless.__version__ == "5.21.0"
    with TemporaryDirectory() as folder:
        work = Path(folder)
        for label, checks in (("geopoint", check_geopoints), ("GeoJSON", check_geojson)):
            total, differences = checks(work)
            print(f"{label}: {total} specification/Decimal cases passed; "
                  f"{differences} expected Frictionless 5.21.0 differences")
