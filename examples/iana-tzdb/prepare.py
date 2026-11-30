"""Write the full zone1970.tab projection to stdout from the pinned IANA archive."""
import argparse
import csv
import hashlib
import io
from pathlib import Path
import sys
import tarfile

EXPECTED = "11810413345fc7805017e27ea9fa4885fd74cd61b2911711ad038f5d28d71474"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("archive", type=Path)
parser.add_argument("--table", choices=("zones", "countries", "memberships"), default="zones")
args = parser.parse_args()
archive = args.archive.read_bytes()
if hashlib.sha256(archive).hexdigest() != EXPECTED:
    raise SystemExit("Expected the unmodified IANA tzdata2025b.tar.gz")
with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as source:
    lines = source.extractfile("iso3166.tab" if args.table == "countries" else "zone1970.tab").read().decode("utf-8").splitlines()

sys.stdout.reconfigure(encoding="utf-8", newline="")
writer = csv.writer(sys.stdout, lineterminator="\n")
writer.writerow({"zones": ["zone", "country_codes", "coordinates", "comment"],
                 "countries": ["country", "name"], "memberships": ["zone", "country"]}[args.table])
for line in lines:
    if not line or line.startswith("#"):
        continue
    if args.table == "countries":
        code, name = line.split("\t")
        writer.writerow([code, name])
        continue
    countries, coordinates, zone, *comments = line.split("\t")
    if len(comments) > 1:
        raise ValueError(f"Unexpected extra columns for {zone}")
    if args.table == "memberships":
        writer.writerows((zone, country) for country in countries.split(","))
    else:
        writer.writerow([zone, countries, coordinates, comments[0] if comments else ""])
