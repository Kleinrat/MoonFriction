"""Watch three published OurAirports snapshots and independently verify MoonFriction's CSV diffs."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
from http.client import IncompleteRead
import io
import json
import os
from pathlib import Path
import re
import sqlite3
from statistics import median
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/public-watch"
REPO = "davidmegginson/ourairports-data"
COMMITS = f"https://api.github.com/repos/{REPO}/commits?sha=main&path=airports.csv&per_page=10"
LIMIT = 16 * 1024 * 1024
PINNED = json.loads((EXAMPLE / "sources.json").read_bytes())
COLUMNS = ("id ident type name latitude_deg longitude_deg elevation_ft continent iso_country "
           "iso_region municipality scheduled_service icao_code iata_code gps_code local_code "
           "home_link wikipedia_link keywords").split()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path, value):
    path.write_bytes((json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode())


class _ChunkLines:
    """Let http.client decode chunks, but require CRLF even on the final trailer line."""

    def __init__(self, stream):
        self.stream = stream

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def readline(self, *args):
        line = self.stream.readline(*args)
        # HTTPResponse otherwise accepts EOF immediately after the zero chunk.
        if not line.endswith(b"\r\n"):
            raise IncompleteRead(b"")
        return line


def response_length(response, url):
    check(response.status == 200 and "Content-Range" not in response.headers,
          f"expected a full HTTP 200 response for {url}")
    lengths = response.headers.get_all("Content-Length", [])
    encodings = response.headers.get_all("Transfer-Encoding", [])
    if encodings:
        check(not lengths and len(encodings) == 1 and encodings[0].lower() == "chunked" and response.chunked,
              f"ambiguous or unsupported transfer encoding for {url}")
        response.fp = _ChunkLines(response.fp)
        return None
    # With only EOF delimiting the body, a cut at a CSV row boundary looks valid.
    check(len(lengths) == 1 and re.fullmatch(r"[0-9]+", lengths[0].strip()),
          f"missing or ambiguous Content-Length for {url}")
    return int(lengths[0])


def fetch(url, limit, *, api_token=None):
    request = Request(url, headers={"User-Agent": "MoonFriction-Public-Watch"})
    if url == COMMITS and api_token:
        # Only authenticate the fixed GitHub API URL, never a redirect or CSV host.
        request.add_unredirected_header("Authorization", f"Bearer {api_token}")
    for attempt in range(3):
        delay = 2 ** attempt
        try:
            with urlopen(request, timeout=90) as response:
                size = response_length(response, url)
                check(size is None or size <= limit, f"oversized response for {url}")
                data = response.read(limit + 1)
                check(len(data) <= limit, f"oversized response for {url}")
                if not data or (size is not None and len(data) != size):
                    # A bounded read can end early without raising IncompleteRead.
                    # Discard the partial content and retry the same revision.
                    if attempt == 2:
                        raise ValueError(f"incomplete response for {url}: got {len(data)}, expected {size}")
                    raise IncompleteRead(data)
                return data
        except HTTPError as error:
            # Respect a short retry window. Never turn a quota failure into a
            # successful observation or silently use old snapshots.
            with error:
                if attempt == 2:
                    raise
                if error.code in (403, 429):
                    retry = error.headers.get("Retry-After", "")
                    reset = error.headers.get("X-RateLimit-Reset", "")
                    if retry.isdigit():
                        delay = max(1, int(retry))
                    elif error.headers.get("X-RateLimit-Remaining") == "0" and reset.isdigit():
                        delay = max(1, int(reset) - int(time.time()) + 1)
                    else:
                        raise
                    if delay > 60:
                        raise
                elif error.code not in (408, 500, 502, 503, 504):
                    raise
        except (URLError, TimeoutError, ConnectionError, IncompleteRead):
            if attempt == 2:
                raise
        time.sleep(delay)


def timestamp(value):
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def latest(commits, now):
    # Pick the last update on each distinct UTC publication date, never invent missing days.
    by_day = {}
    for item in commits:
        utc = item["commit"]["committer"]["date"]
        instant = timestamp(utc)
        check(instant <= now, "upstream timestamp in the future")
        day = instant.date()
        if day not in by_day or utc > by_day[day]["utc"]:
            by_day[day] = dict(utc=utc, commit=item["sha"])
    check(len(by_day) >= 3, "need three distinct publication dates")
    sources = [by_day[day] for day in sorted(by_day)[-3:]]
    check(now - timestamp(sources[-1]["utc"]) <= timedelta(days=3), "no update in 72 hours")
    return sources


def prepare(sources, work, cache, mode, offline):
    check(len(sources) == 3, "expected three sources")
    dates = [timestamp(item["utc"]).date() for item in sources]
    check(dates == sorted(set(dates)), "invalid publication order")
    check(len({item["commit"] for item in sources}) == 3, "duplicate commit")
    inputs = []
    for item in sources:
        rev = item["commit"]
        check(re.fullmatch("[0-9a-f]{40}", rev), "invalid commit")
        url = f"https://raw.githubusercontent.com/{REPO}/{rev}/airports.csv"
        target = work / (rev + ".csv")
        cached = cache / target.name
        if mode == "sample":
            raw = gzip.decompress((EXAMPLE / (item["utc"][:10] + ".csv.gz")).read_bytes())
            expected = item["sample_sha256"]
        else:
            expected = item["sha256"] if mode != "live" else next(
                (i["sha256"] for i in PINNED if i["commit"] == rev), None)
            if mode != "live" and cached.exists():
                raw = cached.read_bytes()
            else:
                check(not offline, f"missing offline file {cached}")
                raw = fetch(url, LIMIT)
        digest = sha(raw)
        check(0 < len(raw) <= LIMIT, f"invalid file size for {rev}")
        check(digest == expected or (mode == "live" and expected is None), f"SHA-256 mismatch for {rev}")
        target.write_bytes(raw)
        if mode != "sample":
            cache.mkdir(parents=True, exist_ok=True)
            if not cached.exists():
                with cached.open("xb") as stream:
                    stream.write(raw)
            check(sha(cached.read_bytes()) == digest, f"cache mismatch for {rev}")
        inputs.append(dict(utc=item["utc"], commit=rev, upstream=url, sha256=digest, bytes=len(raw)))
        if mode == "sample":
            inputs[-1]["full_source_sha256"] = item["sha256"]
    return inputs


def load(db, index, path, pinned=None):
    db.execute(f"CREATE TABLE t{index}(id TEXT PRIMARY KEY, first INT, last INT, cells TEXT)")
    counts = Counter()
    sample = io.StringIO(newline="")
    writer = csv.writer(sample, lineterminator="\n")
    writer.writerow(COLUMNS)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        check(next(reader, None) == COLUMNS, f"unexpected columns in {path.name}")
        def records():
            first = reader.line_num + 1
            for row in reader:
                check(len(row) == len(COLUMNS) and row[0].isdigit(), f"malformed row at {path.name}:{first}")
                counts[row[COLUMNS.index("type")]] += 1
                if pinned and row[COLUMNS.index("iso_region")] in ("US-AR", "UZ-QR"):
                    writer.writerow(row)
                yield row[0], first, reader.line_num, json.dumps(row, ensure_ascii=False)
                first = reader.line_num + 1
        db.executemany(f"INSERT INTO t{index} VALUES (?,?,?,?)", records())
    if pinned:
        check(sha(sample.getvalue().encode()) == pinned["sample_sha256"], "offline sample differs from source")
    rows = db.execute(f"SELECT count(*) FROM t{index}").fetchone()[0]
    check(rows > 0, "empty airport directory")
    return rows, dict(sorted(counts.items()))


def oracle(db, old, new, columns=COLUMNS):
    def exclusive(left, right):
        sql = f"""SELECT id, first, last, cells FROM t{left}
                  WHERE id NOT IN (SELECT id FROM t{right}) ORDER BY id"""
        return [dict(key=[key], lines=[a,b], values=dict(zip(columns, json.loads(cells))))
                for key, a, b, cells in db.execute(sql)]
    join = f"FROM t{old} a JOIN t{new} b USING(id)"
    unchanged = db.execute(f"SELECT count(*) {join} WHERE a.cells=b.cells").fetchone()[0]
    changes = []
    for key, a, b, left, c, d, right in db.execute(
            f"SELECT id,a.first,a.last,a.cells,b.first,b.last,b.cells {join} WHERE a.cells<>b.cells ORDER BY id"):
        fields = [dict(field=k, before=x, after=y)
                  for k, x, y in zip(columns, json.loads(left), json.loads(right)) if x != y]
        changes.append(dict(key=[key], old_lines=[a,b], new_lines=[c,d],
                            fields=sorted(fields, key=lambda field: field["field"])))
    return dict(added=exclusive(new,old), removed=exclusive(old,new), changed=changes, unchanged=unchanged)


def verify(report, expected, old_rows, new_rows):
    check(report["old_rows"] == old_rows and report["new_rows"] == new_rows, "row count mismatch")
    check(not report["conflicts"] and not report["columns_added"] and not report["columns_removed"],
          "unexpected conflicts or schema changes")
    check(report["unchanged"] == expected["unchanged"], "unchanged count mismatch")
    for key in ("added", "removed", "changed"):
        actual = sorted(report[key], key=lambda row: row["key"])
        check(actual == expected[key], f"SQLite mismatch in {key}")
    check(old_rows == report["unchanged"] + len(report["changed"]) + len(report["removed"])
          and new_rows == report["unchanged"] + len(report["changed"]) + len(report["added"]),
          "incomplete diff coverage")


def verify_delivery(db, inputs, i, step, healthy, adjacent):
    """Check this watch's fixed policy independently of CLI baseline selection."""
    def delivery(j):
        return inputs[j]["utc"][:10] + "#0"

    check(step["delivery"] == delivery(i) and step["baseline"] == [delivery(j) for j in healthy],
          "monitor baseline mismatch")
    # After a failed day the SQL comparison must skip it too. On the first
    # day there is no previous directory, hence no new or missing IDs.
    expected = dict(added=[], removed=[], changed=[])
    if healthy:
        expected = adjacent if healthy[-1] == i - 1 else oracle(db, healthy[-1], i)
    missing = sorted((r["key"], r["values"]["type"], r["lines"]) for r in expected["removed"])
    reported = sorted((r["key"], r["group"][0], r["old_lines"]) for r in step["missing"])
    check(reported == missing, "monitor missing IDs mismatch")
    moved = sum(f["field"] == "type" for r in expected["changed"] for f in r["fields"])
    facts = step["causes"]["facts"]
    check(facts["moved_keys"] == moved and facts["missing"] == len(missing)
          and facts["added"] == len(expected["added"]), "monitor counts mismatch")

    # Use the recorded policy (two verified days, a minimum of 10,
    # strictly above three median absolute deviations) on raw CSV counts.
    volume = dict(history_size=len(healthy), ready=len(healthy) == 2, drops=[])
    if volume["ready"]:
        def score(group):
            def count(j):
                return inputs[j]["type_counts"].get(group, 0) if group is not None else inputs[j]["rows"]

            previous = [count(j) for j in healthy]
            middle = median(previous)
            mad = median(abs(x - middle) for x in previous)
            drop = middle - count(i)
            return dict(group=[] if group is None else [group], observed=count(i), median=middle,
                        mad=mad, drop=drop, alert=drop >= 10 and drop > 3 * mad)

        volume["total"] = score(None)
        groups = sorted({g for j in healthy + [i] for g in inputs[j]["type_counts"]})
        volume["drops"] = [finding for finding in map(score, groups) if finding["alert"]]
    check(step["volume"] == volume and facts["volume_drops"] == len(volume["drops"]),
          "monitor volume mismatch")
    clean = not (missing or volume["drops"] or volume.get("total", {}).get("alert"))
    check(step["ok"] is clean, "monitor verdict mismatch")
    if clean:
        healthy.append(i)


