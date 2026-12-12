"""Run the MoonBit monitor in fresh processes against a SQLite append log.

The reference implementation deliberately rescans complete tables. The host
only publishes reports after the entire staged request commits successfully.
"""
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from statistics import median
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ("native", "js", "wasm-gc")


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def digest(value):
    return sha256(encode(value).encode()).hexdigest()


def batch(period, revision=0, puts=(), deletes=(), links=(), unlinks=()):
    return dict(period=period, revision=revision, puts=puts, deletes=deletes,
                links=links, unlinks=unlinks)


def deliveries():
    def key(i):
        return ["site|" + str(i % 3), f"{i:04d}"]

    def row(i, version=0, relocated=False):
        group = ["东" if i % 2 else "西", "new" if relocated else str(i % 5)]
        return dict(key=key(i), group=group, values=[str(version), 'A,"B"\nC'])

    def child(i, j=0):
        return [f"order-{i}", str(j)]

    yield batch(1, puts=[row(i) for i in range(96)],
                links=[[child(i, j), key(i)] for i in range(96) for j in (0, 1)])
    yield batch(2, puts=[row(0), row(1, 1)])
    yield batch(3, puts=[row(4, relocated=True)], deletes=[key(7)],
                links=[[child(4), key(999)]])
    # Removing a broken child leaves its alert unverified, even after parent repair.
    yield batch(3, 1, puts=[row(4)], unlinks=[child(7)])
    yield batch(4, puts=[row(7)], links=[[child(4), key(4)]])
    yield batch(4, 1, links=[[child(7), key(7)]])
    yield batch(5, deletes=[key(7)])
    yield batch(5, 1, puts=[row(7)])
    # Entire group vanishes. A new key in another group offsets one missing row.
    absent = list(range(0, 96, 10))
    yield batch(6, deletes=[key(i) for i in absent], puts=[row(100)])
    yield batch(7)
    yield batch(8, puts=[row(i) for i in absent], deletes=[key(100)])
    for day in range(9, 49):
        i = (day * 17) % 96
        if day % 4 == 0:
            yield batch(day, deletes=[key(i)], links=[[child(i), key(i + 1)]])
            yield batch(day, 1, puts=[row(i, day)], links=[[child(i), key(i)]])
        elif day % 4 == 1:
            yield batch(day, puts=[row(i, day, True)])
            yield batch(day, 1, puts=[row(i, day)])
        else:
            yield batch(day, puts=[row(i, day), row(100 + day)])


def volume_review(history, counts):
    result = dict(ready=len(history) >= 2, history_size=len(history), drops=[])
    if result["ready"]:
        for group in sorted(set(counts).union(*(h for _, h in history))):
            past = [h.get(group, 0) for _, h in history]
            center = median(past)
            mad = median(abs(n - center) for n in past)
            observed = counts.get(group, 0)
            drop = center - observed
            score = dict(group=list(group), observed=observed, median=center, mad=mad,
                         drop=drop, alert=drop >= 1 and drop > 3 * mad)
            if not group:
                result["total"] = score
            elif score["alert"]:
                result["drops"].append(score)
    return result


def incidents(db, volume, active, seen, point):
    # Use full anti-joins against the latest accepted snapshot and current parents.
    issues = {}
    for key, group in db.execute("""
        SELECT k, g FROM accepted WHERE k NOT IN (SELECT k FROM parents)
    """):
        issues["missing_key", tuple(json.loads(key))] = dict(group=json.loads(group))
    for child, target in db.execute("""
        SELECT child, target FROM refs LEFT JOIN parents ON target=k WHERE k IS NULL
    """):
        issues["broken_reference", tuple(json.loads(child))] = dict(target=json.loads(target))
    children = {tuple(json.loads(c)) for c, in db.execute("SELECT child FROM refs")}
    for identity, old in active.items():
        if identity[0] == "broken_reference" and identity[1] not in children:
            issues[identity] = dict(target=old["target"], transition="unverified")
    for score in volume["drops"] + ([volume["total"]] if volume["ready"] else []):
        if score["alert"]:
            issues["volume_drop", tuple(score["group"])] = dict(group=score["group"], volume=score)

    events = []
    current = {}
    for identity in sorted(issues.keys() | active.keys()):
        kind, key = identity
        if identity not in issues:
            events.append(dict(active[identity], transition="resolved", previous=seen[identity]))
            continue
        transition = "ongoing" if identity in active else "recurring" if identity in seen else "opened"
        event = dict(kind=kind, transition=transition, group=[], target=[],
                     key=[] if kind == "volume_drop" else list(key),
                     first_seen=active.get(identity, {}).get("first_seen", point))
        event.update(issues[identity])
        if identity in seen:
            event["previous"] = seen[identity]
        current[identity] = event
        seen[identity] = point
        events.append(event)
    transitions = {e["transition"] for e in events}
    if "recurring" in transitions:
        status = "recurring"
    elif current:
        status = "partial_recovery" if "resolved" in transitions else "alert"
    elif events:
        status = "recovered"
    else:
        status = "normal" if volume["ready"] else "warming_up"
    return current, events, status


