"""Fixed-seed input generation and independent reference calculations."""
import base64
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import io
import re
import sqlite3
from statistics import median


def csv_text(rows, **options):
    buf = io.StringIO(newline="")
    csv.writer(buf, **options).writerows(rows)
    return buf.getvalue()


def read_csv(text, **options):
    return list(csv.reader(io.StringIO(text, newline=""), strict=True, **options))


def monitor_case(rng):
    window = rng.randint(2, 5)
    policy = dict(window=window, min_history=rng.randint(2, min(3, window)),
                  min_drop=rng.randint(1, 3), mad_multiplier=rng.randrange(4),
                  cycle=rng.choice(["all", "weekday", "business"]),
                  identity=rng.choice(["stable", "rotating"]))
    start = date(2000, 1, 1) + timedelta(days=rng.randrange(20000))
    groups = rng.sample(["A", "B", "西", "C,1", 'D"2'], rng.randint(2, 4))
    initial = [[str(k).zfill(3), rng.choice(groups)] for k in rng.sample(range(300), rng.randint(3, 9))]
    victim = rng.randint(1, len(initial))
    frames = []
    for day in range(rng.randint(5, 8)):
        # Interleave a second lane on some dates. Most observations deliberately
        # stay in the same lane so the history can fill even with a weekly cycle.
        other = day != 0 and rng.randrange(7) == 0
        weekly = policy["cycle"] == "weekday"
        stamp = start + timedelta(days=day * (7 if weekly else 1) + int(weekly and other))
        actions = [rng.choice(["clean", "extra", "move"])] if day < 2 else [rng.choice(
            ["clean", "drop", "clean", "move", "extra", "empty", "rotate"])]
        if day == 3 or rng.randrange(5) == 0:
            actions.append(rng.choice(["clean", "partial", "drop", "extra"]))
        for revision, action in enumerate(actions):
            rows = initial[:]
            if action == "drop":
                rows = rows[victim:]
            elif action == "partial":
                rows = rows[victim//2:]
            elif action == "extra":
                rows.extend([[str(301+k), rng.choice(groups)] for k in range(rng.randint(1, 3))])
            elif action == "move":
                rows = [[k, groups[0] if rng.randrange(2) else g] for k, g in rows]
            elif action == "empty":
                rows = []
            elif action == "rotate":
                rows = [[str(int(k)+500), g] for k, g in rows]
            rng.shuffle(rows)
            frame = dict(date=str(stamp), revision=revision, csv=csv_text([["id", "grp"], *rows]))
            if policy["cycle"] == "business":
                frame["period"] = "休" if other else "工作"
            frames.append(frame)
    return dict(policy=policy, frames=frames)


def monitor_oracle(job):
    p = job["policy"]
    by_date, active, seen = defaultdict(dict), defaultdict(set), defaultdict(set)
    timeline = []
    for frame in job["frames"]:
        day = frame["date"]
        lane = {"all": "all", "business": frame.get("period"),
                "weekday": "weekday-" + str(date.fromisoformat(day).isoweekday())}[p["cycle"]]
        label = day + "#" + str(frame["revision"])
        rows = read_csv(frame["csv"])[1:]
        ids = {k for k, _ in rows}
        counts = Counter(g for _, g in rows)
        peers = [v for d, v in by_date[lane].items() if d < day and v][-p["window"]:]
        baseline = [v[0] for v in peers]
        missing = peers[-1][1] - ids if peers and p["identity"] == "stable" else set()
        ready = len(peers) >= p["min_history"]
        total, drops = None, []
        if ready:
            for group in [None, *sorted(set().union(*(v[2] for v in peers)))]:
                history = [v[2][group] if group else len(v[1]) for v in peers]
                mid = median(history)
                mad = median(abs(x-mid) for x in history)
                drop = mid - (counts[group] if group else len(rows))
                alert = drop >= p["min_drop"] and drop > p["mad_multiplier"] * mad
                if group is None:
                    total = [mid, mad, alert]
                elif alert:
                    drops.append(group)
        issues = {("group", g) for g in drops} | {("id", k) for k in missing}
        if total and total[2]:
            issues.add(("total",))
        old = active[lane]
        opened = issues - seen[lane]
        resolved = old - issues
        recurring = (issues - old) & seen[lane]
        if not issues:
            status = "recovered" if old else ("normal" if ready else "warming_up")
        elif recurring:
            status = "recurring"
        elif len(issues) < len(old):
            status = "partial_recovery"
        else:
            status = "ongoing" if old else "alert"
        timeline.append(dict(delivery=label, period=lane, baseline=baseline, rows=len(rows),
                             ready=ready, total=total, drops=drops, missing=sorted(missing),
                             status=status, ok=not issues, active=len(issues), opened=len(opened),
                             resolved=len(resolved), recurring=len(recurring)))
        seen[lane].update(issues)
        active[lane] = issues
        by_date[lane][day] = None if issues else (label, ids, counts)
    ok = not any(active.values())
    return dict(ok=ok, exitCode=int(not ok), flagged=sum(not row["ok"] for row in timeline),
                timeline=timeline)


def csv_case(rng):
    encoding = rng.choice(["utf-8", "utf-16le", "utf-16be", "windows-1252"])
    extended = encoding != "windows-1252"
    delim = rng.choice([",", "|", ";", "\t"] + (["。"] if extended else []))
    escape = rng.choice(["!", "\\", None, None])
    quote = '"' if escape else rng.choice(['"', "'", "~"])
    double = not escape or bool(rng.randrange(2))
    dialect = dict(delimiter=delim, header=bool(rng.randrange(2)), doubleQuote=double)
    if escape:
        dialect["escapeChar"] = escape
    else:
        dialect["quoteChar"] = quote
    width = rng.randint(2, 5)
    rows = [[f"c{i}" for i in range(width)]] if dialect["header"] else []
    tokens = [delim, quote, "\n", "\r", "\r\n", " ", "é", "A", "005", "0", ""] + (
        ["山", "🙂", "e\u0301"] if extended else ["£", "ñ", "ä"])
    for _ in range(rng.randint(2, 6)):
        rows.append(["".join(rng.choices(tokens, k=rng.randint(1, 7))) for _ in range(width)])
    ending = rng.choice(["\r", "\n", "\r\n"])
    text = "".join(csv_text([r], delimiter=delim, quotechar=quote, doublequote=double,
                            escapechar=escape, quoting=rng.choice([csv.QUOTE_ALL, csv.QUOTE_MINIMAL]))[:-2]
                   + ending for r in rows)
    if extended and rng.randrange(2):
        text = "\ufeff" + text
    mode = rng.randrange(8)
    if mode == 0:
        text += quote + "unterminated"
    elif mode == 1:
        text += "narrow"
    elif mode == 2:
        text += quote + "a" + quote + "b" + delim + "x" if double else delim + quote + "x"
    elif mode == 3:
        text = text[:-len(ending)]
    raw = text.encode(encoding)
    if mode == 4 and extended:
        raw += b"\xff"
    return dict(dialect=dialect, encoding=encoding, width=width, chunk=rng.choice([1, 2, 5, 17, 127]),
                data=base64.b64encode(raw).decode())


def csv_oracle(job):
    try:
        text = base64.b64decode(job["data"]).decode(job["encoding"]).removeprefix("\ufeff")
    except UnicodeDecodeError:
        return dict(ok=False, error="encoding")
    d = job["dialect"]
    try:
        rows = read_csv(text, delimiter=d["delimiter"], quotechar=d.get("quoteChar", '"'),
                        escapechar=d.get("escapeChar"), doublequote=d["doubleQuote"])
    except csv.Error:
        return dict(ok=False, stream=False, error="csv")
    if any(len(r) != job["width"] for r in rows):
        return dict(ok=False, stream=False, error="row-width")
    return dict(ok=True, stream=True, cells=rows, records=len(rows))


def package(tables):
    return dict(descriptor=dict(resources=[dict(name=name, path=name+".csv", schema=schema)
                                           for name, schema, _ in tables]),
                resources=[dict(name=name, csv=csv_text([[f["name"] for f in schema["fields"]], *rows]))
                           for name, schema, rows in tables])


def relations_case(rng):
    compound = bool(rng.randrange(2))
    key = dict(name="k", type=rng.choice(["integer", "string"]))
    parent_fields = [key] + ([dict(name="zone", type="string")] if compound else [])
    keys = [f["name"] for f in parent_fields]
    parent = dict(fields=parent_fields, primaryKey=keys)
    child = dict(fields=[dict(name="id", type="integer"), *parent_fields], primaryKey=["id"],
                 foreignKeys=[dict(fields=keys, reference=dict(resource="parent", fields=keys))])
    parents = []
    for k in rng.sample(range(1, 8000), rng.randint(2, 9)):
        zones = rng.sample(["N", "S", "a,b", "北", 'A"'], rng.randint(1, 2)) if compound else [None]
        for zone in zones:
            parents.append([str(k), zone] if zone else [str(k)])
    children = []
    valid = rng.randrange(2)
    for i in range(rng.randint(2, 10)):
        ref = rng.choice(parents).copy()
        mode = rng.randrange(7)
        if mode == 0:
            ref[rng.randrange(len(ref))] = ""
        elif mode == 1 and (not valid or key["type"] == "integer"):
            ref[0] = "00" + ref[0]
        elif mode == 2 and not valid:
            ref[-1] = "?" if compound else "9000"
        children.append([str(i+1), *ref])
    tables = [("parent", parent, parents), ("child", child, children)]
    if rng.randrange(2):
        leaf = dict(fields=[dict(name="ref", type="integer")],
                    foreignKeys=[dict(fields="ref", reference=dict(resource="child", fields="id"))])
        rows = [[str(rng.randint(1, len(children) + (0 if valid else 2)))] for _ in range(5)]
        tables.append(("leaf", leaf, rows))
    if rng.randrange(2):
        tables.reverse()
    return package(tables)


def relations_oracle(job):
    db = sqlite3.connect(":memory:")
    try:
        fields = {}
        for descriptor in job["descriptor"]["resources"]:
            name, schema = descriptor["name"], descriptor["schema"]
            parts = [f["name"] + " " + ("TEXT" if f["type"] == "string" else "INTEGER")
                     for f in schema["fields"]]
            if "primaryKey" in schema:
                parts.append("UNIQUE(" + ", ".join(schema["primaryKey"]) + ")")
            for fk in schema.get("foreignKeys", []):
                target = fk["reference"]
                fields[name] = ", ".join(fk["fields"]) if isinstance(fk["fields"], list) else fk["fields"]
                remote = target["fields"]
                keys = ", ".join(remote) if isinstance(remote, list) else remote
                parts.append(f"FOREIGN KEY({fields[name]}) REFERENCES {target['resource']}({keys})")
            db.execute(f"CREATE TABLE {name} ({', '.join(parts)})")
        for resource in job["resources"]:
            header, *rows = read_csv(resource["csv"])
            marks = ",".join(["?"] * len(header))
            db.executemany(f"INSERT INTO {resource['name']} VALUES ({marks})",
                           [[cell or None for cell in row] for row in rows])
        errors = sorted([table, row, fields[table], "foreign-key"]
                        for table, row, _, _ in db.execute("PRAGMA foreign_key_check"))
        return dict(ok=not errors, errors=errors)
    finally:
        db.close()


def datetime_case(rng):
    kind, fmt = rng.choice([
        ("date", "%Y-%m-%d"), ("date", "%Y%m%d"), ("date", "%Y年%m月%d日"),
        ("date", "%d/%m/%Y"), ("time", "%H:%M:%S"), ("time", "%H:%M:%S.%f"),
        ("datetime", "%Y-%m-%dT%H:%M:%S%z"), ("datetime", "%Y-%m-%dT%H:%M:%S.%f%z"),
        ("datetime", "%d/%m/%Y %H:%M:%S"),
    ])
    base = datetime(1800, 1, 1) + timedelta(days=rng.randrange(146000), seconds=rng.randrange(86400),
                                           microseconds=rng.randrange(1000000))
    base = base.replace(tzinfo=timezone.utc)
    constraints = {"unique": True}
    if kind == "date":
        constraints.update(minimum=base.date().isoformat(),
                           maximum=(base.date()+timedelta(days=60)).isoformat())
    field = dict(name="stamp", type=kind, format=fmt, constraints=constraints)
    def render(dt):
        minutes = rng.randint(-48, 56) * 15
        return dt.astimezone(timezone(timedelta(minutes=minutes))).strftime(fmt) if "%z" in fmt else dt.strftime(fmt)
    values = [render(base), render(base + timedelta(days=60, seconds=0 if kind == "date" else 13))]
    if kind == "date":
        values.extend(render(base + timedelta(days=d)) for d in rng.sample(range(1, 59), 3))
    else:
        values.extend(render(base + timedelta(seconds=s)) for s in rng.sample(range(60, 3600), 2))
    mode = rng.randrange(8)
    if mode == 0:
        values.append(render(base))
    elif mode == 1:
        values.append({"date": "1900-02-29", "time": "25:61:30",
                       "datetime": "2100-02-29T15:00:01+0000"}[kind])
    elif mode == 2:
        values.append(render(base - timedelta(days=1)) if kind == "date" else render(base) + "!")
    elif mode == 3 and kind == "date":
        values.append(render(base + timedelta(days=61)))
    elif mode == 3 and "%z" in fmt:
        values.append(render(base)[:-5] + "+2460")
    else:
        values.append(render(base + timedelta(days=rng.randint(1, 59), seconds=55)))
    return package([("data", dict(fields=[field]), [[x] for x in values])])


def datetime_oracle(job):
    field = job["descriptor"]["resources"][0]["schema"]["fields"][0]
    seen, errors = set(), []
    for i, (raw,) in enumerate(read_csv(job["resources"][0]["csv"])[1:], 1):
        def add(code):
            errors.append(["data", i, "stamp", code])
        try:
            dt = datetime.strptime(raw, field["format"])
        except ValueError:
            add("type")
            continue
        limits = field["constraints"]
        if "minimum" in limits and dt.date() < date.fromisoformat(limits["minimum"]):
            add("minimum")
        if "maximum" in limits and dt.date() > date.fromisoformat(limits["maximum"]):
            add("maximum")
        if dt in seen:
            add("unique")
        seen.add(dt)
    return dict(ok=not errors, errors=sorted(errors))


def schema_case(rng):
    fields, columns = [], []
    n = rng.randint(3, 6)
    marker = rng.choice(["NA", "-", "null"])
    for j in range(rng.randint(2, 6)):
        kind = rng.choice(["integer", "number", "string", "boolean"])
        constraints = dict(required=bool(rng.randrange(2)), unique=kind != "boolean" and bool(rng.randrange(2)))
        if kind == "string":
            values = [f"{chr(65+i)}{rng.randint(10,99)}" for i in range(n)]
            constraints.update(minLength=rng.randint(1, 3), maxLength=rng.randint(3, 6))
            if rng.randrange(2):
                constraints["pattern"] = "[A-Z][0-9]+"
        elif kind == "boolean":
            values = [rng.choice(["true", "false", "0", "1", "True", "False"]) for _ in range(n)]
        else:
            lo = rng.randint(-100, 100)
            values = [str(x) for x in rng.sample(range(lo, lo + 51), n)]
            if kind == "number":
                values = [x + rng.choice([".0", ".25", ".50", ".7500"]) for x in values]
                # Keep signed decimal spellings inside the inclusive range.
                lo -= 1
            constraints.update(minimum=lo, maximum=lo + 52)
        if kind in ("integer", "string") and rng.randrange(3) == 0:
            constraints["enum"] = [int(v) for v in values] if kind == "integer" else values[:]
        if not constraints["required"] and rng.randrange(3) == 0:
            values[rng.randrange(n)] = marker
        fields.append(dict(name=f"c{j}", type=kind, constraints=constraints))
        columns.append(values)
    for _ in range(rng.choice([0, 0, 1, 2, 3])):
        j = rng.randrange(len(fields))
        values, field = columns[j], fields[j]
        bad = {"integer": ["2x", "-500", "500", "1234567890123456789012"],
               "number": ["x.5", "-501.125", "1e8", "500.0000000000000000001"],
               "boolean": ["??", "t1"], "string": ["x", "A123456", "99", "b777"]}[field["type"]]
        values[rng.randrange(1, n)] = rng.choice([values[0], marker, *bad])
    return package([("data", dict(fields=fields, missingValues=["", marker]), list(zip(*columns)))])


def schema_oracle(job):
    schema = job["descriptor"]["resources"][0]["schema"]
    rows = read_csv(job["resources"][0]["csv"])[1:]
    errors = []
    for j, field in enumerate(schema["fields"]):
        c, seen = field["constraints"], set()
        for i, row in enumerate(rows, 1):
            def add(code):
                errors.append(["data", i, field["name"], code])
            raw = row[j]
            if raw in schema["missingValues"]:
                if c["required"]:
                    add("required")
                continue
            try:
                if field["type"] == "boolean":
                    value = {"true": True, "false": False, "0": False, "1": True}[raw.lower()]
                elif field["type"] == "integer":
                    value = int(raw)
                elif field["type"] == "number":
                    value = Decimal(raw)
                else:
                    value = raw
            except (ValueError, KeyError, ArithmeticError):
                add("type")
                continue
            if c["unique"] and value in seen:
                add("unique")
            seen.add(value)
            if "enum" in c and value not in c["enum"]:
                add("enum")
            if "minimum" in c and value < c["minimum"]:
                add("minimum")
            if "maximum" in c and value > c["maximum"]:
                add("maximum")
            if "minLength" in c and len(value) < c["minLength"]:
                add("minLength")
            if "maxLength" in c and len(value) > c["maxLength"]:
                add("maxLength")
            if "pattern" in c and not re.fullmatch(c["pattern"], value):
                add("pattern")
    return dict(ok=not errors, errors=sorted(errors))


def reductions(kind, job):
    """Delete one independent unit. Keep header, descriptor and revision numbering valid."""
    if kind == "monitor":
        frames = job["frames"]
        if len(frames) > 1:
            for i, frame in enumerate(frames):
                if i+1 == len(frames) or frames[i+1]["date"] != frame["date"]:
                    yield dict(job, frames=frames[:i]+frames[i+1:])
        return
    if kind == "csv":
        # Bytes in rejected encodings cannot be decoded to find record boundaries.
        raw = base64.b64decode(job["data"])
        try:
            text = raw.decode(job["encoding"])
        except UnicodeDecodeError:
            unit = 2 if job["encoding"].startswith("utf-16") else 1
            if len(raw) > unit:
                yield dict(job, data=base64.b64encode(raw[unit:]).decode())
            return
        prefix = "\ufeff" if text.startswith("\ufeff") else ""
        d = job["dialect"]
        stream = io.StringIO(text[len(prefix):], newline="")
        reader = csv.reader(stream, strict=True, delimiter=d["delimiter"],
                            quotechar=d.get("quoteChar", '"'), escapechar=d.get("escapeChar"),
                            doublequote=d["doubleQuote"])
        try:
            next(reader)  # Preserve width and any real header.
            while True:
                start = stream.tell()
                next(reader)
                reduced = prefix + stream.getvalue()[:start] + stream.getvalue()[stream.tell():]
                yield dict(job, data=base64.b64encode(reduced.encode(job["encoding"])).decode())
        except (csv.Error, StopIteration):
            return
    else:
        for i, resource in enumerate(job["resources"]):
            rows = read_csv(resource["csv"])
            if len(rows) <= 2:
                continue
            for j in range(1, len(rows)):
                resources = job["resources"][:]
                resources[i] = dict(resource, csv=csv_text(rows[:j]+rows[j+1:]))
                yield dict(job, resources=resources)
