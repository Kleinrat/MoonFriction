"""Transactional SQLite host for MoonBit Native's DeliveryMonitor.stage_index."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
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


def connect(path, *, create=True):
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
            db.execute("PRAGMA user_version=1")
        elif tables != {"cursor", "items", "receipts"} or db.execute("PRAGMA user_version").fetchone() != (1,):
            raise ValueError("Unrecognized index database")
        db.commit()
        return db
    except BaseException:
        db.close()
        raise


def head(db):
    record = db.execute("SELECT seq,head,inventory,seal FROM cursor WHERE id=1").fetchone()
    if not record or digest(*record[:3]) != record[3]:
        raise ValueError("Damaged index header")
    n, body, inventory, seal = record
    tail = db.execute("SELECT * FROM receipts ORDER BY seq DESC LIMIT 1").fetchone()
    if (n == 0 and tail) or (n and (not tail or tail[0] != n or tail[4] != seal or digest(*tail[:-1]) != tail[-1])):
        raise ValueError("Receipt does not match current state")
    return n, body, int(inventory, 16), tail[-1] if tail else ZERO


def checked(kind, k, v, stamp):
    if kind not in KINDS or digest(kind, k, v) != stamp:
        raise ValueError("Damaged index record: " + kind)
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


def project(db, batch):
    validate(batch)
    n, body, inventory, prev = head(db)
    page = dict(sequence=n, head=body, rows=[], links=[], originals=[], seen=[])
    if not n:
        return page, inventory, prev
    meta = json.loads(json.loads(body)[0])
    keys = {encode(r["key"]) for r in batch["puts"]} | {encode(k) for k in batch["deletes"]}
    targets = keys | {encode(pair[1]) for pair in batch["links"]}
    children = {encode(pair[0]) for pair in batch["links"]} | {encode(c) for c in batch["unlinks"]}
    deletes = {encode(k) for k in batch["deletes"]}
    # Read reverse links only for keys whose existence can change.
    for k in sorted(targets):
        row = lookup(db, "row", k)
        if row is not None:
            page["rows"].append(row)
        if k in keys and (row is None or k in deletes):
            children.update(c for c, in db.execute("SELECT k FROM items WHERE kind='link' AND v=?", (k,)))
    for k in sorted(keys):
        value = lookup(db, "before", k)
        if value is not None:
            page["originals"].append([json.loads(k), value])
    for k in sorted(children):
        target = lookup(db, "link", k)
        if target is not None:
            page["links"].append([json.loads(k), target])
    # Only groups present in the window can cause drops, including the total.
    groups = {encode([])}
    for sample in [meta["sample"]] + [pair[1] for pair in meta["history"]]:
        groups.update(encode(p["group"]) for p in sample["partitions"])
    for kind, ids in (("missing_key", keys), ("broken_reference", children), ("volume_drop", groups)):
        for k in sorted(ids):
            point = lookup(db, kind, k)
            if point is not None:
                page["seen"].append([kind, json.loads(k), point])
    return page, inventory, prev


def evaluate(page, batch):
    request = encode(dict(page=page, batch=batch)).encode()
    proc = subprocess.run([str(EXE), "--stdin"], input=request, capture_output=True, check=True, timeout=180)
    patch = json.loads(proc.stdout)
    if "error" in patch:
        raise ValueError(patch["error"])
    if patch["sequence"] != page["sequence"] + 1:
        raise ValueError("Unexpected sequence")
    return patch


def install(db, batch, patch, inventory, prev, keep):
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
    n = patch["sequence"]
    info = (n, patch["head"], f"{inventory:064x}")
    seal = digest(*info)
    updated = db.execute("UPDATE cursor SET seq=?,head=?,inventory=?,seal=? WHERE id=1 AND seq=?", (*info,seal,n-1))
    if updated.rowcount != 1:
        raise ValueError("Stale writer")
    receipt = (n, prev, digest(batch), digest(patch["report"]), seal)
    db.execute("INSERT INTO receipts VALUES(?,?,?,?,?,?)", (*receipt, digest(*receipt)))
    db.execute("DELETE FROM receipts WHERE seq<=?", (n-keep,))


def apply(db, batches, *, expected=None, keep=32):
    if not isinstance(batches, list) or not batches or keep < 1:
        raise ValueError("Nonempty batch list and positive receipt count required")
    reports, reads = [], []
    db.execute("BEGIN IMMEDIATE")
    try:
        if expected is not None and head(db)[0] != expected:
            raise ValueError("Stale writer")
        for batch in batches:
            page, inventory, prev = project(db, batch)
            patch = evaluate(page, batch)
            install(db, batch, patch, inventory, prev, keep)
            reports.append(patch["report"])
            reads.append({k:len(page[k]) for k in ("rows","links","originals","seen")})
        n, _, _, chain = head(db)
        db.commit()
        return dict(sequence=n, receipt=chain, reads=reads, reports=reports)
    except BaseException:
        db.rollback()
        raise


def audit(db):
    db.execute("BEGIN")
    try:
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
            if digest(*rec[:-1]) != rec[-1] or (last and (last[0]+1 != rec[0] or last[-1] != rec[1])):
                raise ValueError("Damaged receipt chain")
            last, count = rec, count+1
        return dict(sequence=n, receipt=chain, indexed=counts, retained=count)
    finally:
        db.rollback()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("database", type=Path)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--apply", type=Path, help="one change set or a nonempty JSON array")
    g.add_argument("--audit", action="store_true")
    g.add_argument("--compact", action="store_true", help="audit and reclaim SQLite free pages")
    p.add_argument("--expected", type=int)
    p.add_argument("--keep", type=int, default=32, help="recent audit receipts to retain")
    args = p.parse_args()
    try:
        if not args.apply and not args.database.is_file():
            raise ValueError("Missing index database")
        with closing(connect(args.database, create=bool(args.apply))) as db:
            if args.apply:
                obj = decode(args.apply.read_bytes())
                output = apply(db, obj if isinstance(obj,list) else [obj], expected=args.expected, keep=args.keep)
            else:
                output = audit(db)
                if args.compact:
                    db.execute("VACUUM")
                    if audit(db) != output:
                        raise ValueError("Database changed during compaction")
        print(encode(output))
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as e:
        print(f"{args.database}: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