def oracle(db, batches):
    db.executescript("""
        CREATE TABLE parents(k TEXT PRIMARY KEY, g TEXT, payload TEXT);
        CREATE TABLE refs(child TEXT PRIMARY KEY, target TEXT);
        CREATE TABLE accepted(k TEXT PRIMARY KEY, g TEXT);
    """)
    history, active, seen, reports = [], {}, {}, []
    for b in batches:
        if reports and not active and b["period"] != point["period"]:
            history = (history + [(point, counts)])[-3:]
            db.execute("DELETE FROM accepted")
            db.execute("INSERT INTO accepted SELECT k, g FROM parents")
        point = dict(period=b["period"], revision=b["revision"])

        def snapshot():
            return {k: (g, v) for k, g, v in db.execute("SELECT * FROM parents")}

        before = snapshot()
        db.executemany("INSERT OR REPLACE INTO parents VALUES (?,?,?)",
                       ((encode(r["key"]), encode(r["group"]), encode(r["values"])) for r in b["puts"]))
        db.executemany("DELETE FROM parents WHERE k=?", ((encode(k),) for k in b["deletes"]))
        after = snapshot()
        changed = before.keys() ^ after.keys()
        retained = before.keys() & after.keys()
        checked = {c for c, k in db.execute("SELECT * FROM refs") if k in changed}
        for c, k in b["links"]:
            db.execute("INSERT OR REPLACE INTO refs VALUES (?,?)", (encode(c), encode(k)))
            checked.add(encode(c))
        for c in b["unlinks"]:
            db.execute("DELETE FROM refs WHERE child=?", (encode(c),))
            checked.add(encode(c))
        counts = {tuple(json.loads(g)): n for g, n in db.execute(
            "SELECT g, count(*) FROM parents GROUP BY g")}
        parts = [dict(group=list(g), count=n) for g, n in sorted(counts.items())]
        counts[()] = len(after)
        volume = volume_review(history, counts)
        active, evidence, status = incidents(db, volume, active, seen, point)
        reports.append(dict(
            point, status=status, baseline=[p for p, _ in history], volume=volume,
            sample=dict(total=len(after), partitions=parts),
            added=len(after.keys() - before.keys()), removed=len(before.keys() - after.keys()),
            updated=sum(before[k] != after[k] for k in retained),
            moved=sum(before[k][0] != after[k][0] for k in retained),
            checked_rows=len(b["puts"]) + len(b["deletes"]), checked_links=len(checked),
            open_count=len(active), evidence=evidence))
    return reports


class StaleWriter(Exception):
    pass


class Rejected(Exception):
    pass


def snapshot(path):
    with closing(sqlite3.connect(path)) as db:
        rows = db.execute("SELECT sequence, frame FROM log ORDER BY sequence").fetchall()
    if any(n != i for i, (n, _) in enumerate(rows)):
        raise Rejected("sequence gap")
    return [frame for _, frame in rows]


def stage(path, target, batches):
    frames = snapshot(path)
    request = encode(dict(frames=frames, batches=batches))
    if len(request.encode()) >= 120000:
        raise ValueError("Use a smaller fixture for an argv transport")
    result = subprocess.run(
        ["moon", "run", "examples/monitor-store", "--target", target, "--", request],
        cwd=ROOT, capture_output=True, encoding="utf-8", timeout=120)
    if result.returncode:
        raise RuntimeError(result.stderr[-1500:])
    reply = json.loads(result.stdout)
    if set(reply) == {"error"}:
        raise Rejected(reply["error"])
    if (set(reply) != {"expected", "append", "reports"} or reply["expected"] != len(frames)
            or len(reply["append"]) != len(batches) or len(reply["reports"]) != len(batches)):
        raise ValueError("Incomplete monitor reply")
    return reply


