"""Independent CSV reader + breadth-first oracle for multi-table dependency trace."""
import argparse
import csv
from collections import defaultdict, deque
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/csv-trace"


def run(cli, plan, code):
    process = subprocess.run(["node", str(cli), "csv", "trace", str(plan)],
                             capture_output=True, text=True, encoding="utf-8", timeout=20)
    assert process.returncode == code, (process.returncode, code, process.stdout[:1000], process.stderr)
    payload = json.loads(process.stderr if code == 2 else process.stdout)
    assert payload["complete"] == (code != 2)
    assert payload["ok"] == (code == 0)
    return payload if code == 2 else payload["report"]


def rows(path, keys):
    result = defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        _ = reader.fieldnames
        prior = reader.line_num
        for row in reader:
            key = tuple(row[col] for col in keys)
            result[key].append((row, [prior + 1, reader.line_num]))
            prior = reader.line_num
    return result


def oracle(plan_path, result):
    plan = json.loads(plan_path.read_text())
    tables = {t["name"]: t for t in plan["tables"]}
    old = {}
    new = {}
    conflicts = set()
    removed = set()
    for name, t in tables.items():
        old[name] = rows(plan_path.parent / t["before"], t["keys"])
        new[name] = rows(plan_path.parent / t["after"], t["keys"])
        for key in old[name].keys() | new[name].keys():
            if "" in key or len(old[name].get(key, [])) > 1 or len(new[name].get(key, [])) > 1:
                conflicts.add((name, key))
            elif key not in new[name]:
                removed.add((name, key))
    # The oracle uses set joins on Python tuples, then computes shortest paths
    # independently from MoonBit's indexing/attribution code.
    direct = defaultdict(set)
    current = defaultdict(set)
    for i, rel in enumerate(plan["relationships"]):
        p, c = rel["parent"], rel["child"]
        def ref(row):
            return tuple(row[col] for col in rel["references"])
        for key, entries in new[c].items():
            child = c, key
            if child in conflicts:
                continue
            target = ref(entries[0][0])
            parent = p, target
            if "" in target or parent in conflicts:
                continue
            if target in new[p]:
                current[parent].add((child, i))
            elif key in old[c] and ref(old[c][key][0][0]) == target and parent in removed:
                direct[parent].add((child, i))
    seen_roots = set()
    direct_rows, potential_rows = set(), set()
    for root_report in result["roots"]:
        def node(row):
            return row["table"], tuple(row["key"])

        def check_location(record):
            table, key = node(record)
            assert record["before_file"] == tables[table]["before"]
            assert record["after_file"] == tables[table]["after"]
            for index, field in ((old, "old_lines"), (new, "new_lines")):
                expected = index[table].get(key, [])
                assert record.get(field) == (expected[0][1] if len(expected) == 1 else None)

        root = node(root_report["root"])
        check_location(root_report["root"])
        assert root not in seen_roots
        seen_roots.add(root)
        distances = {root: 0}
        queue = deque([root])
        while queue:
            parent = queue.popleft()
            edges = direct[parent] if parent == root else current[parent]
            for child, _ in edges:
                if child not in distances:
                    distances[child] = distances[parent] + 1
                    queue.append(child)
        del distances[root]
        actual = {}
        for effect in root_report["affected"]:
            target = node(effect["target"])
            assert target not in actual, "duplicate target from a diamond or cycle"
            actual[target] = effect["hops"]
            assert effect["kind"] == ("direct_broken" if effect["hops"] == 1 else "potential_downstream")
            (direct_rows if effect["hops"] == 1 else potential_rows).add(target)
            check_location(effect["target"])
            steps = effect["path"]
            assert len(steps) == effect["hops"] + 1
            assert node(steps[0]["record"]) == root and node(steps[-1]["record"]) == target
            assert steps[0].get("relationship_index") is None
            for j, step in enumerate(steps):
                check_location(step["record"])
                if j:
                    parent, child = node(steps[j - 1]["record"]), node(step["record"])
                    assert (child, step["relationship_index"]) in (direct[parent] if j == 1 else current[parent])
        assert actual == distances, (root, actual, distances)
    assert seen_roots == removed
    for stat in result["tables"]:
        name = stat["table"]
        assert stat["old_rows"] == sum(map(len, old[name].values()))
        assert stat["new_rows"] == sum(map(len, new[name].values()))
        assert stat["direct_affected_rows"] == sum(t == name for t, _ in direct_rows)
        assert stat["potential_affected_rows"] == sum(t == name for t, _ in potential_rows)
        assert {tuple(c["key"]) for c in stat["conflicts"]} == {k for t, k in conflicts if t == name}
    return result


