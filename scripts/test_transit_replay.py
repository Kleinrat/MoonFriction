"""Run the three-week offline example with unpacked tables and a GTFS zip."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/transit-replay"


def main():
    weeks = [EXAMPLES / f"week-{number}" for number in (1, 2, 3)]
    # Real providers distribute zip archives. Mix a zip with directly readable tables.
    with tempfile.TemporaryDirectory() as temp:
        archive = Path(temp) / "week-2.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as compressed:
            for name in ("stops.txt", "stop_times.txt"):
                compressed.write(weeks[1] / name, name)
        args = [sys.executable, str(ROOT / "scripts/replay_transit.py"), weeks[0], archive, weeks[2]]
        run = subprocess.run(args, check=True, stdout=subprocess.PIPE, encoding="utf-8")
    rounds = json.loads(run.stdout)["rounds"]
    assert [entry["period"] for entry in rounds] == [week.name for week in weeks]
    assert [entry["stop_rows"] for entry in rounds] == [3, 3, 3]
    assert [entry["stop_times_rows"] for entry in rounds] == [3, 3, 3]
    assert [entry["original"]["expected_errors"] for entry in rounds] == [0, 1, 0]
    assert rounds[1]["original"]["error_examples"] == [
        {"row": 2, "start_line": 4, "end_line": 4, "stop_id": "001"}
    ]
    assert (rounds[1]["added_stop_ids"], rounds[1]["removed_stop_ids"]) == (1, 1)
    assert (rounds[2]["added_stop_ids"], rounds[2]["removed_stop_ids"]) == (0, 0)
    assert [entry["incremental"]["revision"] for entry in rounds] == [1, 2, 2]
    assert [entry["incremental"]["stats"]["changedKeys"] for entry in rounds] == [3, 2, 0]
    assert rounds[2]["incremental"]["stats"]["parsedRows"] == 0
    assert rounds[2]["rebuild"]["stats"]["parsedRows"] == 3
    for entry in rounds:
        control = entry["injected"]
        assert (control["row"], control["start_line"], control["end_line"]) == (1, 2, 3)
    print("Week 1: three stop references passed.")
    print("Week 2: station 001 was removed while station 1 still exists. "
          "The stale reference is data row 2, physical line 4.")
    print("Week 3: replacing 001 with 010 restores the timetable. "
          "Each separate probe was detected on physical lines 2–3.")


if __name__ == "__main__":
    main()