def commit(path, staged):
    # Lock before comparing the prefix. SQLite rolls back every insert on exception.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        expected = staged["expected"]
        if db.execute("SELECT count(*) FROM log").fetchone()[0] != expected:
            raise StaleWriter()
        db.executemany("INSERT INTO log(sequence, frame) VALUES (?,?)",
                       enumerate(staged["append"], expected))
    return staged["reports"]


def sql(path, statement, args=()):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(statement, args)


def unchanged(path, operation, failure, reason):
    original = snapshot(path)
    try:
        operation()
    except failure as error:
        assert str(error) == reason, str(error)
    else:
        raise AssertionError(f"Expected {failure.__name__}")
    assert snapshot(path) == original


def exercise(path, target, batches, expected):
    sql(path, "CREATE TABLE log(sequence INTEGER PRIMARY KEY, frame TEXT NOT NULL)")
    # Two independent processes stage different writes against the same prefix.
    stale = stage(path, target, [batch(1)])
    actual = commit(path, stage(path, target, batches[:2]))
    unchanged(path, lambda: commit(path, stale), StaleWriter, "")

    def deliver(changes):
        return commit(path, stage(path, target, changes))

    # The second delta fails validation after the first one was staged.
    unchanged(path, lambda: deliver([batches[2], batch(3, 2)]), Rejected,
              "Expected consecutive revision")
    unchanged(path, lambda: deliver([batches[2], batch(4, deletes=[["missing", "00"]])]),
              Rejected, "Unknown primary row")

    # Force an actual SQLite failure during insert #2 of a multi-frame request.
    sql(path, """CREATE TRIGGER fault BEFORE INSERT ON log WHEN NEW.sequence = 3
                 BEGIN SELECT RAISE(ABORT, 'injected write failure'); END""")
    unchanged(path, lambda: deliver(batches[2:4]), sqlite3.IntegrityError, "injected write failure")
    sql(path, "DROP TRIGGER fault")

    for end in (3, 5, 9, 25, len(batches)):
        actual.extend(deliver(batches[len(actual):end]))
    assert len(actual) == len(expected)
    for i, (report, reference) in enumerate(zip(actual, expected)):
        if report != reference:
            diff = {k: (report.get(k), reference.get(k)) for k in report.keys() | reference.keys()
                    if report.get(k) != reference.get(k)}
            raise AssertionError((target, i, diff))
    frames = snapshot(path)
    assert len(frames) == len(batches)
    assert deliver([]) == [] and snapshot(path) == frames

    # Damage only a disposable copy. Even a syntactically valid edit must fail replay.
    damaged = path.with_suffix(".damaged")
    with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(damaged)) as dest:
        source.backup(dest)
    altered = frames[2].replace('"period":3', '"period":8', 1)
    assert altered != frames[2]
    for text, reason in [(altered, "Inconsistent delivery frame 2"), ("{", "Malformed delivery frame 2")]:
        sql(damaged, "UPDATE log SET frame=? WHERE sequence=2", (text,))
        unchanged(damaged, lambda: commit(damaged, stage(damaged, target, [batch(49)])),
                  Rejected, reason)
    return frames


def main():
    batches = list(deliveries())
    with closing(sqlite3.connect(":memory:")) as db:
        expected = oracle(db, batches)
    with tempfile.TemporaryDirectory() as directory:
        logs = [exercise(Path(directory) / target, target, batches, expected) for target in TARGETS]
    assert logs[0] == logs[1] == logs[2]
    statuses = Counter(r["status"] for r in expected)
    transitions = Counter(e["transition"] for r in expected for e in r["evidence"])
    assert set(statuses) == {"warming_up", "normal", "alert", "recurring", "partial_recovery", "recovered"}
    assert set(transitions) == {"opened", "ongoing", "resolved", "recurring", "unverified"}
    print(encode(dict(
        targets=TARGETS, batches=len(batches), reports_checked=len(batches) * len(TARGETS),
        revisions=sum(b["revision"] > 0 for b in batches), statuses=statuses,
        transitions=transitions, frames_sha256=digest(logs[0]), reports_sha256=digest(expected),
        checks=["stale_writer", "invalid_revision", "unknown_row", "transaction_rollback",
                "process_restart", "altered_frame", "malformed_frame"])))


if __name__ == "__main__":
    main()
