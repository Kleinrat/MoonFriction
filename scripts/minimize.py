"""Reduce a generated data package while retaining the exact diagnostic delta."""
from collections import Counter

import differential_cases as cases


def row_ids(job):
    result = {}
    for r in job["resources"]:
        n = len(cases.read_csv(r["csv"])) - 1
        if n < 1:
            raise ValueError("A witness must contain data in every table")
        result[r["name"]] = list(range(1, n + 1))
    if not result:
        raise ValueError("No tables in witness")
    return result


def signature(expected, actual, ids):
    # Index errors by original row number. Removing a prefix may renumber the
    # same error, but substituting another record with the same code must fail.
    def records(result):
        if "exception" in result:
            raise RuntimeError(result["exception"])
        if result["ok"] != (not result["errors"]):
            raise ValueError("Diagnostic count disagrees with verdict")
        return Counter((name, ids[name][i-1] if i else 0, field, code)
                       for name, i, field, code in result["errors"])
    left, right = records(expected), records(actual)
    return dict(verdict=[expected["ok"], actual["ok"]],
                missing=[list(x) for x in sorted((left - right).elements())],
                extra=[list(x) for x in sorted((right - left).elements())])


def deletions(n):
    size = (n + 1) // 2
    while n > 1:
        for start in range(0, n, size):
            yield slice(start, min(start + size, n))
        if size == 1:
            break
        size = (size + 1) // 2


def reductions(kind, job, ids):
    for i, resource in enumerate(job["resources"]):
        name = resource["name"]
        header, *rows = cases.read_csv(resource["csv"])
        for part in deletions(len(rows)):
            keep = rows[:part.start] + rows[part.stop:]
            numbers = ids[name][:part.start] + ids[name][part.stop:]
            tables = job["resources"][:]
            tables[i] = dict(resource, csv=cases.csv_text([header, *keep]))
            yield dict(job, resources=tables), {**ids, name: numbers}
        # Only independent schema fields can be removed without rewriting keys.
        if kind == "schema":
            schema = job["descriptor"]["resources"][i]["schema"]
            for part in deletions(len(header)):
                fields = schema["fields"][:]
                del fields[part]
                keep = [r[:part.start] + r[part.stop:] for r in rows]
                yield cases.package([(name, dict(schema, fields=fields), keep)]), ids
        if kind == "relations" and name == "leaf":
            tables = [r for r in job["resources"] if r["name"] != name]
            schema = [r for r in job["descriptor"]["resources"] if r["name"] != name]
            yield dict(resources=tables, descriptor=dict(resources=schema)), {
                k: v for k, v in ids.items() if k != name}


def minimize(kind, job, expected, actual, evaluate, control=None):
    oracle = getattr(cases, kind + "_oracle")
    ids = row_ids(job)
    target = signature(expected, actual, ids)
    if not target["missing"] and not target["extra"]:
        raise ValueError("Nothing to minimize")
    attempts = 0
    while True:
        for candidate, mapping in reductions(kind, job, ids):
            attempts += 1
            truth, result = oracle(candidate), evaluate(candidate)
            if signature(truth, result, mapping) != target:
                continue
            if control and control(candidate) != truth:
                continue
            job, ids, expected, actual = candidate, mapping, truth, result
            break
        else:
            # Exhaustion includes all remaining single row/column deletions.
            return dict(kind=kind, input=job, original_rows=ids, signature=target,
                        expected=expected, actual=actual, attempts=attempts)
