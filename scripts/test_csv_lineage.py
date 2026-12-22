"""Verify MoonBit field lineage with Python CSV joins and a SQLite recursive closure."""
import argparse
from collections import Counter, defaultdict
import csv
from itertools import product
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(cli, plan, code):
    process = subprocess.run(["node", str(cli), "csv", "lineage", str(plan)], capture_output=True,
                             text=True, encoding="utf-8", timeout=30)
    assert process.returncode == code, (code, process.returncode, process.stderr, process.stdout[:800])
    result = json.loads(process.stderr if code == 2 else process.stdout)
    assert (result["complete"], result["ok"]) == (code != 2, code == 0)
    if code == 2:
        assert not process.stdout, "An incomplete comparison must not emit a partial result"
        return result["message"]
    return result["report"]


def snapshot(path, keys):
    rows = defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        _ = reader.fieldnames
        start = reader.line_num + 1
        for row in reader:
            rows[tuple(row[k] for k in keys)].append((row, [start, reader.line_num]))
            start = reader.line_num + 1
    return rows


def shortest(roots, edges):
    # UNION deduplicates equal-length alternatives. A simple shortest path
    # never uses more edges than the number of distinct vertices minus one.
    names = list(set(roots) | set(edges) | {t for targets in edges.values() for t in targets})
    ids = {name: i for i, name in enumerate(names)}
    result = defaultdict(dict)
    db = sqlite3.connect(":memory:")
    try:
        db.executescript("CREATE TABLE roots(r INTEGER); CREATE TABLE links(s INTEGER,t INTEGER);")
        db.executemany("INSERT INTO roots VALUES(?)", ((ids[n],) for n in roots))
        db.executemany("INSERT INTO links VALUES(?,?)",
                       ((ids[s], ids[t]) for s in edges for t in edges[s]))
        for r, n, hops in db.execute("""
            WITH RECURSIVE paths(r,n,d) AS (
                SELECT r,r,0 FROM roots
                UNION SELECT r,t,d+1 FROM paths JOIN links ON s=n WHERE d < ?
            ) SELECT r,n,min(d) FROM paths WHERE n != r GROUP BY r,n
        """, (len(ids) - 1,)):
            result[names[r]][names[n]] = hops
    finally:
        db.close()
    return result


