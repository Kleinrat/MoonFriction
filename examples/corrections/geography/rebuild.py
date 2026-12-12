"""Check the two French EPCI worksheets and their membership projections."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from urllib.request import urlopen
from xml.etree import ElementTree as xml
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent


def digest(data):
    return hashlib.sha256(data).hexdigest()


def rows(data, vintage):
    with ZipFile(io.BytesIO(data)) as z:
        sheet = xml.fromstring(z.read("xl/workbook.xml")).find(".//{*}sheet")
        if sheet.get("name") != "Epcicom" + vintage:
            raise ValueError("Unexpected sheet")
        strings = ["".join(n.itertext()) for n in xml.fromstring(z.read("xl/sharedStrings.xml"))]
        with z.open("xl/worksheets/sheet1.xml") as src:
            for _, row in xml.iterparse(src, events=["end"]):
                if not row.tag.endswith("}row"):
                    continue
                cells = {}
                for c in row:
                    val = c.findtext("{*}v", "")
                    cells[c.get("r")[0]] = strings[int(val)] if c.get("t") == "s" else val
                line = int(row.get("r"))
                if cells.get("J"):
                    yield line, [cells[k] for k in "ABCDEFGHIJKLMN"]
                row.clear()


def extract(inputs):
    tables = []
    for data, year in zip(inputs, ["2025", "2026"]):
        table = {}
        for number, fields in rows(data, year):
            if fields[9] in table:
                raise ValueError("Duplicate INSEE code")
            table[fields[9]] = [number, *fields]
        tables.append(table)
    old, new = tables
    if old.keys() != new.keys() or len(old) != 34872:
        raise ValueError("Unexpected key universe")
    changes = sorted(k for k in old if old[k][2] != new[k][2])
    if len(changes) != 45:
        raise ValueError("Unexpected membership delta")
    # Keep one unchanged control and the exact cell values from each side.
    for table in tables:
        stream = io.StringIO()
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["worksheet_row", *table["insee"][1:]])
        writer.writerows(table[k] for k in ["01001", *changes])
        yield stream.getvalue().encode()


def project(raw):
    fields = ["insee", "siren", "raison_sociale"]
    dest = io.StringIO()
    writer = csv.writer(dest, lineterminator="\n")
    writer.writerow(fields)
    for row in csv.DictReader(io.StringIO(raw.decode()), strict=True):
        writer.writerow([row[k] for k in fields])
    return dest.getvalue().encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    meta = json.loads((HERE / "case.json").read_bytes())
    if digest((HERE / "record.txt").read_bytes()) != meta["record_sha256"]:
        raise ValueError("Correction record changed")
    originals, excerpts = [], []
    for side in ("before", "after"):
        raw = (HERE / f"{side}.source.csv").read_bytes()
        if digest(raw) != meta[side + "_excerpt_sha256"]:
            raise ValueError("Source extract mismatch")
        excerpts.append(raw)
        if args.online:
            with urlopen(meta[side + "_url"], timeout=90) as response:
                data = response.read()
            if digest(data) != meta[side + "_sha256"]:
                raise ValueError("Source checksum mismatch")
            originals.append(data)
        path = HERE / f"{side}.csv"
        if args.write:
            path.write_bytes(project(raw))
        elif path.read_bytes() != project(raw):
            raise ValueError("Projection mismatch")
    if args.online and list(extract(originals)) != excerpts:
        raise ValueError("Workbook selection mismatch")
    print("EPCI worksheet extracts verified")


if __name__ == "__main__":
    main()
