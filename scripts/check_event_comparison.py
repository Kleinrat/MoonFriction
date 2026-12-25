"""Check adjacent-delivery triage against raw CSV and the frozen calendar.

This is a retrospective implementation check, not an estimate of field accuracy.
The CLI only receives the two adjacent snapshots. Read archived decisions last.
"""

from argparse import ArgumentParser
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import subprocess

from pair_audit import DATA, ROOT, SHA, fetch, freeze, sources

DECISIONS = "319cee3ef7a7ae433a60221beddefef03c64d9cc8edd7bcdb51c8d350f2eb11c"


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def compare(host, before, now, rule, coverage=False):
    cmd = [*host, "csv", "events", *now, DATA / (rule + ".json"), "--previous", *before]
    if coverage:
        cmd.append("--require-coverage")
    run = subprocess.run(cmd, capture_output=True, timeout=150)
    require(run.returncode in (0, 1), (cmd, run.stderr[:600]))
    result = json.loads(run.stdout)
    report = result["report"]
    require(result["complete"] and result["ok"] == (run.returncode == 0), result)
    require(report["require_coverage"] == coverage, "Wrong coverage policy")
    return result["ok"], report


def sample(host):
    for record in json.loads((DATA / "change.json").read_bytes())["sources"]:
        require(SHA((DATA / record["sample"]).read_bytes()) == record["sample_sha256"], record)
    prior, fixed = [(DATA / name, DATA / "goals.csv") for name in ("prior.csv", "fixed.csv")]
    ok, repeated = compare(host, prior, prior, "goalscorers")
    issue, = repeated["incidents"]
    require(not ok and (issue["phase"], issue["action"]) == ("ongoing", "review_totals"), issue)
    ok, repaired = compare(host, prior, fixed, "goalscorers", coverage=True)
    event, = repaired["incidents"]
    require(ok and event["phase"] == "restored" and event["before"] == issue["after"], event)
    require(event["before"]["declared"] == [4, 0] and event["after"]["declared"] == [5, 0]
            and event["before"]["observed"] == event["after"]["observed"] == [5, 0], event)
    ok, clean = compare(host, fixed, fixed, "goalscorers")
    require(ok and not clean["incidents"], clean)
    return dict(key=event["key"], repeated=issue["phase"], correction=event["phase"],
                repeated_clean=len(clean["incidents"]))


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader)
        start = reader.line_num + 1
        for row in reader:
            require(len(row) == len(header) and all(row[:3]), ("Unexpected calendar row", start))
            yield tuple(row[:3]), row[3:], [start, reader.line_num]
            start = reader.line_num + 1


def snapshot(paths):
    # This independent reader is specific to the locked football schema.
    parents = defaultdict(list)
    for key, fields, lines in rows(paths[0]):
        parents[key].append((fields[:2], lines))
    reports = []
    for file, totals in zip(paths[1:], [True, False]):
        groups = defaultdict(list)
        for key, fields, lines in rows(file):
            groups[key].append((fields[0], lines))
        states = {}
        for key, members in groups.items():
            matches = parents.get(key, [])
            item = dict(parents=len(matches), events=len(members), first_event_lines=members[0][1],
                        observed=[], declared=[], unassigned=0)
            if not matches:
                status = "orphan"
            elif len(matches) > 1:
                status = "ambiguous"
            else:
                ((score, item["parent_lines"]),) = matches
                parties = key[1:]
                require(parties[0] != parties[1], ("Unexpected parties", key))
                counts = Counter(m[0] for m in members)
                item["observed"] = [counts[side] for side in parties]
                item["unassigned"] = len(members) - sum(item["observed"])
                if totals:
                    item["declared"] = list(map(int, score))
                if item["unassigned"]:
                    status = "unknown_actor"
                    item["first_unknown_lines"] = next(line for side, line in members if side not in parties)
                elif not totals or item["observed"] == item["declared"]:
                    status = "matched"
                elif any(a > b for a, b in zip(item["observed"], item["declared"])):
                    status = "excess"
                else:
                    status = "shortfall"
            states[key] = dict(item, status=status)
        reports.append(states)
    return parents, reports


