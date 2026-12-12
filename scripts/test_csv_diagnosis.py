"""Check the shipped CSV diagnosis CLI against Python csv and independent SQLite joins.

Uses only the Python 3.9+ standard library; no downloads, fixtures outside this
checkout, MoonBit imports, or calls to the diff/impact/counts implementations.
"""
import argparse
import csv
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def packed(parts):
    # An unambiguous TEXT representation: neither numeric coercion nor joining
    # with separators is safe for arbitrary composite text keys.
    return json.dumps(parts, ensure_ascii=False, separators=(",", ":"))


def unpack(value):
    return json.loads(value)


def order(parts):
    return tuple(part.encode("utf-16-be") for part in parts)


def ordered(rows):
    return sorted(rows, key=lambda row: order(row["key"]))


def load(db, name, file, key, value):
    db.execute(f"""CREATE TABLE {name}(
        k TEXT NOT NULL, v TEXT NOT NULL, k_valid INTEGER, v_valid INTEGER,
        lo INTEGER, hi INTEGER)""")
    records = []
    with file.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader)
        ki, vi = ([header.index(col) for col in cols] for cols in (key, value))
        start = reader.line_num + 1
        for row in reader:
            k, v = ([row[i] for i in indexes] for indexes in (ki, vi))
            records.append((packed(k), packed(v), all(k), all(v), start, reader.line_num))
            start = reader.line_num + 1
    db.executemany(f"INSERT INTO {name} VALUES (?,?,?,?,?,?)", records)


def align(db, prefix):
    # Retain every row for counts and physical spans, but only pair keys that
    # are complete and occur at most once on either side.
    for side in (0, 1):
        db.execute(f"""CREATE VIEW {prefix}{side}s AS
            SELECT k, k_valid, count(*) AS n, min(lo) AS lo, min(hi) AS hi
            FROM {prefix}{side} GROUP BY k, k_valid""")
    db.execute(f"""CREATE VIEW {prefix}_identities AS
        WITH keys AS (SELECT k FROM {prefix}0 UNION SELECT k FROM {prefix}1)
        SELECT keys.k, coalesce(a.k_valid,b.k_valid) AS valid,
               coalesce(a.n,0) AS n0, coalesce(b.n,0) AS n1
        FROM keys LEFT JOIN {prefix}0s a USING(k) LEFT JOIN {prefix}1s b USING(k)""")
    db.execute(f"""CREATE VIEW {prefix}_pairs AS
        SELECT i.k, a.v AS v0, b.v AS v1,
               a.v_valid AS valid0, b.v_valid AS valid1,
               a.lo AS lo0, a.hi AS hi0, b.lo AS lo1, b.hi AS hi1
        FROM {prefix}_identities i
        LEFT JOIN {prefix}0 a USING(k) LEFT JOIN {prefix}1 b USING(k)
        WHERE i.valid AND i.n0<=1 AND i.n1<=1""")
    result = []
    for row in db.execute(f"SELECT * FROM {prefix}_identities WHERE NOT valid OR n0>1 OR n1>1"):
        spans = [db.execute(f"SELECT lo,hi FROM {prefix}{side} WHERE k=? ORDER BY lo",
                            (row["k"],)).fetchall() for side in (0, 1)]
        result.append({"key": unpack(row["k"]),
                       "reason": "duplicate_key" if row["valid"] else "empty_key",
                       "old_lines": [list(s) for s in spans[0]],
                       "new_lines": [list(s) for s in spans[1]]})
    return ordered(result)


