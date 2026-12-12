"""Transactional SQLite host for MoonBit Native's DeliveryMonitor.stage_index."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "_build/native/release/build/examples/indexed-monitor/indexed-monitor.exe"
ZERO = "0" * 64
KINDS = ("row", "link", "before", "missing_key", "broken_reference", "volume_drop")


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def decode(raw):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate JSON key")
        return obj
    return json.loads(raw, object_pairs_hook=unique)


def digest(*values):
    return sha256(encode(values).encode()).hexdigest()


# SQLite v2 keeps the v1 wire format, inventory and receipt digests. A
# persistent, transactional dirty mark catches edits made through a
# different process even if that process closes the database before restart.
TABLES = {"cursor", "items", "receipts"}
TRIGGERS = {
    f"mf_{table}_{op}":
        f"CREATE TRIGGER mf_{table}_{op} AFTER {op} ON {table} "
        "WHEN (SELECT changed FROM write_guard WHERE id=1)='' "
        f"BEGIN UPDATE write_guard SET changed='{table}.{op}' WHERE id=1; END"
    for table in sorted(TABLES) for op in ("INSERT", "UPDATE", "DELETE")
}


def add_guard(db):
    # DDL must share the caller's transaction. executescript would commit it.
    db.execute("CREATE TABLE write_guard(id INTEGER PRIMARY KEY CHECK(id=1), changed TEXT NOT NULL)")
    db.execute("INSERT INTO write_guard VALUES(1,'')")
    for sql in TRIGGERS.values():
        db.execute(sql)
    db.execute("PRAGMA user_version=2")


def schema(db):
    tables = {s[0] for s in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    version, = db.execute("PRAGMA user_version").fetchone()
    if version == 1 and tables == TABLES:
        return 1
    if version == 2 and tables == TABLES | {"write_guard"}:
        definitions = dict(db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'"))
        if definitions != TRIGGERS:
            raise ValueError("Missing or changed index guard trigger")
        return 2
    raise ValueError("Unrecognized index database")


def guard_change(db):
    row = db.execute("SELECT changed FROM write_guard WHERE id=1").fetchone()
    if not row or type(row[0]) is not str:
        raise ValueError("Damaged index guard")
    return row[0]


def valid_hash(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def receipt_ok(row):
    return (len(row) == 6 and type(row[0]) is int and 0 < row[0] <= 2147483647
            and all(map(valid_hash, row[1:])) and digest(*row[:-1]) == row[-1])


def connect(path, *, create=True):
    if not create and str(path) != ":memory:":
        db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=rw", uri=True,
                             timeout=30, isolation_level=None)
    else:
        db = sqlite3.connect(path, timeout=30, isolation_level=None)
    try:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        tables = {s[0] for s in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables and create:
            db.execute("CREATE TABLE cursor(id INTEGER PRIMARY KEY CHECK(id=1), seq INTEGER, head TEXT, inventory TEXT, seal TEXT)")
            db.execute("CREATE TABLE items(kind TEXT,k TEXT,v TEXT,sha TEXT, PRIMARY KEY(kind,k)) WITHOUT ROWID")
            db.execute("CREATE INDEX reverse_link ON items(v) WHERE kind='link'")
            db.execute("CREATE TABLE receipts(seq INTEGER PRIMARY KEY, prev TEXT, input TEXT, result TEXT, state TEXT, chain TEXT)")
            db.execute("INSERT INTO cursor VALUES(1,0,'',?,?)", (ZERO, digest(0, "", ZERO)))
            add_guard(db)
        schema(db)
        db.commit()
        return db
    except BaseException:
        db.close()
        raise


def head(db):
    record = db.execute("SELECT seq,head,inventory,seal FROM cursor WHERE id=1").fetchone()
    if (not record or type(record[0]) is not int or
            not 0 <= record[0] <= 2147483647 or not isinstance(record[1], str) or
            not valid_hash(record[2]) or digest(*record[:3]) != record[3]):
        raise ValueError("Damaged index header")
    n, body, inventory, seal = record
    tail = db.execute("SELECT * FROM receipts ORDER BY seq DESC LIMIT 1").fetchone()
    if (n == 0 and tail) or (n and (not tail or not receipt_ok(tail) or tail[0] != n or tail[4] != seal)):
        raise ValueError("Receipt does not match current state")
    return n, body, int(inventory, 16), tail[-1] if tail else ZERO


def checked(kind, k, v, stamp):
    if kind not in KINDS or not all(isinstance(c, str) for c in (k, v, stamp)) or digest(kind, k, v) != stamp:
        raise ValueError("Damaged index record: " + str(kind))
    return json.loads(v)


def lookup(db, kind, key):
    rec = db.execute("SELECT v,sha FROM items WHERE kind=? AND k=?", (kind, key)).fetchone()
    return checked(kind, key, *rec) if rec else None


def validate(batch):
    if not isinstance(batch, dict) or set(batch) != {"period", "revision", "puts", "deletes", "links", "unlinks"}:
        raise ValueError("Expected period, revision, puts, deletes, links and unlinks")
    for field in ("period", "revision"):
        if type(batch[field]) is not int or not 0 <= batch[field] <= 2147483647:
            raise ValueError("Invalid " + field)
    def fields(values):
        if not isinstance(values, list) or any(type(c) is not str for c in values):
            raise ValueError("Expected array of strings")
    if any(not isinstance(batch[k], list) for k in ("puts", "links", "deletes", "unlinks")):
        raise ValueError("Changes must be arrays")
    for row in batch["puts"]:
        if not isinstance(row, dict) or set(row) != {"key", "group", "values"}:
            raise ValueError("Expected key, group and values")
        for v in row.values():
            fields(v)
    for k in batch["deletes"] + batch["unlinks"]:
        fields(k)
    for link in batch["links"]:
        if not isinstance(link, list) or len(link) != 2:
            raise ValueError("Expected child and target")
        fields(link[0])
        fields(link[1])


def volume_keys(db, body):
    """Intersect the retained window with prior volume findings, including [].

    The primary key starts with kind. Probe at most 1025 keys, never the full
    occurrence history. Dense histories still query by complete window.
    """
    rows = db.execute("SELECT k FROM items WHERE kind='volume_drop' LIMIT 1025").fetchall()
    if not rows:
        return set()
    candidates = None
    if len(rows) <= 1024:
        candidates = {}
        for key, in rows:
            if not isinstance(key, str):
                raise ValueError("Invalid volume occurrence key")
            parts = json.loads(key)
            if (not isinstance(parts, list) or not all(isinstance(c, str) for c in parts)
                    or encode(parts) != key):
                raise ValueError("Invalid volume occurrence key")
            candidates[tuple(parts)] = key
        if candidates.keys() == {()}:
            return {"[]"}
    found = {"[]"}

    def visit(obj):
        # v1 partition objects are the only {group,count} pairs in the head.
        # Consume each object before the enclosing array can retain its fields.
        if "count" in obj and "group" in obj:
            group = obj["group"]
            if not isinstance(group, list) or not all(isinstance(c, str) for c in group):
                raise ValueError("Invalid partition in delivery head")
            if candidates is None:
                found.add(encode(group))
            elif (key := candidates.get(tuple(group))) is not None:
                found.add(key)
        return None

    # Only the samples before the final active list contain partitions.
    # Quotes inside a JSON string are escaped. Keep a full parse fallback
    # for the noncanonical heads that the Native verifier will reject.
    text = json.loads(body)[0]
    active = text.find(',"active":[')
    if active != -1:
        text = text[:active] + "}"
    json.loads(text, object_hook=visit)
    return found


def project(db, batch):
    """Read one consistent page. Keep all queries inside the same snapshot."""
    own = not db.in_transaction
    if own:
        db.execute("BEGIN")
    try:
        verify_snapshot(db)
        return _project(db, batch, head(db))
    finally:
        if own:
            db.rollback()


def _project(db, batch, snapshot):
    validate(batch)
    n, body, inventory, prev = snapshot
    page = dict(sequence=n, head=body, rows=[], links=[], originals=[], seen=[])
    if not n:
        return page, inventory, prev
    keys = {encode(r["key"]) for r in batch["puts"]} | {encode(k) for k in batch["deletes"]}
    targets = keys | {encode(pair[1]) for pair in batch["links"]}
    children = {encode(pair[0]) for pair in batch["links"]} | {encode(c) for c in batch["unlinks"]}
    deletes = {encode(k) for k in batch["deletes"]}
    reverse = []
    # Read reverse links only for keys whose existence can change.
    for k in sorted(targets):
        row = lookup(db, "row", k)
        if row is not None:
            page["rows"].append(row)
        if k in keys and (row is None or k in deletes):
            reverse.append(k)
    for k in sorted(keys):
        value = lookup(db, "before", k)
        if value is not None:
            page["originals"].append([json.loads(k), value])
        missing = lookup(db, "missing_key", k)
        if missing is not None:
            page["seen"].append(["missing_key", json.loads(k), missing])
    # A parent may be referenced by many children. Let SQLite join each
    # reverse-index range with prior occurrences in one statement. A child
    # has one stored parent, so only explicit edits can overlap a range.
    broken = []
    for parent in reverse:
        for child, stamp, prior, raw, checksum in db.execute("""
            SELECT l.k,l.sha,h.k,h.v,h.sha FROM items AS l
            LEFT JOIN items AS h ON h.kind='broken_reference' AND h.k=l.k
            WHERE l.kind='link' AND l.v=? ORDER BY l.k
        """, (parent,)):
            children.discard(child)
            page["links"].append([json.loads(child), checked("link", child, parent, stamp)])
            if prior is not None:
                point = checked("broken_reference", child, raw, checksum)
                broken.append(["broken_reference", json.loads(child), point])
    for k in sorted(children):
        target = lookup(db, "link", k)
        if target is not None:
            page["links"].append([json.loads(k), target])
        point = lookup(db, "broken_reference", k)
        if point is not None:
            broken.append(["broken_reference", json.loads(k), point])
    # Preserve v1 projection order across multiple ranges and explicit keys.
    if len(reverse) > 1 or (reverse and children):
        page["links"].sort(key=lambda pair: encode(pair[0]))
        broken.sort(key=lambda issue: encode(issue[1]))
    page["seen"].extend(broken)
    for k in sorted(volume_keys(db, body)):
        point = lookup(db, "volume_drop", k)
        if point is not None:
            page["seen"].append(["volume_drop", json.loads(k), point])
    return page, inventory, prev


def evaluate(page, batch):
    # Public callers retain ownership of the projection and may reuse it.
    return _evaluate(page.copy(), batch)


def _evaluate(page, batch):
    sequence = page["sequence"]
    request = encode(dict(page=page, batch=batch)).encode()
    # Own this projection. Release it before receiving a potentially large
    # patch so the input and result object trees do not coexist.
    page.clear()
    proc = subprocess.run([str(EXE), "--stdin"], input=request, capture_output=True, check=True, timeout=180)
    del request
    payload = proc.stdout.decode("utf-8")
    del proc
    patch = json.loads(payload)
    if "error" in patch:
        raise ValueError(patch["error"])
    if patch["sequence"] != sequence + 1:
        raise ValueError("Unexpected sequence")
    return patch


def _install(db, batch, patch, inventory, prev, keep):
    def write(kind, key, value):
        nonlocal inventory
        k = encode(key)
        old = db.execute("SELECT v,sha FROM items WHERE kind=? AND k=?", (kind,k)).fetchone()
        if old:
            checked(kind,k,*old)
            inventory ^= int(old[1], 16)
        if value is None:
            db.execute("DELETE FROM items WHERE kind=? AND k=?", (kind,k))
        else:
            v = encode(value)
            stamp = digest(kind,k,v)
            inventory ^= int(stamp,16)
            db.execute("INSERT OR REPLACE INTO items VALUES(?,?,?,?)", (kind,k,v,stamp))
    if patch["reset_originals"]:
        for record in db.execute("SELECT * FROM items WHERE kind='before'"):
            checked(*record)
            inventory ^= int(record[-1],16)
        db.execute("DELETE FROM items WHERE kind='before'")
    for k,v in patch["originals"]:
        write("before", k, v)
    for row in batch["puts"]:
        write("row", row["key"], row)
    for k in batch["deletes"]:
        write("row", k, None)
    for k,v in batch["links"]:
        write("link", k, v)
    for k in batch["unlinks"]:
        write("link", k, None)
    for kind,k,point in patch["seen"]:
        write(kind,k,point)
    # _install owns the patch. Only the report, header and sequence are
    # still needed when computing receipts for a wide cascade.
    del patch["seen"], patch["originals"]
    n = patch["sequence"]
    info = (n, patch["head"], f"{inventory:064x}")
    seal = digest(*info)
    updated = db.execute("UPDATE cursor SET seq=?,head=?,inventory=?,seal=? WHERE id=1 AND seq=?", (*info,seal,n-1))
    if updated.rowcount != 1:
        raise ValueError("Stale writer")
    receipt = (n, prev, digest(batch), digest(patch["report"]), seal)
    db.execute("INSERT INTO receipts VALUES(?,?,?,?,?,?)", (*receipt, digest(*receipt)))
    db.execute("DELETE FROM receipts WHERE seq<=?", (n-keep,))


def apply(db, batches, *, expected=None, keep=32, expected_receipt=None, verify=False):
    if not isinstance(batches, list) or not batches or type(keep) is not int or not 1 <= keep <= 2147483647:
        raise ValueError("Nonempty batch list and receipt count in 1..2147483647 required")
    if expected is not None and (type(expected) is not int or not 0 <= expected <= 2147483647):
        raise ValueError("Invalid expected sequence")
    if type(verify) is not bool:
        raise ValueError("Expected a boolean verification flag")
    if expected_receipt is not None and not valid_hash(expected_receipt):
        raise ValueError("Expected a lowercase SHA-256 receipt")
    reports, reads = [], []
    db.execute("BEGIN IMMEDIATE")
    try:
        version = verify_snapshot(db, full=verify)
        snapshot = head(db)
        if expected is not None and snapshot[0] != expected:
            raise ValueError("Stale writer")
        if expected_receipt is not None and snapshot[3] != expected_receipt:
            raise ValueError("Unexpected receipt: database does not match the saved checkpoint")
        for batch in batches:
            page, inventory, prev = _project(db, batch, snapshot)
            del snapshot
            reads.append({k:len(page[k]) for k in ("rows","links","originals","seen")})
            patch = _evaluate(page, batch)
            _install(db, batch, patch, inventory, prev, keep)
            reports.append(patch["report"])
            del patch
            snapshot = head(db)
        n, chain = snapshot[0], snapshot[3]
        if version == 2:
            db.execute("UPDATE write_guard SET changed='' WHERE id=1")
        db.commit()
        return dict(sequence=n, receipt=chain, reads=reads, reports=reports)
    except BaseException:
        db.rollback()
        raise


def _audit_snapshot(db, version):
    n, _, expected, chain = head(db)
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity error")
    total = 0
    counts = {k:0 for k in KINDS}
    for record in db.execute("SELECT * FROM items"):
        checked(*record)
        counts[record[0]] += 1
        total ^= int(record[-1], 16)
    if total != expected:
        raise ValueError("Index inventory mismatch")
    last, count = None, 0
    for rec in db.execute("SELECT * FROM receipts ORDER BY seq"):
        if not receipt_ok(rec) or (last and (last[0]+1 != rec[0] or last[-1] != rec[1])):
            raise ValueError("Damaged receipt chain")
        last, count = rec, count+1
    if version == 2 and (change := guard_change(db)):
        raise ValueError("Unaccounted index change: " + change)
    return dict(sequence=n, receipt=chain, indexed=counts, retained=count)


def verify_snapshot(db, *, full=False):
    # BEGIN IMMEDIATE is held until the writer commits or rolls back. A
    # separate --audit invocation would allow another write in between.
    version = schema(db)
    if full or version == 1 or guard_change(db):
        _audit_snapshot(db, version)
    return version


def audit(db):
    db.execute("BEGIN")
    try:
        return _audit_snapshot(db, schema(db))
    finally:
        db.rollback()


def upgrade_guard(db):
    """Opt in to v2 only after a full v1 audit. Preserve the receipt chain."""
    db.execute("BEGIN IMMEDIATE")
    try:
        version = schema(db)
        result = _audit_snapshot(db, version)
        if version == 1:
            add_guard(db)
            if schema(db) != 2 or guard_change(db):
                raise ValueError("Guard installation failed")
        db.commit()
        return dict(result, storage_version=2, upgraded=version == 1)
    except BaseException:
        db.rollback()
        raise


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("database", type=Path)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--apply", type=Path, help="one change set or a nonempty JSON array")
    g.add_argument("--audit", action="store_true")
    g.add_argument("--compact", action="store_true", help="audit and reclaim SQLite free pages")
    g.add_argument("--upgrade-guard", action="store_true", help="audit and upgrade an existing SQLite v1 store")
    p.add_argument("--expected", type=int)
    p.add_argument("--expected-receipt", help="require this exact receipt before applying")
    p.add_argument("--verify-before", action="store_true", help="audit under the same write lock as --apply")
    p.add_argument("--keep", type=int, default=32, help="recent audit receipts to retain")
    args = p.parse_args()
    if not args.apply and (args.expected is not None or args.expected_receipt is not None or args.verify_before):
        p.error("--expected, --expected-receipt and --verify-before require --apply")
    try:
        create = bool(args.apply) and args.expected in (None, 0) and args.expected_receipt in (None, ZERO)
        if not create and not args.database.is_file():
            raise ValueError("Missing index database")
        with closing(connect(args.database, create=create)) as db:
            if args.apply:
                obj = decode(args.apply.read_bytes())
                output = apply(db, obj if isinstance(obj, list) else [obj], expected=args.expected,
                               keep=args.keep, expected_receipt=args.expected_receipt, verify=args.verify_before)
            elif args.upgrade_guard:
                output = upgrade_guard(db)
            else:
                output = audit(db)
                if args.compact:
                    db.execute("VACUUM")
                    if audit(db) != output:
                        raise ValueError("Database changed during compaction")
        sys.stdout.buffer.write((encode(output) + "\n").encode("utf-8"))
        sys.stdout.buffer.flush()
    except RecursionError:
        print(f"{args.database}: JSON nesting too deep", file=sys.stderr)
        return 2
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as e:
        print(f"{args.database}: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