def oracle(plan_path, report):
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    tables = {t["name"]: t for t in plan["tables"]}
    old, new, conflicts = {}, {}, set()
    for name, t in tables.items():
        old[name], new[name] = (snapshot(plan_path.parent / t[side], t["keys"])
                                for side in ("before", "after"))
        for k in old[name].keys() | new[name].keys():
            if "" in k or max(len(old[name].get(k, [])), len(new[name].get(k, []))) > 1:
                conflicts.add((name, k))

    def decode(cell):
        loc, field = cell["record"], cell["field"]
        name, key = loc["table"], tuple(loc["key"])
        assert (name, key) not in conflicts
        for side, rows, span in (("before", old, "old_lines"), ("after", new, "new_lines")):
            assert loc[side + "_file"] == tables[name][side]
            row, lines = rows[name].get(key, [({}, None)])[0]
            assert cell.get(side) == row.get(field) and loc.get(span) == lines, (cell, row, lines)
        assert key in new[name]
        return name, key, field

    cells = [decode(cell) for cell in report["cells"]]
    assert len(set(cells)) == len(cells)
    fields, failures = defaultdict(set), defaultdict(set)
    edges = defaultdict(lambda: defaultdict(dict))
    direct = set()
    assert len(report["mappings"]) == len(plan["mappings"])
    required = set()
    for i, m in enumerate(plan["mappings"]):
        rel = plan["relationships"][m["relationship_index"]]
        p, c = rel["parent"], rel["child"]
        fields[p].add(m["source"])
        fields[c].add(m["target"])
        current = stable = 0
        mismatches = set()

        def ref(row):
            return tuple(row[k] for k in rel["references"])

        for k, rows in new[c].items():
            child = rows[0][0]
            key = ref(child)
            if ((c, k) in conflicts or (p, key) in conflicts or key not in new[p] or "" in key):
                continue
            current += 1
            source, target = (p, key, m["source"]), (c, k, m["target"])
            paired = k in old[c] and ref(old[c][k][0][0]) == key and key in old[p]
            stable += int(paired)
            edges[source][target][i] = paired
            if m["mode"] == "copy" and new[p][key][0][0][m["source"]] != child[m["target"]]:
                if not paired:
                    kind = "unpaired"
                elif old[p][key][0][0][m["source"]] == old[c][k][0][0][m["target"]]:
                    kind = "introduced"
                    direct.add((source, target, i))
                else:
                    kind = "preexisting"
                failures[target].add(i)
                required.update((source, target))
                mismatches.add((source, target, kind))
        actual = report["mappings"][i]
        assert actual["mapping"] == m
        assert (actual["current_links"], actual["stable_links"]) == (current, stable)
        assert len(actual["mismatches"]) == len(mismatches)
        assert {(cells[f["source"]], cells[f["target"]], f["kind"])
                for f in actual["mismatches"]} == mismatches

    changes = {(t, k, f) for t in fields for f in fields[t] for k in new[t].keys() & old[t].keys()
               if (t, k) not in conflicts and new[t][k][0][0][f] != old[t][k][0][0][f]}
    roots = changes | failures.keys()
    distances = shortest(roots, edges)
    assert len(report["roots"]) == len(roots)
    assert {cells[r["cell"]] for r in report["roots"]} == roots
    direct_rows, potential_rows = set(), set()
    for item in report["roots"]:
        root = cells[item["cell"]]
        assert item["changed"] == (root in changes)
        assert sorted(item["mismatch_mappings"]) == sorted(failures[root])
        assert len(item["affected"]) == len(distances[root])
        assert {cells[a["target"]]: a["hops"] for a in item["affected"]} == distances[root]
        required.update(distances[root])
        for effect in item["affected"]:
            target = cells[effect["target"]]
            path = effect["path"]
            assert len(path) == effect["hops"] + 1
            assert path[0] == {"cell": item["cell"]} and path[-1]["cell"] == effect["target"]
            for prev, step in zip(path, path[1:]):
                pair = edges[cells[prev["cell"]]][cells[step["cell"]]]
                assert step["stable_reference"] == pair[step["mapping_index"]]
            proven = root in changes and any((root, target, i) in direct for i in edges[root][target])
            if proven:
                assert (root, target, path[1]["mapping_index"]) in direct
                direct_rows.add(target[:2])
            else:
                potential_rows.add(target[:2])
            assert effect["kind"] == ("direct_mismatch" if proven else "potential_downstream")
    assert set(cells) == required | roots
    for t in report["tables"]:
        name = t["table"]
        assert {tuple(c["key"]) for c in t["conflicts"]} == {k for table, k in conflicts if table == name}
        assert t["direct_affected_rows"] == sum(n == name for n, _ in direct_rows)
        assert t["potential_affected_rows"] == sum(n == name for n, _ in potential_rows)
    return report


