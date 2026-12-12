"""CLI evidence checks using Python csv, SQLite joins and monitor hashes."""
import csv
import hashlib
import json
import sqlite3
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "csv-evidence"


def invoke(plan, code, command="evidence", flags=()):
    run = subprocess.run(
        ["node", str(ROOT / "scripts/cli.mjs"), "csv", command, str(plan), *flags],
        cwd=ROOT, text=True, encoding="utf-8", capture_output=True,
    )
    assert run.returncode == code, (run.returncode, run.stdout[:1000], run.stderr)
    assert not (run.stdout if code == 2 else run.stderr)
    result = json.loads(run.stderr if code == 2 else run.stdout)
    assert result["complete"] == (code != 2)
    assert result["ok"] == (code == 0)
    return result


def write_plan(work, data, code=1):
    plan = work / "plan.json"
    plan.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    result = invoke(plan, code)
    return result.get("report", result)


def fixture(work):
    path = EXAMPLES / "plan.json"
    result = invoke(path, 1)
    assert result["plan_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    monitor = invoke(EXAMPLES / "monitor.json", 1, "monitor")
    old, current = monitor["timeline"]
    assert current["baseline"] == [old["delivery"]]
    for frame, side in ((old, "before"), (current, "after")):
        assert frame["input_sha256"] == [
            result["inputs"][role]["sha256"] for role in (side, "related_" + side)
        ]
    report = result["report"]
    counts = current["causes"]["facts"]
    assert [report[k] for k in ("old_rows", "new_rows", "missing", "added")] == [3, 3, 2, 2]
    assert (counts["missing"], counts["added"], counts["target_removed"]) == (2, 2, 2)
    assert report["summary"] == dict(
        authorized_rekeys=1, authorized_retirements=1, authorized_additions=0,
        unexplained=1, ambiguous=0, conflicts=0, broken_orders=2,
        redirected_to_same_identity=1, other_order_reviews=0,
    )
    rekey, retired, added = report["cases"]
    assert rekey["ticket"] == "CHANGE-12" and rekey["before"]["lines"] == [2, 3]
    assert rekey["after"]["key"] == ["north", "004"] and rekey["affected_keys"] == [["O1"]]
    assert [o["result"] for o in rekey["order_checks"]] == ["target_removed", "same_identity"]
    assert retired["ticket"] == "RETIRE-15" and retired["affected_keys"] == [["O2"]]
    assert added["status"] == "unexplained" and "before" not in added
    assert [c["priority"] for c in report["cases"]] == [1, 1, 3]
    assert invoke(EXAMPLES / "monitor.json", 1, "monitor") == monitor
    for file in EXAMPLES.glob("*.csv"):
        (work / file.name).write_bytes(file.read_bytes())
    data = json.loads(path.read_text(encoding="utf-8"))
    data["approvals"].append(dict(kind="add", before=[], after=["north", "005"],
                                  identity=["north", "P90"], ticket='ADD:"15"'))
    reviewed = write_plan(work, data)
    assert all(c["status"] == "authorized" for c in reviewed["cases"])
    assert not write_plan(work, dict(data, related=None), 2)["complete"]
    del data["related"]
    assert write_plan(work, data, 0)["impact"] is None
    weak = write_plan(work, dict(data, identity=[], approvals=[]))
    assert len(weak["cases"]) == 4 and all(
        c["reason"] == "no_independent_identity" for c in weak["cases"]
    )
    duplicated = write_plan(work, dict(data, approvals=data["approvals"] * 2))
    assert all(c["result"] == "competing_approvals" for c in duplicated["approval_checks"])
    return data


def rejects(work, data):
    ticket = data["approvals"][0]
    for plan in [
        dict(data, identity=data["keys"]), dict(data, identity=[]),
        dict(data, keys=["sku", "sku"]), dict(data, identity=["unknown"]),
        dict(data, before="../outside.csv"), dict(data, after="https://example.org/foo.csv"),
        dict(data, invalid=True), dict(data, approvals=[dict(ticket, ticket=" ")]),
        dict(data, approvals=[dict(ticket, identity=["north", 72])]),
        dict(data, approvals=[dict(ticket, after=["004"])]),
        dict(data, approvals=[dict(ticket, approved=False)]),
        dict(data, approvals=[dict(ticket, kind="replace")]),
        dict(data, related=dict(before="orders-before.csv", after="orders-after.csv",
                                keys=["tenant", "sku"], references=["tenant", "sku"])),
    ]:
        write_plan(work, plan, 2)
    path = work / "plan.json"
    path.write_text('{"approvals":[],' + json.dumps(data)[1:], encoding="utf-8")
    assert "Repeated" in invoke(path, 2)["message"]
    invoke(path, 2, flags=("--external",))
    for raw in [b"sku,tenant,product_id\n1,abc,\xff", b"sku,tenant,product_id\n1,abc",
                b"sku,tenant,product_id\n1,abc,   "]:
        (work / "bad.csv").write_bytes(raw)
        write_plan(work, dict(data, after="bad.csv"), 2)


def independent_pairs(work):
    # Test uniqueness against *all* rows on each side using window counts.
    # Include collisions with a retained row, duplicate business keys, quoted
    # newlines and distinct tuples with identical delimiter-joined forms.
    old = [("a|b", "A", "c"), ("a", "B", "b|c"), ("q", "X", "1\n2")]
    new = [("a|b", "C", "c"), ("a", "D", "b|c"), ("q", "Y", "1\n2")]
    for i in range(300):
        tenant, sku, uid = f"T{i % 3}", f"{i:04}", f"P{i:04}"
        old.append((tenant, sku, uid))
        new.append((tenant, "N" + sku, uid if i % 7 else "other" + uid))
        if i % 11 == 0:
            old.append((tenant, "K" + sku, uid))
            new.append((tenant, "K" + sku, uid))
        if i % 13 == 0:
            new.append((tenant, "N" + sku, "duplicate" + uid))
    db = sqlite3.connect(":memory:")
    for name, rows in (("prior", old), ("latest", new[::-1])):
        path = work / (name + ".csv")
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["tenant", "sku", "id"])
            writer.writerows(rows)
        db.execute(f"CREATE TABLE {name} (tenant TEXT, sku TEXT, id TEXT)")
        with path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.reader(f)
            next(reader)
            db.executemany(f"INSERT INTO {name} VALUES (?, ?, ?)", reader)
        db.execute(f"""CREATE VIEW {name}_counts AS SELECT *,
            count(*) OVER (PARTITION BY tenant,sku) AS nk,
            count(*) OVER (PARTITION BY tenant,id) AS ni FROM {name}""")
    expected = set(db.execute("""
        SELECT p.tenant, p.sku, q.sku, p.id FROM prior_counts p
        JOIN latest_counts q USING(tenant,id)
        WHERE p.nk=1 AND p.ni=1 AND q.nk=1 AND q.ni=1
        AND NOT EXISTS (SELECT 1 FROM latest t WHERE t.tenant=p.tenant AND t.sku=p.sku)
        AND NOT EXISTS (SELECT 1 FROM prior t WHERE t.tenant=q.tenant AND t.sku=q.sku)
    """))
    db.close()
    plan = dict(before="prior.csv", after="latest.csv", keys=["tenant", "sku"],
                identity=["tenant", "id"], approvals=[])
    report = write_plan(work, plan)
    actual = [(c["before"]["key"][0], c["before"]["key"][1],
               c["after"]["key"][1], c["before"]["identity"][1])
              for c in report["cases"] if c["kind"] == "rekey"]
    assert len(expected) > 200 and len(actual) == len(expected) and set(actual) == expected
    assert report["key_conflicts"] and report["identity_conflicts"]
    assert all(c["status"] != "authorized" for c in report["cases"])
    return len(expected)


def main():
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        data = fixture(work)
        rejects(work, data)
        total = independent_pairs(work)
    print(f"CSV evidence passed. SQLite verified {total} unique rekeys. Monitor hashes and approvals checked.")


if __name__ == "__main__":
    main()
