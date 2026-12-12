"""Check SEPTA 817 timetable facts offline or reselect them from release archives."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
COLUMNS = ["trip_id", "stop_sequence", "stop_id", "departure_time"]


def select(data, meta, side):
    if hashlib.sha256(data).hexdigest() != meta[side + "_sha256"]:
        raise ValueError(f"{side} archive checksum mismatch")
    with ZipFile(io.BytesIO(data)) as outer:
        rail = outer.read("google_rail.zip")
    with ZipFile(io.BytesIO(rail)) as feed:
        times = feed.read("stop_times.txt")
        stops = feed.read("stops.txt")

    # Extract only the selected trip, without importing other trips numbered 817.
    rows = csv.DictReader(io.StringIO(times.decode("utf-8-sig")))
    facts = []
    for row in rows:
        if row["trip_id"] == meta["trip_id"]:
            facts.append([rows.line_num, row["stop_sequence"], row["stop_id"], row["departure_time"]])
    origin_id = min(facts, key=lambda row: int(row[1]))[2]
    stations = csv.DictReader(io.StringIO(stops.decode("utf-8-sig")))
    origin, = [row["stop_name"] for row in stations if row["stop_id"] == origin_id]
    return {"trip_id": meta["trip_id"], "origin": origin,
            "fields": ["line", *COLUMNS[1:]], "times": facts}


def project(facts, trip):
    if facts["trip_id"] != trip or facts["fields"] != ["line", *COLUMNS[1:]]:
        raise ValueError("Unexpected train or columns")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    seen = set()
    for _, sequence, station, departure in facts["times"]:
        if not sequence or sequence in seen:
            raise ValueError("Empty or duplicate stop sequence")
        seen.add(sequence)
        writer.writerow([trip, sequence, station, departure])
    return out.getvalue().encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="download and check both release archives")
    parser.add_argument("--write", action="store_true", help="regenerate both output CSVs")
    args = parser.parse_args()
    meta = json.loads((ROOT / "case.json").read_text(encoding="utf-8"))
    if hashlib.sha256((ROOT / "record.txt").read_bytes()).hexdigest() != meta["record_sha256"]:
        raise ValueError("record.txt checksum mismatch")
    outputs = {}
    for side in ("before", "after"):
        data = (ROOT / f"{side}.facts.json").read_bytes()
        if hashlib.sha256(data).hexdigest() != meta[side + "_facts_sha256"]:
            raise ValueError(f"{side} fact file checksum mismatch")
        facts = json.loads(data)
        if args.online:
            with urlopen(meta[side + "_url"], timeout=120) as response:
                if select(response.read(), meta, side) != facts:
                    raise ValueError(f"{side} upstream timetable mismatch")
        outputs[ROOT / f"{side}.csv"] = project(facts, meta["trip_id"])
    for path, data in outputs.items():
        if args.write:
            path.write_bytes(data)
        elif path.read_bytes() != data:
            raise ValueError(f"{path.name} differs from the timetable facts")
    print("SEPTA 817: verified both timetable projections")


if __name__ == "__main__":
    main()
