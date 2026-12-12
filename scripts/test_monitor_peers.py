"""Exercise the scorer against plausible wrong answers. No third-party packages needed."""
from copy import deepcopy
from pathlib import Path
import tempfile

from benchmark_monitor_peers import fixture, run, verify


def reject(rows, truth):
    try:
        verify("moonfriction", rows, truth)
    except ValueError:
        return
    raise RuntimeError("Incorrect diagnostics passed comparison")


with tempfile.TemporaryDirectory() as tmp:
    plan, labels, _ = fixture(Path(tmp), 42, 12)
    result, _, _ = run(Path(tmp), "moonfriction", plan)
    verify("moonfriction", result, labels)
    reject(result[:-1], labels)
    for index, field in [(3, "physical"), (4, "resolved"), (6, "previous"), (6, "downstream")]:
        changed = deepcopy(result)
        entry = list(changed[index][field][0])
        entry[-1] = entry[-1] + 1 if field == "physical" else "incorrect"
        changed[index][field][0] = entry
        reject(changed, labels)
    for index, field in [(3, "direct"), (8, "missing")]:
        changed = deepcopy(result)
        changed[index][field].pop()
        reject(changed, labels)
    changed = deepcopy(result)
    changed[10]["missing"].append(["north", "000001"])
    reject(changed, labels)
    changed = deepcopy(result)
    changed[6]["direct"].append(changed[6]["direct"][0])
    reject(changed, labels)
    print("Monitor peer scoring: valid replay accepted and 9 corrupted reports rejected.")
