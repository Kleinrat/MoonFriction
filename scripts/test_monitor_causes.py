"""Compare complete cause facts with independent CSV fixtures in both engines."""
import csv
import json
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from test_csv_monitor import ROOT, run


def patterns(row):
    return {item["pattern"]: item for item in row["causes"]["findings"]}


def expect(row, **values):
    facts = row["causes"]["facts"]
    for field, value in values.items():
        assert facts[field] == value, (row["delivery"], field, value, facts[field])


def compare(path, code):
    full = run(path, code)
    disk = run(path, code, "--external", "--memory-mib", 1)
    assert full["history_sha256"] == disk["history_sha256"]
    assert len(full["timeline"]) == len(disk["timeline"])
    for ref, row in zip(full["timeline"], disk["timeline"]):
        assert row["delivery"] == ref["delivery"]
        causes = row["causes"]
        facts = causes["facts"]
        assert facts == dict(ref["causes"]["facts"], examples_truncated=row["examples_truncated"])
        assert causes["findings"] == ref["causes"]["findings"]
        assert facts["active_count"] == row["active_count"]
        assert facts["has_baseline"] == bool(row["baseline"])
        assert len(patterns(row)) == len(causes["findings"])
        assert not row["active_count"] or causes["findings"]
        for item in causes["findings"]:
            assert item["observation"] and item["next_check"]
            assert item["evidence"] and set(item["evidence"]) <= facts.keys()
    return disk["timeline"]


def scenario(work, deliveries, identity="stable", min_drop=1):
    with_refs = len(deliveries[0]) == 2
    tables = [dict(name="items", keys=["id"])]
    links = []
    if with_refs:
        tables.append(dict(name="orders", keys=["id"]))
        links.append(dict(parent="items", child="orders", references=["item"]))
    snapshots = []
    for day, batch in enumerate(deliveries, 1):
        files = {}
        for table, values in zip(tables, batch):
            name = table["name"]
            file = work / f"{name}-{day}.csv"
            with file.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream)
                writer.writerow(["id", "group" if name == "items" else "item"])
                writer.writerows(values)
            files[name] = file.name
        snapshots.append(dict(date=f"2026-12-{day:02}", revision=0, files=files))
    plan = dict(tables=tables, relationships=links, groups=["group"], cycle="all",
                identity=identity, window=4, min_history=2, min_drop=min_drop,
                mad_multiplier=3, snapshots=snapshots)
    file = work / "plan.json"
    file.write_text(json.dumps(plan), encoding="utf-8")
    return file


def bundled():
    rows = compare(ROOT / "examples/csv-monitor/plan.json", 0)
    assert not any(patterns(r) for r in rows[:3])
    gap, partial, recovered, normal, swapped, final = rows[3:]
    expect(gap, target_removed=2, potential_rows=2, missing_sequences=1, missing=2)
    assert {"target_removed", "potential_downstream", "contiguous_key_gap"} <= patterns(gap).keys()
    assert not patterns(gap)["potential_downstream"].get("hypothesis")
    expect(partial, resolved=2, unverified_references=1, active_count=4)
    assert {"issues_resolved", "recovery_unverified"} <= patterns(partial).keys()
    assert not patterns(normal) and set(patterns(recovered)) == set(patterns(final)) == {"recovered"}
    expect(swapped, old_rows=5, rows=5, added=2, missing=2, recurring=4, total_drop=False)
    assert "recurring" in patterns(swapped)
    assert "换号" in patterns(swapped)["equal_count_replacement"]["hypothesis"]
    return gap["causes"]["facts"]


def movements(work):
    base = [("01", "a"), ("02", "a"), ("03", "b")]
    moved = [("01", "b"), ("02", "b"), ("03", "b")]
    lost = [("03", "b")]
    # One group is empty for three different reasons, with the same clean peer.
    rows = compare(scenario(work, [(base,), (base,), (moved,), (moved[1:],), (lost,)]), 1)
    expect(rows[2], moved_keys=2, missing=0, empty_groups=1, all_keys_missing_groups=0)
    expect(rows[3], moved_keys=1, missing=1, empty_groups=1, all_keys_missing_groups=0)
    expect(rows[4], moved_keys=0, missing=2, empty_groups=1, all_keys_missing_groups=1)
    for row in rows[2:4]:
        assert "group_movement" in patterns(row) and "whole_group_missing" not in patterns(row)
    assert "whole_group_missing" in patterns(rows[4])
    quiet = compare(scenario(work, [(base,), (moved,)]), 0)[1]
    assert quiet["ok"] and set(patterns(quiet)) == {"group_movement"}
    # Pure turnover at equal volume is expected for rotating IDs.
    other = [("11", "a"), ("12", "a"), ("13", "b")]
    rows = compare(scenario(work, [(base,), (base,), (other,), (moved,)], "rotating"), 1)
    assert not patterns(rows[2])
    assert set(patterns(rows[3])) == {"volume_drop"}
    expect(rows[3], missing=0, moved_keys=0, all_keys_missing_groups=0, empty_groups=1)
    # Equal row totals can hide a duplicate and a blank, rather than new unique keys.
    masked = [("03", "b"), ("03", "b"), ("", "b")]
    row = compare(scenario(work, [(base,), (masked,)]), 1)[1]
    expect(row, blank_keys=1, duplicate_keys=1, added=0, missing=2)
    assert {"blank_key", "duplicate_key"} <= patterns(row).keys()
    assert "equal_count_replacement" not in patterns(row)