def write(path, text):
    path.write_bytes(text.encode("utf-8"))


def replay(cli, work, run=run):
    plan = work / "plan.json"
    shutil.copytree(EXAMPLE, work, dirs_exist_ok=True)
    first = oracle(plan, run(cli, plan, 1))
    root, = first["roots"]
    assert root["root"]["old_lines"] == [2, 3]
    assert [(a["target"]["table"], a["target"]["key"], a["hops"]) for a in root["affected"]] == [
        ("orders", ["A"], 1), ("shipments", ["S1"], 2), ("events", ["E1"], 2),
        ("events", ["E3"], 2), ("audits", ["T1"], 3),
    ]
    assert first["relationships"][0]["findings"][0]["reason"] == "target_removed"

    original = plan.read_text(encoding="utf-8")
    for key in ('"tables"', r'"t\u0061bles"'):
        write(plan, '{' + key + ':[],' + original.lstrip()[1:])
        failure = run(cli, plan, 2)
        assert "Duplicate" in failure["message"] and "tables" in failure["message"]
    write(plan, original)

    # Ambiguity, missing references for newly added and changed rows, older
    # missing reference, composite-empty key, CRLF and multiline attribution.
    write(work / "before/products.csv",
          'region,sku,name\r\nnorth,001,"Notebook\r\n(discontinued)"\r\nsouth,001,Notebook\r\nold,002,One\r\nold,002,Two\r\n')
    write(work / "after/products.csv",
          "region,sku,name\r\nsouth,001,Notebook\r\nold,002,One\r\nwest,001,One\r\nwest,001,Two\r\n,9,Empty\r\n")
    write(work / "before/orders.csv",
          "order_id,region,sku\nA,north,001\nB,south,001\nC,north,001\nX,never,99\nY,old,002\nZ,south,001\nD,north,001\n")
    write(work / "after/orders.csv",
          "order_id,region,sku\nB,south,001\nC,missing,001\nA,north,001\nX,never,99\nY,old,002\nZ,west,001\nD,north,001\nD,north,001\nN,north,001\n")
    second = oracle(plan, run(cli, plan, 1))
    relation = second["relationships"][0]
    reasons = {f["key"][0]: f["reason"] for f in relation["findings"]}
    assert reasons == {"A": "target_removed", "C": "reference_changed", "X": "already_missing",
                       "Y": "restored", "Z": "ambiguous_target", "N": "source_added"}
    assert relation["excluded_conflicted_links"] == 4  # two D, Y, Z
    products, orders, *_ = second["tables"]
    assert len(products["conflicts"]) == 3 and len(orders["conflicts"]) == 1
    by_key = {tuple(c["key"]): c for c in products["conflicts"]}
    assert by_key[("old", "002")]["old_lines"] == [[5, 5], [6, 6]]
    assert by_key[("west", "001")]["new_lines"] == [[4, 4], [5, 5]]
    assert by_key[("", "9")]["reason"] == "empty_key"
    assert second["roots"][0]["root"]["old_lines"] == [2, 3]
    assert tuple(second["roots"][0]["root"]["key"]) == ("north", "001")
    assert any(f["new_status"] == "ambiguous" for f in relation["findings"])
    # D's duplicate rows cannot be visited, N's new row and C's changed ref
    # cannot seed deletion attribution, Y's historically ambiguous identity
    # is explicitly excluded from the current graph.
    assert {a["target"]["key"][0] for a in second["roots"][0]["affected"]} == {"A", "S1", "E1", "E3", "T1"}

    # Rewiring a previously reachable branch is not evidence in the new graph.
    shutil.copytree(EXAMPLE, work, dirs_exist_ok=True)
    write(work / "after/shipments.csv",
          "shipment_id,order_id,first_event\nS1,B,E1\nS2,B,E2\n")
    write(work / "after/events.csv",
          "event_id,shipment_id,order_id,note\nE2,S2,B,ok\nE1,S1,B,ok\n")
    rewired = oracle(plan, run(cli, plan, 1))
    assert [a["target"]["key"] for a in rewired["roots"][0]["affected"]] == [["A"]]

    # No-change clean report.
    shutil.copytree(EXAMPLE, work, dirs_exist_ok=True)
    for item in (work / "after").iterdir():
        shutil.copyfile(work / "before" / item.name, item)
    clean = oracle(plan, run(cli, plan, 0))
    assert not clean["roots"]

    config = json.loads(plan.read_text())
    config["tables"][0]["before"] = "./before//./products.csv"
    write(plan, json.dumps(config))
    assert not run(cli, plan, 0)["roots"]
    config["tables"][0]["keys"] = ["unknown"]
    write(plan, json.dumps(config))
    run(cli, plan, 2)
    config["tables"][0]["keys"] = ["region", "sku"]
    config["tables"][0]["before"] = "../outside.csv"
    write(plan, json.dumps(config))
    run(cli, plan, 2)
    config["tables"][0]["before"] = "escape.csv"
    write(plan, json.dumps(config))
    external = work.parent / "outside.csv"
    write(external, "region,sku\nX,Y\n")
    try:
        (work / "escape.csv").symlink_to(external)
    except (OSError, NotImplementedError):
        pass
    else:
        run(cli, plan, 2)
    config["tables"][0]["before"] = "before/products.csv"
    config["relationships"][0]["references"] = ["sku"]
    write(plan, json.dumps(config))
    run(cli, plan, 2)
    config["relationships"][0]["references"] = ["region", "sku"]
    write(plan, json.dumps(config))
    write(work / "after/products.csv", 'region,sku,name\nR,X,"unterminated')
    run(cli, plan, 2)
    config["tables"][0]["unexpected"] = True
    write(plan, json.dumps(config))
    run(cli, plan, 2)

    # Two deleted roots share direct and potential descendants. Counts within
    # a single category are unique per table, but categories may overlap.
    multi = {"tables": [{"name": "multi", "before": "multi-old.csv",
                         "after": "multi-new.csv", "keys": ["id"]}],
             "relationships": [
                {"parent": "multi", "child": "multi", "references": ["p"]},
                {"parent": "multi", "child": "multi", "references": ["q"]}]}
    write(plan, json.dumps(multi))
    write(work / "multi-old.csv", "id,p,q\n1,,\n2,,\n3,1,2\n4,3,2\n")
    write(work / "multi-new.csv", "id,p,q\n3,1,2\n4,3,2\n")
    multiple = oracle(plan, run(cli, plan, 1))
    assert len(multiple["roots"]) == 2
    assert multiple["tables"][0]["direct_affected_rows"] == 2
    assert multiple["tables"][0]["potential_affected_rows"] == 1

    # Many hops through a self-referencing table: check the exact depth and
    # explicit refusal before a quadratic path report grows without bound.
    chain_table = {"name": "chain", "before": "chain-old.csv",
                   "after": "chain-new.csv", "keys": ["id"]}
    chain_plan = {"tables": [chain_table], "relationships": [
        {"parent": "chain", "child": "chain", "references": ["parent"]}]}
    write(plan, json.dumps(chain_plan))
    for size in (101, 500):
        lines = [f"{n},{n-1}" for n in range(1, size)]
        write(work / "chain-old.csv", "id,parent\n0,\n" + "\n".join(lines) + "\n")
        write(work / "chain-new.csv", "id,parent\n" + "\n".join(lines) + "\n")
        if size == 101:
            chain = oracle(plan, run(cli, plan, 1))
            assert chain["roots"][0]["affected"][-1]["hops"] == 100
        else:
            refused = run(cli, plan, 2)
            assert "path-record limit" in refused["message"]
    # Repeated scans of the same child still count cumulatively even though
    # the underlying input files are small.
    ref_cols = [f"p{n}" for n in range(501)]
    wide = {"tables": [{"name": "wide", "before": "wide-old.csv",
                        "after": "wide-new.csv", "keys": ["id"]}],
            "relationships": [{"parent": "wide", "child": "wide", "references": [col]}
                              for col in ref_cols]}
    write(plan, json.dumps(wide))
    payload = "id," + ",".join(ref_cols) + "\n" + "".join(
        str(n) + "," * len(ref_cols) + "\n" for n in range(1000))
    write(work / "wide-old.csv", payload)
    write(work / "wide-new.csv", payload)
    refused = run(cli, plan, 2)
    assert "cumulative row-scan limit" in refused["message"]
    return {"sample_affected": len(root["affected"]), "ambiguity_cases": reasons,
            "verified_chain_hops": 100, "oversized_path_report_rejected": True,
            "cumulative_scan_limit_rejected": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="moonfriction-csv-trace-") as tmp:
        print(json.dumps(replay(args.cli.resolve(), Path(tmp) / "plan"), ensure_ascii=False))
