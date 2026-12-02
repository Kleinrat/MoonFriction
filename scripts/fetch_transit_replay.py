"""Download the five pinned MBTA feeds for the transit replay."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import NamedTemporaryFile
from urllib.error import URLError
from urllib.request import urlopen


MANIFEST = Path(__file__).resolve().parents[1] / "docs/benchmarks/transit-replay-manifest.json"


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def fetch(cache, item):
    target = cache / (item["sample_date"] + ".zip")
    if target.exists():
        if digest(target) != item["sha256"]:
            raise ValueError(f"{target}: cached SHA-256 differs from the manifest; move this file aside and retry")
        return target
    with NamedTemporaryFile(dir=cache, suffix=".part", delete=False) as output:
        partial = Path(output.name)
    try:
        with urlopen(item["archive_url"], timeout=90) as source, partial.open("wb") as output:
            shutil.copyfileobj(source, output)
        if digest(partial) != item["sha256"]:
            raise ValueError(f"{target}: downloaded archive does not match the pinned SHA-256")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True, help="directory for verified YYYYMMDD.zip files")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    for item in json.loads(MANIFEST.read_text(encoding="utf-8"))["samples"]:
        try:
            print(fetch(args.cache, item), flush=True)
        except (OSError, ValueError, URLError) as error:
            sys.exit(f"{item['sample_date']} ({item['archive_url']}): {error}")


if __name__ == "__main__":
    main()
