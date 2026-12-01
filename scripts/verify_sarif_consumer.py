"""Run the IANA example and read its SARIF report with Microsoft's sarif-tools."""
import argparse
import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MASTER = "examples/iana-tzdb/countries.csv"
DETAIL = "examples/iana-tzdb/memberships.csv"


def main(output):
    output.mkdir(parents=True, exist_ok=True)
    report = output / "iana.sarif"
    readback = output / "reader.csv"
    command = ["node", "scripts/cli.mjs", "reconcile", MASTER, DETAIL,
               "--key", "country", "country", "--format", "sarif"]
    with report.open("wb") as target:
        result = subprocess.run(command, stdout=target, cwd=ROOT)
    if result.returncode != 0:
        raise SystemExit(f"IANA detail references should all resolve, got exit {result.returncode}")
    subprocess.run([sys.executable, "-m", "sarif", "csv", str(report), "-o", str(readback)],
                   check=True)
    with readback.open(encoding="utf-8-sig", newline="") as source:
        records = list(csv.DictReader(source))
    positions = sorted((row["Tool"], row["Code"], row["Severity"], Path(row["Location"]).as_posix(),
                        int(row["Line"])) for row in records)
    expected = [("MoonFriction", "reconcile.unused_master_keys", "note", MASTER, line)
                for line in (35, 97)]
    if positions != expected:
        raise SystemExit(f"Unexpected records returned by sarif-tools: {positions}")
    print("sarif-tools located both unreferenced country codes: BV at line 35 and HM at line 97.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path, help="Directory for iana.sarif and reader.csv")
    main(parser.parse_args().output_directory.resolve())