def references(work):
    main = [("1", "g"), ("2", "g")]
    good = [("A", "1"), ("B", "2")]
    bad = [("A", "8"), ("B", "2"), ("C", "9")]
    first, clean, broken, hidden, repaired = compare(scenario(work, [
        (main, bad), (main, good + [("C", "2")]), (main, [("A", "8"), ("D", "9")]),
        (main, [("A", ""), ("D", "1"), ("D", "2")]),
        (main, good + [("D", "2")]),
    ]), 0)
    expect(first, already_missing=2, has_baseline=False, target_removed=0)
    assert set(patterns(first)) == {"unresolved_without_baseline"}
    assert clean["ok"] and repaired["ok"]
    expect(broken, reference_changed=1, source_added=1, target_removed=0, recurring=1)
    assert {"reference_changed", "source_added"} <= patterns(broken).keys()
    expect(hidden, unverified_references=2, duplicate_keys=1, active_count=3)
    assert "recovery_unverified" in patterns(hidden) and "recovered" not in patterns(hidden)
    ambiguous = [("1", "g"), ("1", "g"), ("2", "g")]
    for identity in ("stable", "rotating"):
        row = compare(scenario(work, [(main, good), (ambiguous, good)], identity), 1)[1]
        expect(row, ambiguous_target=1, duplicate_keys=1, target_removed=0)
        assert set(patterns(row)) == {"ambiguous_target", "duplicate_key"}


def compound_keys(work):
    # Equal-looking numeric runs are split by digit width, group and prefix.
    data = [("a", "01", "g"), ("a", "2", "g"), ("a", "03", "g"),
            ("b", "04", "g"), ("b", "05", "x")]
    path = scenario(work, [([],), ([],)])
    plan = json.loads(path.read_text(encoding="utf-8"))
    plan["tables"][0]["keys"] = ["tenant", "id"]
    for day, values in enumerate((data, []), 1):
        with (work / f"items-{day}.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["tenant", "id", "group"])
            writer.writerows(values)
    path.write_text(json.dumps(plan), encoding="utf-8")
    row = compare(path, 1)[1]
    expect(row, missing=5, missing_sequences=0, all_keys_missing_groups=2, volume_ready=False)
    assert set(patterns(row)) == {"whole_group_missing"}


def multiple_links(work):
    main = [("1", "g"), ("2", "g")]
    path = scenario(work, [(main, []), (main[1:], [])])
    plan = json.loads(path.read_text(encoding="utf-8"))
    plan["relationships"].append(dict(parent="items", child="orders", references=["other"]))
    for day in (1, 2):
        file = work / f"orders-{day}.csv"
        file.write_text("id,item,other\nA,1,1\n", encoding="utf-8")
    path.write_text(json.dumps(plan), encoding="utf-8")
    row = compare(path, 1)[1]
    expect(row, missing=1, target_removed=2, active_count=3)
    assert row["tables"][1]["direct_affected_rows"] == 1


def bounded(work):
    groups = [f'北,"区"\n{i}' for i in range(61)]
    base = [(f"{i:03}{j}", g) for i, g in enumerate(groups) for j in (1, 2)]
    orders = [(key, key) for key, _ in base]
    duplicate = base * 2 + [("", "extra")]
    rows = compare(scenario(work, [
        (base, orders), (base, orders), ([], orders), (duplicate, orders),
        (base, orders), ([], orders),
    ]), 1)
    missing, conflict, recovered, recurring = rows[2:]
    with (work / "items-1.csv").open(newline="", encoding="utf-8") as stream:
        original = list(csv.DictReader(stream))
    ids = {r["id"] for r in original}
    counts = Counter(r["group"] for r in original)
    assert len(ids) > len(missing["missing"]) == 50
    assert len(counts) > len(missing["volume"]["drops"]) == 50
    expect(missing, missing=len(ids), disappeared_keys=len(ids), target_removed=len(ids),
           all_keys_missing_groups=len(counts), missing_sequences=len(counts),
           empty_groups=len(counts), examples_truncated=True)
    expect(conflict, duplicate_keys=len(ids), blank_keys=1, ambiguous_target=len(ids),
           unverified_missing_keys=len(ids), unverified_references=len(ids))
    assert "whole_group_missing" not in patterns(conflict)
    expect(recovered, resolved=conflict["active_count"], active_count=0)
    expect(recurring, recurring=missing["active_count"])
    return len(ids)


def bridge(facts):
    # Reject malformed summaries before attaching a plausible-looking explanation.
    script = """
        import {monitor_causes_json} from './_build/js/release/build/src/api/api.js';
        import {readFileSync} from 'node:fs';
        const cases = JSON.parse(readFileSync(0, 'utf8'));
        console.log(JSON.stringify(cases.map(x => JSON.parse(monitor_causes_json(x)))));
    """
    cases = ["{", "{}", json.dumps(dict(facts, rows=1.5)),
             json.dumps(dict(facts, missing=-1)), json.dumps(dict(facts, active_count=0)),
             json.dumps(facts)]
    out = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT,
                         input=json.dumps(cases), encoding='utf-8', capture_output=True, check=True, timeout=10)
    reports = json.loads(out.stdout)
    assert all(not r["complete"] and r["message"] for r in reports[:-1])
    assert reports[-1]["complete"] and not reports[-1]["ok"]
    assert reports[-1]["report"]["facts"] == facts


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required. Run without -O")
    bridge(bundled())
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        movements(work)
        references(work)
        compound_keys(work)
        multiple_links(work)
        size = bounded(work)
    print(json.dumps(dict(passed=True, both_engines=True, bounded_missing=size,
                          identity_modes=2, bridge_validated=True)))
