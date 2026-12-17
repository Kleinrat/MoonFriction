"""Counterfactual timelines for the frozen OurAirports reversion test."""
from copy import deepcopy
import json

from holdout import HERE, RULE, decisions, locked, score

rule = locked((HERE / "rule.json").read_bytes(), RULE)


def pair(field="name", before="A", after=""):
    return dict(removed=[], added=[], changed=[dict(key=["1"], fields=[
        dict(field=field, before=before, after=after)])])


blank = dict(removed=[], added=[], changed=[])
first = pair()
frozen = list(decisions(first, rule["fields"]))
restore = pair(before="", after="A")
for offset in range(1, 5):
    series = [first] + [blank] * 4
    series[offset] = restore
    result = score(series, rule)
    assert result["tp"] == (offset <= 3) and result["fp"] == (offset > 3)
    assert frozen == list(decisions(first, rule["fields"]))
assert score([first, restore, blank], rule)["pending_alerts"] == 1
assert score([pair(after="B"), pair(before="B", after="A"), blank, blank], rule)["fn"] == 1
assert score([first, pair(field="ident", after="A"), blank, blank], rule)["fp"] == 1
removed = dict(blank, removed=[dict(key=["1"])])
added = dict(blank, added=[dict(key=["1"], values={"name": "A"})])
assert score([removed, added, blank, blank], rule)["tp"] == 1
assert score([first, removed, added, blank], rule)["tp"] == 1
other = deepcopy(added)
other["added"][0]["key"] = ["2"]
assert score([first, removed, other, blank], rule)["fp"] == 1
try:
    locked(json.dumps(dict(rule, horizon=2)).encode(), RULE)
except ValueError:
    pass
else:
    raise AssertionError("modified rule accepted")
print("Holdout horizon, late/missing labels, negative controls and tamper checks passed.")
