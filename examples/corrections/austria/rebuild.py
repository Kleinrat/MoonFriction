"""Reconstruct the two Austrian selections and optionally compare upstream files."""
import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent


def encode(rows):
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue().encode()


def project(raw):
    table = csv.reader(io.StringIO(raw.decode("utf-8")), strict=True)
    return encode([next(table)] + [
        row for row in table if "Austria" in row[1:3] and row[0][:4] <= "1948"
    ])


def require_digest(raw, expected, name):
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"{name} checksum mismatch")
    return raw


def reconstruct(raw, meta):
    table = csv.reader(io.StringIO(raw.decode("utf-8")), strict=True)
    header = next(table)
    rows = list(table)
    if len(rows) != 211 or any(len(row) != 9 or "Austria" not in row[1:3]
                               or row[0][:4] > "1948" for row in rows):
        raise ValueError("Unexpected licensed selection")
    rows.extend(fact["row"] for fact in meta["additional_facts"])
    rows.sort(key=lambda row: row[0])
    added = {tuple(key) for key in meta["added_keys"]}
    prior = [row for row in rows if tuple(row[:3]) not in added]
    if len(rows) != 213 or len({tuple(r[:3]) for r in rows}) != 213 or len(added) != 11 or len(prior) != 202:
        raise ValueError("Unexpected correction keys")
    return {"before": encode([header] + prior), "after": encode([header] + rows)}


def fetch_projection(meta, name):
    with urlopen(meta[name + "_url"], timeout=60) as response:
        raw = require_digest(response.read(), meta[name + "_sha256"], name)
    return project(raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    meta = json.loads((HERE / "case.json").read_bytes())
    require_digest((HERE / "record.txt").read_bytes(), meta["record_sha256"], "record")
    require_digest((HERE / "DATA-LICENSE").read_bytes(), meta["license_sha256"], "license")
    source = require_digest((HERE / "licensed-2022.csv").read_bytes(), meta["selection_sha256"], "selection")
    result = reconstruct(source, meta)
    if args.online:
        if source != fetch_projection(meta, "licensed"):
            raise ValueError("Licensed selection differs from upstream")
        for side, data in result.items():
            if data != fetch_projection(meta, side):
                raise ValueError(f"{side} differs from the historical projection")
    for side, data in result.items():
        path = HERE / (side + ".csv")
        if args.write:
            path.write_bytes(data)
        elif data != path.read_bytes():
            raise ValueError(f"{side} reconstruction mismatch")
    print("Austria 202 / 213 reconstructed" + (", all three upstream projections verified" if args.online else ""))