def count_report(db, groups, loss, percent):
    db.execute("""CREATE VIEW group_stats AS
        WITH a AS (SELECT v, count(*) AS n FROM p0 GROUP BY v),
             b AS (SELECT v, count(*) AS n FROM p1 GROUP BY v),
             groups AS (SELECT v FROM a UNION SELECT v FROM b)
        SELECT groups.v, coalesce(a.n,0) AS p, coalesce(b.n,0) AS c
        FROM groups LEFT JOIN a USING(v) LEFT JOIN b USING(v)""")
    changes = [
        {"key": unpack(key), "old_count": p, "new_count": c, "delta": c-p,
         "kind": kind, "alert": bool(alert)}
        for key, p, c, kind, alert in db.execute("""
            SELECT v,p,c,CASE WHEN p=0 THEN 'added' WHEN c=0 THEN 'disappeared'
                    WHEN c>p THEN 'increased' ELSE 'decreased' END,
                   p-c >= ? AND 100*(p-c) >= ?*p
            FROM group_stats WHERE p<>c""", (loss, percent))
    ]
    return {"group_by": groups, "min_loss": loss, "min_percent": percent,
            "old_rows": db.execute("SELECT count(*) FROM p0").fetchone()[0],
            "new_rows": db.execute("SELECT count(*) FROM p1").fetchone()[0],
            "old_groups": db.execute("SELECT count(*) FROM group_stats WHERE p>0").fetchone()[0],
            "new_groups": db.execute("SELECT count(*) FROM group_stats WHERE c>0").fetchone()[0],
            "unchanged_groups": db.execute("SELECT count(*) FROM group_stats WHERE p=c").fetchone()[0],
            "alert_count": sum(change["alert"] for change in changes), "changes": ordered(changes)}


def balance_report(db):
    # Attribute each raw physical row independently in SQL, including every
    # duplicate/empty identity. No net-count subtraction stands in for a cause.
    fields = ("missing", "added", "moved_out", "moved_in", "conflict_old", "conflict_new")
    sums = ", ".join(f"sum(CASE WHEN kind='{field}' THEN 1 ELSE 0 END)" for field in fields)
    rows = db.execute(f"""
        WITH events AS (
            SELECT r.v, CASE WHEN NOT i.valid OR i.n0>1 OR i.n1>1 THEN 'conflict_old'
                    WHEN i.n1=0 THEN 'missing' WHEN pair.v0<>pair.v1 THEN 'moved_out' END AS kind
            FROM p0 r JOIN p_identities i USING(k) LEFT JOIN p_pairs pair USING(k)
            UNION ALL
            SELECT r.v, CASE WHEN NOT i.valid OR i.n0>1 OR i.n1>1 THEN 'conflict_new'
                    WHEN i.n0=0 THEN 'added' WHEN pair.v0<>pair.v1 THEN 'moved_in' END AS kind
            FROM p1 r JOIN p_identities i USING(k) LEFT JOIN p_pairs pair USING(k)
        )
        SELECT events.v, p, c, {sums}
        FROM events JOIN group_stats USING(v) WHERE kind IS NOT NULL GROUP BY events.v, p, c""")
    balances = []
    for key, p, c, missing, added, out, incoming, conflict_old, conflict_new in rows:
        assert c == p-missing+added-out+incoming-conflict_old+conflict_new
        balances.append({"group": unpack(key), "old_count": p, "new_count": c,
                         "missing": missing, "added": added, "moved_out": out, "moved_in": incoming,
                         "conflict_old": conflict_old, "conflict_new": conflict_new})
    return sorted(balances, key=lambda row: order(row["group"]))


