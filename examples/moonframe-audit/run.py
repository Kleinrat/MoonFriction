"""Read MoonFriction's IANA issue report with the published MoonFrame library."""

from pathlib import Path
from shutil import copyfile
import subprocess
import tempfile


def main():
    example = Path(__file__).resolve().parent
    root = example.parents[1]
    data = root / "examples" / "iana-tzdb"
    with tempfile.TemporaryDirectory(prefix="moonframe-audit-") as directory:
        consumer = Path(directory)
        for name in ("moon.mod", "moon.pkg", "main.mbt"):
            copyfile(example / name, consumer / name)
        with (consumer / "issues.csv").open("wb") as report:
            subprocess.run(
                [
                    "node", root / "scripts" / "cli.mjs", "reconcile",
                    data / "countries.csv", data / "memberships.csv",
                    "--key", "country", "country", "--format", "csv",
                ],
                stdout=report,
                check=True,
            )
        subprocess.run(["moon", "run", ".", "--target", "native"], cwd=consumer, check=True)


if __name__ == "__main__":
    main()
