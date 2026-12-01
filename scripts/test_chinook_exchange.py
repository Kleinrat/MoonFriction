"""Verify two CSV encodings and their relationships against the Chinook SQLite catalog."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SHA256 = "bdf635be69850bd3be09c9a2dbeef7ddfb80036bd3ef3381383cd03b61e4a61a"
ESCAPED = {"doublequote": False, "escapechar": "\\"}


def export_query(connection, query, path, **dialect):
    cursor = connection.execute(query)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, **dialect)
        writer.writerow([column[0] for column in cursor.description])
        writer.writerows(cursor)


def resource(name, columns, primary, links=()):
    fields = [{"name": col, "type": "string" if col == "title" else "integer"} for col in columns]
    schema = {"fields": fields, "primaryKey": primary}
    if links:
        schema["foreignKeys"] = [{"fields": key, "reference": {"resource": table, "fields": key}}
                                 for key, table in links]
    return {"name": name, "path": name + ".csv", "schema": schema}


def locations(incoming, connection):
    # The Python reader tracks physical lines independently, even for multiline titles.
    result = {}
    with incoming.open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream, strict=True, **ESCAPED)
        next(reader)
        start = reader.line_num + 1
        reference = iter(connection.execute("SELECT track_id, title, album_id FROM incoming ORDER BY track_id"))
        for row_number, row in enumerate(reader, 1):
            original = next(reference)
            assert row == [str(cell) for cell in original], ("CSV writer round trip", original[0])
            result[int(row[0])] = (row_number, start, reader.line_num)
            start = reader.line_num + 1
        assert next(reference, None) is None
    return result


def verify_import(connection, directory, cli):
    incoming = directory / "incoming.csv"
    export_query(connection, "SELECT * FROM incoming ORDER BY track_id", incoming, quoting=csv.QUOTE_NONE, **ESCAPED)
    spans = locations(incoming, connection)
    queries = {
        "album_id": "SELECT i.track_id FROM incoming i WHERE NOT EXISTS "
                    "(SELECT 1 FROM Album a WHERE a.AlbumId = i.album_id)",
        "track_id, title": "SELECT i.track_id FROM incoming i WHERE NOT EXISTS "
                           "(SELECT 1 FROM Track t WHERE t.TrackId = i.track_id AND t.Name = i.title)",
    }
    expected = sorted((field, *spans[key]) for field, query in queries.items()
                      for (key,) in connection.execute(query))
    for command in (["validate"], ["validate-external", "--memory-mib", "1"]):
        run = subprocess.run(["node", str(cli), command[0], str(directory / "datapackage.json"),
                              *command[1:]], capture_output=True, encoding="utf-8")
        if run.returncode != int(bool(expected)):
            raise AssertionError(f"{command}: exit {run.returncode}: {run.stdout[:1200]} {run.stderr[:600]}")
        result = json.loads(run.stdout)
        assert result["ok"] == (not expected), result
        if command[0] == "validate-external":
            assert result["complete"] and result["error_count"] == len(expected), result
        counts = {r["name"]: r["rows"] for r in result["resources"]}
        assert counts == {"albums": 347, "catalog": 3503, "incoming": 3503}, counts
        actual = []
        for error in result["errors"]:
            assert (error["code"], error["resource"], error["source"]["path"]) == (
                "foreign-key", "incoming", "incoming.csv"), error
            actual.append((error["field"], error["row"], error["source"]["startLine"], error["source"]["endLine"]))
        assert sorted(actual) == expected, (actual, expected)
    return expected


def run(database, cli):
    if hashlib.sha256(database.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Expected the pinned Chinook v1.4.5 SQLite database (SHA-256 " + SHA256 + ")")
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as connection, \
            tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        export_query(connection, "SELECT AlbumId AS album_id FROM Album ORDER BY AlbumId", directory / "albums.csv")
        export_query(connection, "SELECT TrackId AS track_id, Name AS title FROM Track ORDER BY TrackId",
                     directory / "catalog.csv")
        connection.execute("CREATE TEMP TABLE incoming AS SELECT TrackId AS track_id, Name AS title, "
                           "AlbumId AS album_id FROM Track")
        incoming = resource("incoming", ["track_id", "title", "album_id"], "track_id",
                            [(["track_id", "title"], "catalog"), ("album_id", "albums")])
        incoming["dialect"] = {"delimiter": ",", "doubleQuote": False, "escapeChar": "\\"}
        descriptor = {"resources": [resource("albums", ["album_id"], "album_id"),
                                    resource("catalog", ["track_id", "title"], ["track_id", "title"]), incoming]}
        (directory / "datapackage.json").write_text(json.dumps(descriptor), encoding="utf-8")
        assert verify_import(connection, directory, cli) == []
        punctuation = {name: connection.execute("SELECT count(*) FROM Track WHERE instr(Name, ?)",
                                               (symbol,)).fetchone()[0]
                       for name, symbol in [("quote", '"'), ("backslash", "\\"), ("comma", ",")]}
        quote_id, slash_id = [connection.execute("SELECT min(TrackId) FROM Track WHERE instr(Name, ?)",
                                                (symbol,)).fetchone()[0] for symbol in ('"', "\\")]
        assert quote_id != slash_id
        # A title spelling error, plus a split physical record with a missing album.
        connection.execute("UPDATE incoming SET title=replace(title, ?, '') WHERE track_id=?", ('"', quote_id))
        connection.execute("UPDATE incoming SET title=title || char(10) || 'test', album_id=-1 WHERE track_id=?",
                           (slash_id,))
        broken = verify_import(connection, directory, cli)
        assert len(broken) == 3 and sum(start < end for _, _, start, end in broken) == 2, broken
        return {"dataset": "Chinook v1.4.5", "sqlite_sha256": SHA256, "albums": 347,
                "track_titles_checked": 3503, "original_titles_containing": punctuation,
                "clean_findings": 0, "edited_track_ids": [quote_id, slash_id],
                "mutated_findings": [dict(field=f, row=r, startLine=s, endLine=e) for f, r, s, e in broken],
                "verified_modes": ["validate", "validate-external --memory-mib 1"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    args = parser.parse_args()
    print(json.dumps(run(args.database, args.cli.resolve()), ensure_ascii=False, indent=2))