def reference_report(db, parent_conflicts, child_conflicts):
    # Resolve each selected child reference by a group of real parent records.
    # A parent span is meaningful only for a uniquely matched reference.
    rows = db.execute("""
        SELECT pairs.*, a.n AS n0, b.n AS n1, previous.n AS previous_n,
               a.lo AS pl0, a.hi AS ph0, b.lo AS pl1, b.hi AS ph1
        FROM c_pairs pairs
        LEFT JOIN p0s a ON a.k=pairs.v0
        LEFT JOIN p1s b ON b.k=pairs.v1
        LEFT JOIN p0s previous ON previous.k=pairs.v1""")
    findings = []
    for r in rows:
        def status(side):
            if r[f"v{side}"] is None:
                return "absent"
            if not r[f"valid{side}"]:
                return "empty"
            n = r[f"n{side}"] or 0
            return "missing" if n == 0 else "matched" if n == 1 else "ambiguous"

        before, after = status(0), status(1)
        same = r["v0"] == r["v1"]
        problem = {"missing", "ambiguous", "empty"}
        if after == "ambiguous":
            reason = "ambiguous_target"
        elif after == "empty":
            reason = "empty_reference"
        elif after == "matched" and before in problem:
            reason = "restored"
        elif after == "absent" and before in problem:
            reason = "source_removed"
        elif after == "missing":
            if same and before == "missing":
                reason = "already_missing"
            elif before == "ambiguous" or (r["previous_n"] or 0) > 1:
                reason = "ambiguous_target"
            elif before == "absent":
                reason = "source_added"
            elif same and before == "matched":
                reason = "target_removed"
            else:
                reason = "reference_changed"
        else:
            continue
        finding = {"key": unpack(r["k"]), "reason": reason, "old_status": before,
                   "new_status": after,
                   "old_parent_lines": [[r["pl0"], r["ph0"]]] if before == "matched" else [],
                   "new_parent_lines": [[r["pl1"], r["ph1"]]] if after == "matched" else []}
        for side, label in ((0, "old"), (1, "new")):
            if r[f"v{side}"] is not None:
                finding[f"{label}_reference"] = unpack(r[f"v{side}"])
                finding[f"{label}_child_lines"] = [r[f"lo{side}"], r[f"hi{side}"]]
        findings.append(finding)
    return {"findings": ordered(findings), "child_conflicts": child_conflicts,
            "parent_conflicts": parent_conflicts}


def expected_report(files, keys, groups, child_keys, refs, loss, percent):
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        load(db, "p0", files[0], keys, groups)
        load(db, "p1", files[1], keys, groups)
        counts = count_report(db, groups, loss, percent)
        conflicts = align(db, "p")
        balances = balance_report(db)
        impact = None
        affected = {}
        if child_keys:
            load(db, "c0", files[2], child_keys, refs)
            load(db, "c1", files[3], child_keys, refs)
            child_conflicts = align(db, "c")
            impact = reference_report(db, conflicts, child_conflicts)
            # Independent anti-join for causal attribution: same child, same
            # nonempty reference, exactly one historical parent, no current parent.
            for k, ref in db.execute("""
                SELECT c.k,c.v0 FROM c_pairs c JOIN p0s p ON p.k=c.v0 AND p.n=1
                LEFT JOIN p1s q ON q.k=c.v1
                WHERE c.valid0 AND c.v0=c.v1 AND q.k IS NULL"""):
                affected.setdefault(ref, []).append(unpack(k))
            actual_causes = {(packed(r["old_reference"]), packed(r["key"]))
                             for r in impact["findings"] if r["reason"] == "target_removed"}
            assert actual_causes == {(ref, packed(k)) for ref, ks in affected.items() for k in ks}
        missing = [
            {"key": unpack(k), "group": unpack(v), "old_lines": [lo, hi],
             "reason": reason, "affected_keys": sorted(affected.get(k, []), key=order)}
            for k, v, lo, hi, reason in db.execute("""
                SELECT k,v0,lo0,hi0,CASE WHEN c=0 THEN 'group_disappeared'
                    WHEN c<p THEN 'group_decreased' ELSE 'count_offset' END
                FROM p_pairs JOIN group_stats ON group_stats.v=p_pairs.v0
                WHERE v1 IS NULL""")]
        added = [{"key": unpack(k), "group": unpack(v), "new_lines": [lo, hi]}
                 for k, v, lo, hi in db.execute("SELECT k,v1,lo1,hi1 FROM p_pairs WHERE v0 IS NULL")]
        moved = [{"key": unpack(k), "old_group": unpack(v0), "new_group": unpack(v1),
                  "old_lines": [lo0, hi0], "new_lines": [lo1, hi1]}
                 for k, v0, v1, lo0, hi0, lo1, hi1 in db.execute("""
                    SELECT k,v0,v1,lo0,hi0,lo1,hi1 FROM p_pairs WHERE v0<>v1""")]
    return {"key_columns": keys, "counts": counts, "balances": balances, "missing": ordered(missing),
            "added": ordered(added), "moved": ordered(moved), "conflicts": conflicts,
            "impact": impact, "child_key_columns": child_keys, "reference_columns": refs}