def same_size_changes(before, after, report, moves):
    """A change of membership can disappear in unchanged category totals."""
    entered, left = defaultdict(list), defaultdict(list)
    for row in report["added"]:
        entered[row["values"]["type"]].append(row["key"][0])
    for row in report["removed"]:
        left[row["values"]["type"]].append(row["key"][0])
    for move in moves:
        entered[move["after"]].append(move["id"])
        left[move["before"]].append(move["id"])
    for kind in set(before) | set(after):
        check(before.get(kind, 0) + len(entered[kind]) - len(left[kind]) == after.get(kind, 0),
              "category totals do not reconcile")
    return [dict(type=kind, rows=before[kind], entered=sorted(entered[kind]), left=sorted(left[kind]))
            for kind in sorted(before) if entered[kind] and before[kind] == after.get(kind)]


def cli(out, name, operation, *args):
    proc = subprocess.run(["node", ROOT / "scripts/cli.mjs", "csv", operation, *args],
                          capture_output=True, timeout=150)
    if proc.returncode not in (0, 1):
        save(out / "cli-error.json", dict(operation=operation, code=proc.returncode,
                                         stderr=proc.stderr[:8192].decode(errors="replace")))
        raise ValueError(f"{operation} failed with exit {proc.returncode}, see cli-error.json")
    payload = json.loads(proc.stdout)
    save(out / name, payload)
    check(payload["complete"] and payload["ok"] == (proc.returncode == 0), "inconsistent CLI result")
    return payload