def orphan_hint(key, previous, current, index):
    # Directly scan same-day rows instead of constructing a masked-key index.
    old, past = previous
    new, present = current
    day, left, right = key
    reverse = (day, right, left)
    if reverse in new:
        if len(new[reverse]) == 1 and reverse not in present[index]:
            return "reversed_parties", reverse
        return "ambiguous_counterpart", None
    ref = past[index].get(key, {})
    if ref.get("status") == "matched" and ref["events"] == present[index][key]["events"]:
        choices = [k for k in new if k[0] == day and (left == k[1] or right == k[2])
                   and k not in old and k not in present[index]]
        if choices:
            if len(choices) != 1 or len(new[choices[0]]) != 1:
                return "ambiguous_counterpart", None
            other, = choices
            if ref["declared"] and ref["declared"] != list(map(int, new[other][0][0])):
                return "different_totals", None
            return "changed_party", other
    return "no_counterpart", None


def calendar(host, cache, download):
    cuts = sources()
    phases, evidence, starts = Counter(), Counter(), []
    previous_paths = fetch(cuts[0], cache, download)
    previous = snapshot(previous_paths)
    for month, cut in enumerate(cuts[1:], 1):
        paths = fetch(cut, cache, download)
        current = snapshot(paths)
        for i, rule in enumerate(("goalscorers", "shootouts")):
            ok, result = compare(host, (previous_paths[0], previous_paths[i+1]),
                                 (paths[0], paths[i+1]), rule)
            past, now = previous[1][i], current[1][i]
            expected = {k for groups in (past, now) for k, g in groups.items() if g["status"] != "matched"}
            actual = result["incidents"]
            require(len(expected) == len(actual) and expected == {tuple(x["key"]) for x in actual},
                    ("Key disagreement", month, rule))
            duplicates = sum(len(v) > 1 for v in current[0].values())
            require(result["current"]["ambiguous_keys"] == duplicates, (month, rule))
            require(ok == (not duplicates and all(x["phase"] == "restored" for x in actual)), (month, rule))
            hints = {key: orphan_hint(key, previous, current, i)
                     for key in expected if now.get(key, {}).get("status") == "orphan"}
            shared = Counter(k for _, k in hints.values() if k is not None)
            for event in actual:
                key = tuple(event["key"])
                before, after = past.get(key), now.get(key)
                require(event.get("before") == before and event.get("after") == after, event)
                status = after["status"] if after else "absent"
                hint, candidate = hints.get(key, (status, None))
                if candidate and shared[candidate] > 1:
                    hint, candidate = "ambiguous_counterpart", None
                other = current[0][candidate][0][1] if candidate else None
                require(hint == event["evidence"] and event.get("candidate_lines") == other and
                        event.get("candidate_key") == (list(candidate) if candidate else None), event)
                action = {"matched": "none", "excess": "review_totals", "shortfall": "review_coverage",
                          "unknown_actor": "review_actor"}.get(status, "review_identity" if candidate else "abstain")
                if status == "matched":
                    phase = "restored"
                elif status in {"absent", "ambiguous"}:
                    phase = "unverifiable"
                elif before and (before["status"] == status or
                                 {before["status"], status} == {"shortfall", "excess"}):
                    phase = "ongoing"
                else:
                    phase = "new"
                require((event["phase"], event["action"]) == (phase, action), event)
                phases[phase] += 1
                if phase == "new":
                    evidence[hint] += 1
                    check = (("goal_parent", "shootout_parent") if status == "orphan" else ("total", "winner"))[i]
                    starts.append(dict(start=month, key=[check, *key], status=status,
                                       action="review" if status == "shortfall" else "flag",
                                       parents=after["parents"], events=after["events"], observed=after["observed"],
                                       declared=after["declared"], detail_lines=after["first_event_lines"],
                                       master_lines=after.get("parent_lines")))
        previous_paths, previous = paths, current
    frozen = freeze(sorted(starts, key=lambda x: (x["start"], x["key"])))
    require(SHA(frozen) == DECISIONS and frozen == (DATA / "decisions.json").read_bytes(),
            "New incidents differ from the original decisions")
    return dict(months=len(cuts), comparisons=2 * (len(cuts) - 1), phases=dict(phases),
                new_evidence=dict(evidence), decisions_sha256=SHA(frozen))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, help="Use this native CLI instead of Node.js")
    parser.add_argument("--cache", type=Path, help="Also verify the 33-month calendar from this cache")
    parser.add_argument("--download", action="store_true", help="Fetch missing locked calendar inputs")
    args = parser.parse_args()
    cli = [args.native] if args.native else ["node", ROOT / "scripts/cli.mjs"]
    result = {"sample": sample(cli)}
    if args.cache or args.download:
        result["calendar"] = calendar(cli, args.cache or ROOT / "work/football-cache", args.download)
    print(json.dumps(result, ensure_ascii=False, indent=2))