def arguments(files, keys, groups, child_keys=(), refs=(), loss=1, percent=0):
    args = [*map(str, files)]
    for flag, columns in (("--key", keys), ("--group", groups),
                          ("--child-key", child_keys), ("--ref", refs)):
        for column in columns:
            args.extend([flag, column])
    if loss != 1:
        args.extend(["--min-drop", str(loss)])
    if percent != 0:
        args.extend(["--min-drop-percent", str(percent)])
    return args


def invoke(cli, args, status):
    result = subprocess.run(["node", str(cli), "csv", "diagnose", *args],
                            capture_output=True, encoding="utf-8", timeout=30)
    assert result.returncode == status, (result.returncode, status, result.stdout[:2000], result.stderr)
    if status == 2:
        assert not result.stdout, result.stdout
        payload = json.loads(result.stderr)
        assert payload["complete"] is False and payload["ok"] is False
        assert "report" not in payload, payload
        return payload
    assert not result.stderr, result.stderr
    payload = json.loads(result.stdout)
    assert payload["complete"] is True and payload["ok"] == (status == 0)
    return payload["report"]


def check(cli, files, keys, groups, child_keys=(), refs=(), loss=1, percent=0):
    keys, groups, child_keys, refs = map(list, (keys, groups, child_keys, refs))
    expected = expected_report(files, keys, groups, child_keys, refs, loss, percent)
    impact = expected["impact"] or {}
    problems = any(r["new_status"] in {"missing", "ambiguous"}
                   for r in impact.get("findings", []))
    status = int(bool(expected["missing"] or expected["conflicts"] or
                      expected["counts"]["alert_count"] or impact.get("child_conflicts") or problems))
    actual = invoke(cli, arguments(files, keys, groups, child_keys, refs, loss, percent), status)
    # Compare values, not merely lengths or a summary derived from the CLI.
    # The output must also include exact physical line spans, independently read.
    for field, value in expected.items():
        assert field in actual and actual[field] == value, (field, actual.get(field), value)
    return actual


def write(file, header, rows, reverse_columns=False):
    with file.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header[::-1] if reverse_columns else header)
        for row in rows:
            writer.writerow(row[::-1] if reverse_columns else row)


def store(cli):
    folder = ROOT / "examples/store-counts"
    files = [folder / name for name in ("before.csv", "after.csv", "before-orders.csv", "after-orders.csv")]
    keys, groups = ["流水号"], ["商品", "门店"]
    report = check(cli, files, keys, groups, ["订单号"], ["流水号"])
    assert [(r["key"], r["affected_keys"]) for r in report["missing"]] == [
        (["B02"], [["A"]]), (["B03"], [])]
    assert report["counts"]["old_rows"] == report["counts"]["new_rows"] == 6
    assert {r["key"][0]: r["reason"] for r in report["impact"]["findings"]} == {
        "A": "target_removed", "B": "reference_changed", "C": "already_missing", "D": "source_added"}
    # Thresholds should suppress count alerts, never hide known missing identities.
    inclusive = check(cli, files[:2], keys, groups, loss=2, percent=66)
    quiet = check(cli, files[:2], keys, groups, loss=2, percent=67)
    assert inclusive["counts"]["alert_count"] == 1
    assert quiet["counts"]["alert_count"] == 0 and len(quiet["missing"]) == 2 and quiet["impact"] is None
    return report


