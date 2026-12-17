"""Retrospective, time-separated replay. A reversion is not a confirmed data error."""
import argparse
from contextlib import closing
import csv
import gzip
import io
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import public_watch as watch
from public_watch import check, sha

HERE = watch.ROOT / "examples/holdout"
CASE = HERE / "hohhot"
RULE = "357e2bab7494d3a41948033c6e10aebc6b149c42b93423dc2597b74d85b0379e"
SOURCES = "8394f3502e296ad760b472ebafe16c2442b0dd31955c512797aec0460c764669"
PAIRS = "57ccdd510b5732666ca1dc08be6b645e09cf9f427bbc0c98b1265a26aad8ed57"


def locked(data, digest):
    check(sha(data) == digest, "holdout input checksum mismatch")
    return json.loads(data)


def decisions(pair, fields):
    """No history or future data is supplied to the trigger."""
    for row in pair["removed"]:
        yield dict(id=row["key"][0], field=None, previous=None, alert=True)
    for row in pair["changed"]:
        for cell in row["fields"]:
            field, old, new = (cell[k] for k in ("field", "before", "after"))
            if field in fields:
                yield dict(id=row["key"][0], field=field, previous=old,
                           alert=field == "ident" or (old != "" and new == ""))


def reverts(event, future):
    key, field, old = event["id"], event["field"], event["previous"]
    for pair in future:
        for item in pair["added"]:
            if item["key"] == [key] and (field is None or item["values"][field] == old):
                return True
        for row in pair["changed"]:
            if row["key"] == [key] and any(c["field"] == field and c["after"] == old for c in row["fields"]):
                return True
    return False


def score(pairs, rule, db=None):
    horizon = rule["horizon"]
    frozen = [list(decisions(pair, rule["fields"])) for pair in pairs]
    digest = sha(json.dumps(frozen, sort_keys=True, separators=(",", ":")).encode())
    counts = dict(tp=0, fp=0, fn=0, tn=0, pending=0, pending_alerts=0)
    for i, events in enumerate(frozen):
        future = pairs[i + 1:i + 1 + horizon]
        for event in events:
            alert = event["alert"]
            if len(future) < horizon:
                counts["pending"] += 1
                counts["pending_alerts"] += int(alert)
                continue
            hit = reverts(event, future)
            if db is not None:
                # Independently read actual later rows, without consulting the delta log.
                key, field = event["id"], event["field"]
                rows = [db.execute(f"SELECT cells FROM t{j} WHERE id=?", (key,)).fetchone()
                        for j in range(i + 2, i + horizon + 2)]
                observed = any(row and (field is None or
                               json.loads(row[0])[watch.COLUMNS.index(field)] == event["previous"]) for row in rows)
                check(hit == observed, f"wrong outcome for {key}/{field} at pair {i}")
            counts[("t" if alert == hit else "f") + ("p" if alert else "n")] += 1
    return dict(decisions_sha256=digest, **counts)


def raw(cache, download, source, name):
    filename = source["commit"] + "-" + name + ".csv"
    path = cache / filename
    if not path.exists():
        check(download, "cache missing " + filename + " (use --download to fetch)")
        url = f"https://raw.githubusercontent.com/{watch.REPO}/{source['commit']}/{name}.csv"
        data = watch.fetch(url, watch.LIMIT)
        check(sha(data) == source[name], "download checksum mismatch for " + filename)
        path.write_bytes(data)
    check(sha(path.read_bytes()) == source[name], "cache checksum mismatch for " + filename)
    return path


def excerpt(path, label, table):
    expected = CASE / f"{label}-{table}.csv"
    key, columns = ("id", "id ident type iata_code icao_code name") if table == "airports" else (
        "airport_ref", "id airport_ref airport_ident closed")
    buf = io.StringIO(newline="")
    out = csv.writer(buf, lineterminator="\n")
    out.writerow([*columns.split(), "source_line"])
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        for row in reader:
            if row[key] in ("27189", "525766"):
                out.writerow([*(row[c] for c in columns.split()), reader.line_num])
    check(buf.getvalue().encode() == expected.read_bytes(), "excerpt differs: " + expected.name)