def analyze(work, out, inputs, mode):
    paths = [work / (item["commit"] + ".csv") for item in inputs]
    plan = dict(tables=[dict(name="airports", keys=["id"])], relationships=[], groups=["type"],
                cycle="all", identity="stable", window=2, min_history=2, min_drop=10, mad_multiplier=3,
                snapshots=[dict(date=s["utc"][:10], revision=0, files={"airports":p.name})
                           for s, p in zip(inputs, paths)])
    save(work / "plan.json", plan)
    save(out / "plan.json", plan)
    monitor = cli(out, "monitor.json", "monitor", work / "plan.json", "--fail-on-history")
    check(len(monitor["timeline"]) == 3 and monitor["fail_on_history"], "incomplete timeline")
    check(monitor["flagged_deliveries"] == sum(not t["ok"] for t in monitor["timeline"])
          and monitor["ok"] == (monitor["flagged_deliveries"] == 0), "monitor status mismatch")
    pairs = []
    healthy = []
    with sqlite3.connect(":memory:") as db:
        for i, (s, path, step) in enumerate(zip(inputs, paths, monitor["timeline"])):
            rows, counts = load(db, i, path, PINNED[i] if mode == "pinned" else None)
            check(step["rows"] == rows and step["input_sha256"] == [s["sha256"]], "monitor input mismatch")
            s.update(rows=rows, type_counts=counts, status=step["status"], baseline=step["baseline"])
            expected = oracle(db, i-1, i) if i else None
            verify_delivery(db, inputs, i, step, healthy, expected)
            if i == 0:
                continue
            name = f"diff-{i}.json"
            diff = cli(out, name, "diff", paths[i-1], path, "--key", "id")
            check(diff["ok"], "ambiguous airport identities")
            report = diff["report"]
            verify(report, expected, inputs[i-1]["rows"], rows)
            moves = [dict(id=r["key"][0], before=f["before"], after=f["after"],
                          old_lines=r["old_lines"], new_lines=r["new_lines"])
                     for r in report["changed"] for f in r["fields"] if f["field"] == "type"]
            balanced = same_size_changes(inputs[i-1]["type_counts"], counts, report, moves)
            pairs.append(dict(before=inputs[i-1]["utc"], after=s["utc"], added=len(report["added"]),
                              removed=len(report["removed"]), changed=len(report["changed"]),
                              unchanged=report["unchanged"], type_changes=moves, same_size_changes=balanced,
                              diff=name, diff_sha256=sha((out / name).read_bytes())))
    return dict(dataset="OurAirports airports.csv", scope="US-AR + UZ-QR" if mode=="sample" else "full",
                license="Public Domain (https://ourairports.com/data/)", inputs=inputs, pairs=pairs,
                history_sha256=monitor["history_sha256"], flagged_deliveries=monitor["flagged_deliveries"],
                verified="Python csv + SQLite (all adjacent diffs, cells and line ranges)")