def composite(cli, work):
    keys, groups = ["租户", "编号"], ["商品", "门店"]
    header = [*keys, *groups, "备注"]
    old = [
        ["甲", "001", "001", "北店", "缺失\n两行"],
        ["甲", "1", "001", "北店", "前导零不是数字"],
        ["乙", "001", "001", "北店", "另一租户"],
        ["甲", "MOVE", "002", "西店", "移组"],
        ["甲", "R", "003", "东店", "等量被替换"],
        ["甲", "G", "004", "独店", "整组消失"],
        ["甲", "DUP", "005", "北店", "历史唯一"],
        ["甲", "OLD-DUP", "005", "北店", "重复1"],
        ["甲", "OLD-DUP", "005", "南店", "重复2\n两行"],
        ["甲", "", "005", "北店", "空键不是身份"],
        ["甲:a", "b", "x,y", "z", "分隔符碰撞反例"],
        ["甲", "a:b", "x", "y,z", "分隔符碰撞反例"],
        ["甲", "VALID", "006", "南店", "保留"],
        ["甲", "OFFSET", "007", "南店", "数量增长也存在缺失"],
        ["甲", "LOST-DUP", "008", "东店", "旧重复，不能关联"],
        ["甲", "LOST-DUP", "008", "西店", "旧重复，不能关联"],
    ]
    new = [
        ["甲", "MOVE", "004", "南店", "已移组"],
        ["甲", "DUP", "005", "北店", "本期重复1"],
        ["甲", "DUP", "005", "东店", "本期重复2\n两行"],
        old[1], old[2], ["甲", "NEW", "003", "东店", "替换"],
        old[7], old[9], old[10], old[11], old[12],
        ["甲", "OFFSET-1", "007", "南店", "新增1"],
        ["甲", "OFFSET-2", "007", "南店", "新增2"],
    ]
    child_keys, refs = ["订单号", "子单"], ["归属", "主号"]
    child_header = [*child_keys, *refs, "说明"]
    before_orders = [
        ["A", "01", "甲", "001", "同一缺失目标"],
        ["A", "1", "甲", "001", "又一关联"],
        ["B", "1", "甲", "1", "后改引用"],
        ["C", "1", "甲", "不存在", "以前也缺失"],
        ["E", "1", "甲", "G", "订单消失，不应算影响"],
        ["F", "1", "甲", "R", "数量持平的缺失"],
        ["H", "1", "甲", "找不到", "修复"],
        ["L", "1", "甲", "DUP", "当前歧义"],
        ["N", "1", "甲", "OLD-DUP", "唯一化"],
        ["P", "1", "甲", "001", "子键重复，不应配对"],
        ["", "1", "甲", "001", "子键为空"],
        ["M", "1", "甲", "MOVE", "移组不是缺失"],
        ["O", "1", "乙", "001", "另一租户不受影响"],
        ["Q", "1", "甲", "LOST-DUP", "旧歧义并非已确认缺失"],
    ]
    after_orders = [
        ["D", "1", "甲", "001", "新增即悬挂"],
        ["B", "1", "甲", "001", "修改引用造成悬挂"],
        ["A", "1", "甲", "001", "一条关联\n跨物理行"],
        before_orders[0], before_orders[3], before_orders[5],
        ["H", "1", "甲", "1", "已修复"], before_orders[7], before_orders[8],
        before_orders[9], before_orders[9], before_orders[10], before_orders[11], before_orders[12], before_orders[13],
        ["J", "1", "甲", "", "部分外键为空"],
    ]
    files = [work / f"{name}.csv" for name in ("p0", "p1", "c0", "c1")]
    for file, cols, rows, swap in zip(files, [header, header, child_header, child_header],
                                     [old, new, before_orders, after_orders], [False, True, False, True]):
        write(file, cols, rows, swap)
    report = check(cli, files, keys, groups, child_keys, refs)
    missing = {tuple(r["key"]): r for r in report["missing"]}
    assert {key: r["reason"] for key, r in missing.items()} == {
        ("甲", "001"): "group_decreased", ("甲", "G"): "group_disappeared", ("甲", "R"): "count_offset",
        ("甲", "OFFSET"): "count_offset"}
    assert missing[("甲", "001")]["old_lines"] == [2, 3]
    assert missing[("甲", "001")]["affected_keys"] == [["A", "01"], ["A", "1"]]
    assert missing[("甲", "R")]["affected_keys"] == [["F", "1"]]
    assert missing[("甲", "G")]["affected_keys"] == []
    assert [r["key"] for r in report["moved"]] == [["甲", "MOVE"]]
    assert len(report["conflicts"]) == 4 and len(report["impact"]["child_conflicts"]) == 2
    assert report["counts"]["old_rows"] == len(old) and report["counts"]["new_rows"] == len(new)
    return report


