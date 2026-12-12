"""Compare a six-delivery checkpoint plus a recurrence and correction against eight fresh deliveries."""
import argparse
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

from benchmark_delivery_scale import measured, sha
from benchmark_monitor_scale import canonical, digest, fixture, oracle, receipts, verify

ROOT = Path(__file__).resolve().parents[1]


def check(work, size, timeout):
    plan = fixture(work, size)
    inputs = {f.name: sha(f) for f in sorted(work.glob("*.csv"))}
    scratch = work / "temp"
    scratch.mkdir()
    state = work / "checkpoint"
    cli = ROOT / "scripts/cli.mjs"

    def phase(name, status, *flags):
        report, values = measured(work, cli, ["monitor", "plan.json", *flags],
                                  status, scratch, timeout)
        values["retained_state_bytes"] = sum(f.stat().st_size for f in state.glob("*"))
        if flags:
            values.update(report.pop("incremental"))
        print(f"{size} {name}: {values}", file=sys.stderr, flush=True)
        return report, values

    # The seventh delivery is a real change (two old keys are replaced).
    # Compare each saved prefix with the matching prefix of a fresh replay.
    path = work / "plan.json"
    path.write_bytes(canonical(dict(plan, snapshots=plan["snapshots"][:6])))
    opts = ["--state-dir", state.name, "--history", "history"]
    first, build = phase("initial_six", 0, *opts)
    assert build["computed_deliveries"] == 6 and build["reused_deliveries"] == 0
    path.write_bytes(canonical(plan))
    full, replay = phase("fresh_eight", 0)
    assert first["timeline"] == full["timeline"][:6]
    path.write_bytes(canonical(dict(plan, snapshots=plan["snapshots"][:7])))
    change, seventh = phase("append_recurrence", 1, *opts, "--expect-history", first["history_sha256"])
    assert seventh["reused_deliveries"] == 6 and seventh["computed_deliveries"] == 1
    assert seventh["indexed_files"] == 1
    assert change["timeline"] == full["timeline"][:7]
    assert change["timeline"][-1]["status"] == "recurring"
    path.write_bytes(canonical(plan))
    final, eighth = phase("append_correction", 0, *opts, "--expect-history", change["history_sha256"])
    assert eighth["reused_deliveries"] == 7 and eighth["computed_deliveries"] == 1
    assert eighth["indexed_files"] == 0 and final == full
    again, unchanged = phase("unchanged", 0, *opts, "--expect-history", final["history_sha256"])
    assert unchanged["computed_deliveries"] == unchanged["indexed_files"] == 0
    assert unchanged["reused_deliveries"] == 8 and again == full
    assert all(sha(work / name) == value for name, value in inputs.items())
    verify(plan, final, oracle(work, size))
    receipts(work, plan, inputs, final)
    patterns = [[item["pattern"] for item in r["causes"]["findings"]] for r in full["timeline"]]
    assert {"equal_count_replacement", "recurring", "target_removed"} <= set(patterns[6])
    assert "recovered" in patterns[7]
    return dict(rows_per_full_snapshot=size, initial_six=build, fresh_eight=replay,
                append_recurrence=seventh, append_correction=eighth, unchanged=unchanged,
                input_sha256=inputs, history_sha256=final["history_sha256"],
                report_sha256=digest(canonical(final)), full_report_equal=True,
                statuses=[r["status"] for r in full["timeline"]], cause_patterns=patterns,
                python_csv_verified=True, receipts_verified=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to retain verification")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[10000])
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args()
    env = dict(os=platform.system(), machine=platform.machine(),
               node=subprocess.check_output(["node", "-v"], text=True).strip(),
               python=platform.python_version(), memory_mib=16, node_old_space_mib=256,
               method="Fresh processes, wall clock and wait4 RSS. Cache not flushed. Sampled temp "
                      "excludes inputs, state generations and receipts. State size after each run.")
    for n in args.sizes:
        with tempfile.TemporaryDirectory() as tmp:
            print(json.dumps(dict(environment=env, **check(Path(tmp).resolve(), n, args.timeout))), flush=True)
