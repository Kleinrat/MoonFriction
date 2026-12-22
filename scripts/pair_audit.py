"""Replay a fixed calendar of public event totals without training on later outcomes."""

from argparse import ArgumentParser
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import http.client
import socket
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples/pair-audit"
PROTOCOL = "2934f8e6e3466f2ab26f79fb5b244c913d1076fb88c1ee1b96325dd8ab9dbcc8"
NAMES = ("results.csv", "goalscorers.csv", "shootouts.csv")
CHECKS = ("goal_parent", "shootout_parent", "total", "winner")
SHA = lambda data: hashlib.sha256(data).hexdigest()


def sources():
    raw = (DATA / "protocol.json").read_bytes()
    if SHA(raw) != PROTOCOL:
        raise ValueError("Changed audit protocol")
    file = DATA / "cuts.json"
    if SHA(file.read_bytes()) != "49ea03b75beb8cca1732385a832133b69c1ada00187b6d57c319bb9233f39660":
        raise ValueError("Changed source lock")
    cuts = json.loads(file.read_bytes())["cuts"]
    if len(cuts) != 33:
        raise ValueError("Unexpected calendar")
    for i, cut in enumerate(cuts):
        if (
            cut["month"] != f"{2024 + i // 12:04d}-{1 + i % 12:02d}"
            or cut["utc"][:7] > cut["month"]
            or not re.fullmatch("[0-9a-f]{40}", cut["commit"])
            or set(cut["files"]) != set(NAMES)
            or any(not re.fullmatch("[0-9a-f]{64}", d) for d in cut["files"].values())
        ):
            raise ValueError("Unexpected source shape")
    return cuts


def download_locked(url, digest, key):
    # Retry only transient failures. Never reuse partial or unverified content.
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=50) as stream:
                body = stream.read(16 * 1024 * 1024 + 1)
            break
        except urllib.error.HTTPError as exc:
            if exc.code not in (408, 429, 500, 502, 503, 504) or attempt == 3:
                raise
        except (urllib.error.URLError, socket.timeout, ConnectionError, http.client.IncompleteRead):
            if attempt == 3:
                raise
        time.sleep(2**attempt)
    if SHA(body) != digest:
        raise ValueError("Downloaded snapshot digest mismatch: " + url)
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_bytes(body)


def fetch(cut, cache, download):
    result = []
    for name in NAMES:
        digest = cut["files"][name]
        key = cache / digest
        if not key.is_file():
            if not download:
                raise ValueError(
                    f"Missing {name} for {cut['month']}. Supply --download or the matching cache."
                )
            print("Fetching", cut["month"], name, file=sys.stderr)
            url = (
                f"https://raw.githubusercontent.com/martj42/international_results/{cut['commit']}/{name}"
            )
            download_locked(url, digest, key)
        if SHA(key.read_bytes()) != digest:
            raise ValueError("Cached snapshot digest mismatch: " + str(key))
        result.append(key)
    return result


def inspect(master, detail, rule, native=None):
    host = [native] if native else ["node", ROOT / "scripts/cli.mjs"]
    cmd = [*host, "csv", "events", master, detail, DATA / (rule + ".json")]
    run = subprocess.run(cmd, capture_output=True, timeout=150)
    if run.returncode not in (0, 1):
        raise RuntimeError(run.stderr[:650])
    obj = json.loads(run.stdout)
    if not obj["complete"] or obj["ok"] != (run.returncode == 0):
        raise ValueError("Invalid event report status")
    return obj["report"]


def classify(kind, group):
    status = group["status"]
    if kind.endswith("parent"):
        return "flag" if status == "orphan" else "unknown" if status == "ambiguous" else "ok"
    if status == "matched":
        return "ok"
    if kind == "winner" and status == "unknown_actor" or kind == "total" and status == "excess":
        return "flag"
    return "review" if kind == "total" and status == "shortfall" else "unknown"