def replay(cli, work, run=run):
    path = work / "plan.json"
    shutil.copytree(ROOT / "examples/csv-lineage", work, dirs_exist_ok=True)
    sample = oracle(path, run(cli, path, 1))
    assert len(sample["cells"]) == 7
    assert [f["kind"] for f in sample["mappings"][0]["mismatches"]] == [
        "introduced", "preexisting", "unpaired"]
    assert {c["field"] for c in sample["cells"]} == {"price", "quote", "total", "amount"}
    assert max(a["hops"] for r in sample["roots"] for a in r["affected"]) == 3

    def save(plan):
        path.write_text(json.dumps(plan), encoding="utf-8")

    # Exhaustively vary old/current source and copy values for stable, new
    # and redirected references. Include empty, padded and multiline values.
    plan = {"tables": [{"name": n, "before": n + "-old.csv", "after": n + "-new.csv", "keys": ["id"]}
                       for n in ("p", "c")],
            "relationships": [{"parent": "p", "child": "c", "references": ["ref"]}],
            "mappings": [{"relationship_index": 0, "source": "v", "target": "copy", "mode": "copy"}]}
    save(plan)
    rows = {"p-old": [["id", "v"]], "p-new": [["v", "id"]],
            "c-old": [["id", "ref", "copy"]], "c-new": [["id", "ref", "copy"]]}
    values = ["", "01", " 01", '表,"价"\r\n目']
    cases = 0
    for a, b, c, d in product(values, repeat=4):
        for state in ("stable", "added", "changed", "restored"):
            key = str(cases)
            cases += 1
            if state != "restored":
                rows["p-old"].append([key, a])
            rows["p-new"].append([b, key])
            if state != "added":
                rows["c-old"].append([key, key if state != "changed" else "other", c])
            rows["c-new"].append([key, key, d])
    for name, lines in rows.items():
        with (work / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as file:
            csv.writer(file).writerows(lines)
    cases_report = oracle(path, run(cli, path, 1))
    counts = Counter(f["kind"] for f in cases_report["mappings"][0]["mismatches"])
    assert counts == {"introduced": 48, "preexisting": 144, "unpaired": 576}

    table = {"name": "t", "keys": ["id"], "before": "old.csv", "after": "new.csv"}
    rel = {"parent": "t", "child": "t", "references": ["p"]}
    mapping = {"relationship_index": 0, "source": "v", "target": "v", "mode": "dependency"}
    single = {"tables": [table], "relationships": [rel], "mappings": [mapping]}

    def write(old, new):
        for key, text in (("before", old), ("after", new)):
            (work / table[key]).write_bytes(text.encode("utf-8"))

    # A diamond and cycle with competing edges at equal distance.
    multi = {**single, "relationships": [rel, {**rel, "references": ["q"]}],
             "mappings": [mapping, {**mapping, "relationship_index": 1, "mode": "copy"}]}
    save(multi)
    old = "id,p,q,v\n1,4,,a\n2,1,1,a\n3,1,,a\n4,2,3,a\n"
    write(old, old.replace("1,4,,a", "1,4,,b"))
    oracle(path, run(cli, path, 1))
    save(single)
    assert len(oracle(path, run(cli, path, 0))["roots"]) == 1
    write(old, old)
    assert not oracle(path, run(cli, path, 0))["cells"]

    # Conflicted parent/child in either snapshot, optional and missing
    # references, and deletion-only edges must not generate field paths.
    copying = {**single, "mappings": [{**mapping, "mode": "copy"}]}
    save(copying)
    write("id,p,v\n1,,a\n1,,b\n2,1,c\n3,,d\n4,3,e\n5,,f\n6,5,g\n7,2,h\n7,2,i\n",
          "id,p,v\n1,,d\n2,1,x\n3,,d\n3,,x\n4,3,e\n6,5,g\n7,2,j\n,1,a\n")
    invalid = oracle(path, run(cli, path, 1))
    assert invalid["relationships"][0]["excluded_conflicted_links"] == 7
    assert invalid["mappings"][0]["current_links"] == 0
    assert not invalid["roots"][0]["affected"]
    assert "target_removed" in {f["reason"] for f in invalid["relationships"][0]["findings"]}

    for m in ([mapping, {**mapping, "mode": "copy"}], [], [{**mapping, "relationship_index": -1}],
              [{**mapping, "relationship_index": 0.5}], [{**mapping, "source": "unknown"}],
              [{**mapping, "target": ""}], [{**mapping, "mode": "guess"}], [{**mapping, "extra": True}]):
        save({**single, "mappings": m})
        run(cli, path, 2)
    save({**single, "tables": [{**table, "before": "../outside.csv"}]})
    assert "relative" in run(cli, path, 2)
    duplicate = json.dumps(single).replace('"mode":', r'"m\u006fde":"copy", "mode":')
    path.write_text(duplicate, encoding="utf-8")
    failure = run(cli, path, 2)
    assert "Duplicate" in failure and "mode" in failure
    # JSON permits integral exponents. Test the original spelling rather than
    # the rounded result of a binary64 conversion.
    for text in ("1e-1000", "-1e-1000", "0.00001", "0.9999999999999999999999"):
        path.write_text(json.dumps(copying).replace('"relationship_index": 0', '"relationship_index": ' + text))
        run(cli, path, 2)
    for text in ("0.0", "-0", "0e-3"):
        path.write_text(json.dumps(copying).replace('"relationship_index": 0', '"relationship_index": ' + text))
        assert run(cli, path, 1) == invalid
    save(single)
    write("id,p,x\n1,,a", "id,p,v\n1,,a")
    assert "Unknown column: v" in run(cli, path, 2)
    write("id,p,v\n1,,a", 'id,p,v\n1,,"unterminated')
    run(cli, path, 2)
    for size in (101, 500):
        chain = "id,p,v\n0,,a\n" + "".join(f"{i},{i-1},a\n" for i in range(1, size))
        write(chain, chain.replace("0,,a", "0,,b"))
        if size == 101:
            long = oracle(path, run(cli, path, 0))
            assert long["roots"][0]["affected"][-1]["hops"] == 100
        else:
            assert "path-record limit" in run(cli, path, 2)
    # A compact input may expand into a large graph or evidence table.
    cols = [f"v{i}" for i in range(500)]
    save({**single, "mappings": [{**mapping, "target": col} for col in cols]})
    wide = "id,p,v," + ",".join(cols) + "\n" + "".join(
        f"{i},{i},a" + "," * len(cols) + "\n" for i in range(1000))
    write(wide, wide)
    assert "field and link limit" in run(cli, path, 2)
    name = "T" * 100_000
    save({**single, "tables": [{**table, "name": name}],
          "relationships": [{**rel, "parent": name, "child": name}]})
    payload = "id,p,v\n" + "".join(f"{i},{i},a\n" for i in range(700))
    write(payload, payload.replace(",a", ",b"))
    assert "cell evidence limit" in run(cli, path, 2)
    # One key, no mapped cells, 65 findings repeating 1 MiB of key text.
    refs = [f"p{i}" for i in range(65)]
    save({**single, "relationships": [{**rel, "references": [r]} for r in refs]})
    repeated = "id,v," + ",".join(refs) + "\n" + "x" * 1048576 + ",a" + "," * len(refs)
    write(repeated, repeated)
    assert "relationship evidence limit" in run(cli, path, 2)
    # All inputs fit the byte and row caps. Reusing columns across joins
    # would still allocate more than 8 Mi reference components.
    keys = [f"k{i}" for i in range(64)]
    refs = [f"p{i}" for i in range(512)]
    save({**single, "tables": [{**table, "keys": keys}],
          "relationships": [{**rel, "references": keys[:-1] + [r]} for r in refs]})
    wide = ",".join(keys + refs + ["v"]) + "\n" + "".join(
        str(i) + ",a" * 63 + "," * len(refs) + ",a\n" for i in range(129))
    write(wide, wide)
    assert "join component limit" in run(cli, path, 2)
    save(single)
    for text, reason in [
            ("id,p,v\n" + ",,\n" * 500001, "row-scan limit"),
            ("," * 4096, "column limit")]:
        write(text, "id,p,v\n")
        assert reason in run(cli, path, 2)
    # Even after projection there are over four million selected cells.
    dense = ["id", "p", "v"] + ["k" + str(i) for i in range(2045)]
    save({**single, "tables": [{**table, "keys": dense}],
          "relationships": [{**rel, "references": dense}]})
    write(",".join(dense) + "\n" + ("," * 2047 + "\n") * 2048, "id,p,v\n")
    assert "input cell limit" in run(cli, path, 2)
    save(single)
    quoted = 'id,p,v\r\n1,,"' + ',""\r\n' * 5000 + '"'
    write(quoted, quoted)
    assert run(cli, path, 0)["tables"][0]["retained"] == 1
    return {"sample_cells": len(sample["cells"]), "value_reference_cases": cases, "mismatches": counts,
            "longest_verified_path": 100, "rejected_oversize": [
                "path", "field_links", "cell_evidence", "relationship_evidence",
                "join_components", "row_scans", "columns", "input_cells"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="moonfriction-csv-lineage-") as tmp:
        print(json.dumps(replay(args.cli.resolve(), Path(tmp))))