def controls(cli, work):
    keys, groups, child_keys, refs = ["ID", "副键"], ["商品", "地区"], ["订单"], ["ID", "副键"]
    header = [*keys, *groups, "备注"]
    rows = [["001", "甲", "1", "A", "原文\n两行"], ["1", "甲", "1", "B", "旧"]]
    files = [work / f"control{i}.csv" for i in range(4)]
    write(files[0], header, rows)
    write(files[1], header, [rows[1][:-1] + ["新文字"], rows[0]], True)
    child_header = [*child_keys, *refs]
    orders = [["A", "001", "甲"], ["B", "1", "甲"]]
    write(files[2], child_header, orders)
    write(files[3], child_header, orders[::-1], True)
    clean = check(cli, files, keys, groups, child_keys, refs)
    assert not any(clean[k] for k in ("missing", "added", "moved", "conflicts"))
    assert clean["counts"]["changes"] == [] and clean["impact"]["findings"] == []
    # Two opposite moves preserve counts. Their valid references must stay valid.
    moved = [[*rows[0][:3], "B", "新"], [*rows[1][:3], "A", "旧"]]
    write(files[1], header, moved, True)
    swap = check(cli, files, keys, groups, child_keys, refs)
    assert len(swap["moved"]) == 2 and swap["counts"]["changes"] == []
    assert all(b["moved_in"] == b["moved_out"] == 1 for b in swap["balances"]) and len(swap["balances"]) == 2
    # With no missing identity, increasing counts alone is not an alarm.
    write(files[1], header, rows + [["002", "甲", "1", "A", "新增"]])
    growth = check(cli, files[:2], keys, groups)
    assert len(growth["added"]) == 1 and not growth["missing"]
    # A move can trigger a group-count alert without any missing identity.
    write(files[1], header, [moved[0], rows[1]])
    move_alert = check(cli, files, keys, groups, child_keys, refs)
    assert len(move_alert["moved"]) == 1 and not move_alert["missing"]
    assert move_alert["counts"]["alert_count"] == 1
    # Isolate downstream exit statuses from counts and parent identity errors.
    write(files[1], header, rows)
    write(files[3], child_header, [orders[0], ["B", "missing", "甲"]])
    dangling = check(cli, files, keys, groups, child_keys, refs)
    assert len(dangling["impact"]["findings"]) == 1 and not dangling["missing"]
    assert dangling["impact"]["findings"][0]["reason"] == "reference_changed"
    write(files[3], child_header, [orders[0], orders[1], orders[1]])
    child_conflict = check(cli, files, keys, groups, child_keys, refs)
    assert len(child_conflict["impact"]["child_conflicts"]) == 1 and not child_conflict["conflicts"]
    write(files[2], child_header, [["A", "missing", "甲"], orders[1]])
    write(files[3], child_header, [orders[0], ["B", "", "甲"]])
    repaired = check(cli, files, keys, groups, child_keys, refs)
    assert [r["reason"] for r in repaired["impact"]["findings"]] == ["restored", "empty_reference"]
    # Empty data with a valid header is distinct from a malformed snapshot.
    write(files[1], header, [])
    vanished = check(cli, files[:2], keys, groups)
    assert all(r["reason"] == "group_disappeared" for r in vanished["missing"])
    assert vanished["counts"]["new_rows"] == 0
    invalid = [
        arguments(files[:2], ["unknown"], groups),
        arguments(files[:2], keys, groups, loss=0),
        arguments(files, keys, groups, child_keys, refs[:1]),
        arguments(files[:3], keys, groups),
        arguments(files[:2], keys, ["unknown"]),
        arguments(files[:2], keys, groups, percent=101),
    ]
    for args in invalid:
        invoke(cli, args, 2)
    return {"reorder_and_non_key_edit": clean, "equal_count_moves": swap,
            "growth_only": growth, "move_alert_without_loss_of_identity": move_alert,
            "child_dangling_only": dangling, "child_conflict_only": child_conflict,
            "restored_and_optional_reference": repaired, "header_only_current": vanished,
            "invalid_input_cases": len(invalid)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        result = {"oracle": "Python csv + SQLite", "store": store(args.cli),
                  "composite": composite(args.cli, work), "controls": controls(args.cli, work)}
        print(json.dumps(result, ensure_ascii=False, indent=2))