def decide(cuts, read):
    # Only the previous and current snapshot are in scope. A key appearing
    # with its first observed anomaly is a candidate. Repeated unresolved
    # findings stay open; no future information affects a decision.
    prev = set()
    by_month = []
    pending = []
    stats = []
    prior = None
    old_hash = None
    for i, cut in enumerate(cuts):
        current = tuple(cut["files"][n] for n in NAMES)
        if current == old_hash:
            reports = prior
        else:
            reports = read(cut)
        old_hash, prior = current, reports
        stage = set()
        state = {}
        count = Counter()
        for report, tests in zip(reports, [("goal_parent", "total"), ("shootout_parent", "winner")]):
            for group in report["groups"]:
                for test in tests:
                    ident = (test, *group["key"])
                    action = classify(test, group)
                    state[ident] = action
                    count[test + "/" + action] += 1
                    if action not in ("flag", "review"):
                        continue
                    stage.add(ident)
                    if i and ident not in prev:
                        pending.append(
                            dict(
                                start=i,
                                key=list(ident),
                                action=action,
                                status=group["status"],
                                parents=group["parents"],
                                events=group["events"],
                                observed=group["observed"],
                                declared=group["declared"],
                                detail_lines=group["first_event_lines"],
                                master_lines=group.get("parent_lines"),
                            )
                        )
        fingerprint = SHA(freeze(sorted([*key, value] for key, value in state.items())))
        stats.append(
            dict(
                month=cut["month"],
                states_sha256=fingerprint,
                records=[reports[0]["master_rows"]] + [r["event_rows"] for r in reports],
                unkeyed=[reports[0]["unkeyed_masters"]] + [r["unkeyed_events"] for r in reports],
                ambiguous=reports[0]["ambiguous_keys"],
                states=dict(sorted(count.items())),
            )
        )
        if i and cut["files"] == cuts[i - 1]["files"] and stage != prev:
            raise ValueError("Unchanged bytes created a new incident")
        pending.sort(key=lambda e: (e["start"], e["key"]))
        by_month.append(state)
        prev = stage
    return pending, by_month, stats


def freeze(items):
    return json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def adjudicate(cuts, decisions, states):
    rows = []
    for event in decisions:
        i = event["start"]
        key = tuple(event["key"])
        future = [s.get(key, "absent") for s in states[i + 1 : i + 4]]
        delay = None
        if len(future) < 3:
            outcome = "censored"
        elif "ok" in future:
            outcome = "restored"
            delay = future.index("ok") + 1
        elif any(x in ("absent", "unknown") for x in future):
            outcome = "unknown"
        else:
            outcome = "persistent"
        rows.append(
            dict(**event, month=cuts[i]["month"], outcome=outcome, months=delay, followup=future)
        )
    return rows


def rates(rows):
    eligible = [r for r in rows if r["outcome"] in ("restored", "persistent")]
    result = {}
    for policy in ("flag", "all"):
        marked = lambda r: policy == "all" or r["action"] == "flag"
        tp = sum(marked(r) and r["outcome"] == "restored" for r in eligible)
        fp = sum(marked(r) and r["outcome"] == "persistent" for r in eligible)
        fn = sum(not marked(r) and r["outcome"] == "restored" for r in eligible)
        tn = len(eligible) - tp - fp - fn
        frac = lambda a, b: round(a / b, 6) if b else None
        result[policy] = dict(
            tp=tp,
            fp=fp,
            tn=tn,
            fn=fn,
            precision=frac(tp, tp + fp),
            recall=frac(tp, tp + fn),
            specificity=frac(tn, tn + fp),
            months=dict(
                sorted(
                    Counter(
                        str(r["months"]) for r in eligible if marked(r) and r["outcome"] == "restored"
                    ).items()
                )
            ),
        )
    return result


def evaluate(cuts, read, destination=None):
    pending, states, stats = decide(cuts, read)
    frozen = freeze(pending)
    if destination:
        destination.write_bytes(frozen)
    rows = adjudicate(cuts, json.loads(frozen), states)
    return dict(
        protocol=PROTOCOL,
        decisions_sha256=SHA(frozen),
        calendar=len(cuts),
        distinct_commits=len(set(c["commit"] for c in cuts)),
        observations=stats,
        outcomes=dict(sorted(Counter(r["outcome"] for r in rows).items())),
        scores=rates(rows),
        incidents=rows,
    )


def main():
    ap = ArgumentParser()
    ap.add_argument("--cache", type=Path, default=ROOT / "work/football-cache")
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--decisions", type=Path)
    ap.add_argument("--native", type=Path, help="Use a standalone executable for all 66 event reports")
    ap.add_argument("--duckdb", action="store_true")
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()
    cuts = sources()

    def read(c):
        m, g, s = fetch(c, args.cache, args.download)
        return inspect(m, g, "goalscorers", args.native), inspect(m, s, "shootouts", args.native)

    result = evaluate(cuts, read, args.decisions)
    archived = json.loads((ROOT / "docs/benchmarks/event-calendar-2024-2026.json").read_bytes())
    if result != archived or result["decisions_sha256"] != SHA((DATA / "decisions.json").read_bytes()):
        raise ValueError("The raw inputs did not reproduce the archived decisions and calendar")
    if args.output:
        args.output.write_bytes(json.dumps(result, ensure_ascii=False, indent=2).encode() + b"\n")
    if args.duckdb:
        from pair_oracle import check

        print(json.dumps(check(args.cache, cuts, result)), file=sys.stderr)
    print(
        json.dumps({k: v for k, v in result.items() if k not in ("observations", "incidents")}, indent=2)
    )


if __name__ == "__main__":
    main()
