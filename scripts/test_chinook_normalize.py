"""Import normalized Chinook CSV with the stock sqlite3 shell and check every cell in SQL."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile

from test_chinook_exchange import ESCAPED, ROOT, SHA256, export_query


TRACKS = """
    SELECT TrackId AS track_id, Name AS title, AlbumId AS album_id
    FROM Track ORDER BY TrackId
"""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare_import(directory, csv_name, source):
    # A predeclared TEXT destination prevents shell-version-specific type inference.
    # The exact same CSV reader options apply to both the raw and portable files.
    header = ["track_id", "title", "album_id"]
    with (directory / csv_name).open(encoding="utf-8", newline="") as stream:
        assert next(csv.reader(stream)) == header
    imported = directory / (csv_name + ".sqlite")
    process = subprocess.run(
        ["sqlite3", "-batch", str(imported)],
        input=(".bail on\nCREATE TABLE tracks(track_id TEXT, title TEXT, album_id TEXT);\n"
               f".import --csv --skip 1 {csv_name} tracks\n"),
        cwd=directory, text=True, encoding="utf-8", capture_output=True,
    )
    if process.returncode:
        raise AssertionError(f"sqlite3 .import {csv_name}: {process.stderr[:500]}")
    with sqlite3.connect(imported.as_uri() + "?mode=ro", uri=True) as connection:
        connection.execute("ATTACH DATABASE ? AS chinook", (source.as_uri() + "?mode=ro",))
        connection.execute("""
            CREATE TEMP VIEW expected AS
            SELECT ROW_NUMBER() OVER (ORDER BY TrackId) AS n, CAST(TrackId AS TEXT) AS track_id,
                   Name AS title, CAST(AlbumId AS TEXT) AS album_id
            FROM chinook.Track
        """)
        witness = connection.execute("""
            SELECT e.track_id, e.title, e.album_id, t.title, t.album_id
            FROM expected e JOIN tracks t ON t.rowid = e.n WHERE e.track_id = '56'
        """).fetchone()
        assert witness[:3] == ("56", "Love, Hate, Love", "7")
        count = connection.execute("SELECT count(*) FROM tracks").fetchone()[0]
        missing = connection.execute("""
            SELECT count(*) FROM expected e LEFT JOIN tracks t ON t.rowid = e.n WHERE t.rowid IS NULL
        """).fetchone()[0]
        added = connection.execute("""
            SELECT count(*) FROM tracks t LEFT JOIN expected e ON e.n = t.rowid WHERE e.n IS NULL
        """).fetchone()[0]
        diff = connection.execute("""
            SELECT sum(t.track_id IS NOT e.track_id), sum(t.title IS NOT e.title),
                   sum(t.album_id IS NOT e.album_id),
                   sum(t.track_id IS NOT e.track_id OR t.title IS NOT e.title OR t.album_id IS NOT e.album_id)
            FROM expected e JOIN tracks t ON t.rowid = e.n
        """).fetchone()
    return {
        "rows_imported": count, "missing_rows": missing, "extra_rows": added,
        "changed_rows": diff[3], "changed_cells": dict(zip(header, diff[:3])),
        "track_56": {"title": witness[3], "album_id": witness[4]},
    }, bool(process.stderr.strip())


def run(database, cli):
    source = database.resolve()
    if digest(source) != SHA256:
        raise ValueError("Expected Chinook v1.4.5 SQLite with SHA-256 " + SHA256)
    with tempfile.TemporaryDirectory(prefix="chinook-normalize-") as work:
        directory = Path(work)
        raw = directory / "backslash.csv"
        canonical = directory / "canonical.csv"
        again = directory / "again.csv"
        dialect = directory / "dialect.json"
        dialect.write_text(json.dumps({"escapeChar": "\\", "doubleQuote": False}), encoding="utf-8")
        with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as connection:
            tracks = connection.execute("SELECT count(*) FROM Track").fetchone()[0]
            assert tracks == 3503
            export_query(connection, TRACKS, raw, quoting=csv.QUOTE_NONE, **ESCAPED)
            with raw.open(encoding="utf-8", newline="") as stream:
                reader = csv.reader(stream, strict=True, **ESCAPED)
                assert next(reader) == ["track_id", "title", "album_id"]
                for row in connection.execute(TRACKS):
                    assert next(reader) == [str(value) for value in row], row[0]
                assert next(reader, None) is None

        before, warned_before = compare_import(directory, raw.name, source)
        assert before["changed_cells"]["title"] > 0 and before["track_56"]["title"] != "Love, Hate, Love", before
        normalize = ["node", str(cli), "csv", "normalize"]
        subprocess.run(normalize + [raw, canonical, "--dialect", dialect], check=True,
                       stdout=subprocess.PIPE)
        after, warned_after = compare_import(directory, canonical.name, source)
        assert after["rows_imported"] == tracks and not warned_after, after
        assert (after["missing_rows"], after["extra_rows"], after["changed_rows"]) == (0, 0, 0), after
        subprocess.run(normalize + [canonical, again], check=True, stdout=subprocess.PIPE)
        assert canonical.read_bytes() == again.read_bytes(), "normalized CSV must be idempotent"
        return {
            "report_version": 1, "dataset": "Chinook v1.4.5", "dataset_sha256": SHA256,
            "input_csv_sha256": digest(raw), "normalized_csv_sha256": digest(canonical),
            "reference_rows": tracks, "reference_columns": ["track_id", "title", "album_id"],
            "sql_text_cells_compared": tracks * 3, "consumer": "sqlite3 CLI .import --csv",
            "before_normalization": before, "after_normalization": after,
            "sqlite_import_emitted_diagnostics": {"before": warned_before, "after": warned_after},
            "second_pass_identical": True,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    arguments = parser.parse_args()
    print(json.dumps(run(arguments.database, arguments.cli.resolve()), ensure_ascii=False, indent=2))