def reproduce(cache, download, sources, pairs, db, work):
    cache.mkdir(parents=True, exist_ok=True)
    for i, source in enumerate(sources):
        path = raw(cache, download, source, "airports")
        n, _ = watch.load(db, i, path)
        if i in (9, 10):
            label = "before" if i == 9 else "after"
            excerpt(path, label, "airports")
            excerpt(raw(cache, download, source, "runways"), label, "runways")
        if i:
            actual = watch.cli(work, f"pair-{i}.json", "diff", prev, path, "--key", "id")["report"]
            watch.verify(actual, watch.oracle(db, i - 1, i), last, n)
            check(actual == pairs[i - 1], f"frozen replay mismatch at pair {i}")
        prev, last = path, n


def trace(work, db):
    result = watch.cli(work, "lineage.json", "lineage", CASE / "plan.json")
    check(result["ok"], "lineage failed")
    report = result["report"]
    for phase in ("before", "after"):
        for table in ("airports", "runways"):
            with (CASE / f"{phase}-{table}.csv").open(newline="", encoding="utf-8") as src:
                rows = csv.DictReader(src)
                keys = ("id", "type", "ident") if table == "airports" else ("id", "closed", "airport_ref", "airport_ident")
                db.execute(f"CREATE TABLE {phase}_{table}(" + ",".join(keys) + ", PRIMARY KEY(id))")
                db.executemany(f"INSERT INTO {phase}_{table} VALUES (" + ",".join("?" for _ in keys) + ")",
                               (tuple(r[k] for k in keys) for r in rows))
    expected = db.execute("""
        SELECT a.id, a.type, b.type, r.id, r.closed, s.closed
        FROM before_airports a JOIN after_airports b USING(id)
        JOIN before_runways r ON a.id=r.airport_ref
        JOIN after_runways s ON r.id=s.id AND b.id=s.airport_ref
        WHERE a.type<>b.type
        AND a.ident=r.airport_ident AND b.ident=s.airport_ident
    """).fetchall()
    def cell(index, table, field):
        item = report["cells"][index]
        check(item["record"]["table"] == table and item["field"] == field, "unexpected cell")
        return item["record"]["key"][0], item["before"], item["after"]
    actual = []
    for root in report["roots"]:
        if not root["affected"]:
            continue
        parent = cell(root["cell"], "airports", "type")
        for edge in root["affected"]:
            check(edge["kind"] == "potential_downstream" and edge["hops"] == 1, "unsupported inference")
            actual.append(parent + cell(edge["target"], "runways", "closed"))
    check(sorted(actual) == sorted(expected) and len(actual) == 4 and
          report["mappings"][0]["stable_links"] == 4 and not report["mappings"][0]["mismatches"],
          "lineage/SQLite disagreement")
    return dict(reachable=len(actual), changed=sorted(r[3] for r in actual if r[4] != r[5]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, help="rerun raw snapshot comparisons and SQL checks")
    parser.add_argument("--download", action="store_true", help="fetch missing pinned CSVs into --cache")
    args = parser.parse_args()
    if args.download and not args.cache:
        parser.error("--download requires --cache DIR")
    rule = locked((HERE / "rule.json").read_bytes(), RULE)
    sources = locked((HERE / "sources.json").read_bytes(), SOURCES)
    pairs = locked(gzip.decompress((HERE / "pairs.json.gz").read_bytes()), PAIRS)
    with TemporaryDirectory() as name, closing(sqlite3.connect(str(Path(name) / "oracle.db"))) as db:
        if args.cache:
            reproduce(args.cache, args.download, sources, pairs, db, Path(name))
        metrics = score(pairs, rule, db if args.cache else None)
        print(json.dumps(dict(mode="raw+sqlite" if args.cache else "frozen-pairs",
                              pairs=len(pairs), rule_sha256=RULE, reversion_proxy=metrics,
                              runway_trace=trace(Path(name), db)), indent=2))


if __name__ == "__main__":
    main()
