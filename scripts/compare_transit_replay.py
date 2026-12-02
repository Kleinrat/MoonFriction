"""Check two full public runs against the pinned feeds, ignoring machine timings."""
import argparse
import json
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[1] / "docs/benchmarks/transit-replay-manifest.json"


def outcomes(report, samples):
    rounds = report["rounds"]
    if len(rounds) != len(samples):
        raise ValueError("Replay omits or adds an archive")
    for result, sample in zip(rounds, samples):
        if (result["period"], result["archive_sha256"]) != (sample["sample_date"], sample["sha256"]):
            raise ValueError(f"Unexpected date, order or archive digest at {sample['sample_date']}")
        for strategy in ("incremental", "rebuild"):
            for measured in (result[strategy], result["original"][strategy], result["injected"][strategy]):
                del measured["ms"], measured["peak_rss_mib"]
        yield result


def compare(first, second):
    samples = json.loads(MANIFEST.read_text(encoding="utf-8"))["samples"]
    reports = [json.loads(path.read_text(encoding="utf-8")) for path in (first, second)]
    if reports[0]["contract"] != reports[1]["contract"]:
        raise ValueError("Different validation contracts")
    for left, right in zip(*(outcomes(report, samples) for report in reports)):
        for key in sorted(left.keys() | right.keys()):
            if key not in left or key not in right or left[key] != right[key]:
                raise ValueError(f"{left['period']}: differing {key}")
    print(f"{len(samples)} pinned feeds matched for inputs, index changes and diagnostic results.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("replay", type=Path)
    args = parser.parse_args()
    compare(args.reference, args.replay)