def run(args, out):
    mode = "sample" if args.sample else "live" if args.live else "replay" if args.replay else "pinned"
    now = datetime.now(timezone.utc)
    save(out / "run.json", dict(mode=mode, started_utc=now.isoformat()))
    sources = PINNED
    token = os.environ.pop("MF_WATCH_GITHUB_TOKEN", None)
    if args.live:
        sources = latest(json.loads(fetch(COMMITS, 1024*1024, api_token=token)), now)
    if args.replay:
        prior = json.loads(args.replay.read_bytes())
        check(prior["scope"] == "full", "use --sample to replay the regional sample")
        sources = prior["inputs"]
    save(out / "revisions.json", [dict(commit=s["commit"], utc=s["utc"]) for s in sources])
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        inputs = prepare(sources, work, args.cache, mode, args.offline)
        save(out / "sources.json", inputs)
        result = analyze(work, out, inputs, mode)
    if args.replay:
        check(result == prior, "replay differs from saved report")
    if args.pinned:
        reference = ROOT / "docs/benchmarks/public-watch-0.38.0.json"
        check(result == json.loads(reference.read_bytes()), "pinned replay differs from recorded result")
    save(out / "report.json", result)
    for pair in result["pairs"]:
        print(pair["after"], *(f"{k}={pair[k]}" for k in ("added","removed","changed","unchanged")))
    if result["flagged_deliveries"] and args.warn_on_alert:
        count = result["flagged_deliveries"]
        print(f"::warning title=OurAirports data alert::{count} delivery alert(s). "
              "SQLite checks passed. Inspect monitor.json and report.json.")
        return 0
    return 1 if result["flagged_deliveries"] else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--sample", action="store_true")
    group.add_argument("--pinned", action="store_true")
    group.add_argument("--live", action="store_true")
    group.add_argument("--replay", type=Path, metavar="REPORT")
    p.add_argument("--cache", type=Path, default=ROOT / "work/public-watch-cache")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--warn-on-alert", action="store_true",
                   help="Report verified data alerts as warnings. Incomplete verification still fails.")
    p.add_argument("--output", type=Path, required=True, help="new directory for this run only")
    args = p.parse_args(argv)
    if args.live and args.offline:
        p.error("--live requires network access")
    try:
        args.output.mkdir(parents=True)
    except OSError as e:
        p.error(str(e))
    try:
        code = run(args, args.output)
    except Exception as exc:
        print(f"public watch failed ({type(exc).__name__}), see failure.json", file=sys.stderr)
        failure = dict(complete=False, error=type(exc).__name__, reason=str(exc))
        if isinstance(exc, HTTPError):
            stage = "commit list" if exc.url == COMMITS else "CSV download"
            limited = (exc.code == 429 or exc.headers.get("X-RateLimit-Remaining") == "0"
                       or "rate limit" in str(exc.reason).lower())
            failure.update(http_status=exc.code, stage=stage, rate_limited=limited)
            detail = " (rate limited)" if limited else ""
            print(f"{stage}: HTTP {exc.code}{detail}", file=sys.stderr)
        save(args.output / "failure.json", failure)
        return 2
    return code


if __name__ == "__main__":
    sys.exit(main())
