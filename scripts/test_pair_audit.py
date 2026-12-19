"""Business-neutral receipts, deterministic controls and reporting-window boundaries."""

import json
from pathlib import Path
import subprocess
import tempfile
import pair_audit as model
from replay_score_correction import audit


def run(tmp, rule, code):
    f = tmp / "rule.json"
    f.write_bytes(rule if isinstance(rule, bytes) else json.dumps(rule).encode())
    ret = subprocess.run(
        [
            "node",
            model.ROOT / "scripts/cli.mjs",
            "csv",
            "events",
            tmp / "master.csv",
            tmp / "details.csv",
            f,
        ],
        capture_output=True,
        timeout=30,
    )
    assert ret.returncode == code, (code, ret.stderr, ret.stdout[:200])
    if code == 2:
        assert not ret.stdout and not json.loads(ret.stderr)["complete"]
        return
    body = json.loads(ret.stdout)
    assert body["complete"] and body["ok"] == (code == 0)
    return body["report"]


def contracts(tmp):
    rule = dict(
        keys=["id"],
        references=["key"],
        parties=["from", "to"],
        actor="owner",
        totals=["sent", "received"],
    )
    (tmp / "master.csv").write_bytes(
        "id,from,to,sent,received\n001,甲,乙,2,1\n1,X,Y,1,1\n2,Z,T,1,0\n".encode()
    )
    details = tmp / "details.csv"
    raw = 'key,owner,note\n001,甲,"A,\nB"\n001,乙,check\n001,甲,ok\n'
    details.write_bytes(raw.encode())
    r = run(tmp, rule, 0)
    assert r["master_rows"] == 3 and len(r["groups"]) == 1
    group = r["groups"][0]
    assert group["first_event_lines"] == [2, 3] and group["observed"] == group["declared"] == [2, 1]
    details.write_bytes((raw + "1,Y,ok\n2,T,extra\n99,A,no-parent\n001,X,unknown\n").encode())
    r = run(tmp, rule, 1)
    assert [s["status"] for s in r["groups"]] == ["unknown_actor", "shortfall", "excess", "orphan"]
    assert r["groups"][0]["first_unknown_lines"] == [9, 9]
    assert r["groups"][2]["observed"] == [0, 1] and r["groups"][2]["declared"] == [1, 0]
    for bad in [
        dict(rule, parties=["from"]),
        dict(rule, references=["missing"]),
        dict(rule, actor=""),
        dict(rule, keys=["id", "id"]),
        dict(rule, totals=["sent"]),
        dict(rule, extra=True),
        b'{"keys":[],"keys":["id"]}',
    ]:
        run(tmp, bad, 2)
    details.write_bytes(b'key,owner,note\n1,"cut')
    run(tmp, rule, 2)


def calendar():
    cuts = [
        {"month": str(i), "commit": str(i), "files": dict.fromkeys(model.NAMES, str(i))}
        for i in range(7)
    ]
    cuts[2]["files"] = cuts[1]["files"]

    def row(name, status):
        return dict(
            key=[name],
            status=status,
            parents=1,
            events=1,
            observed=[1, 0],
            declared=[0, 0],
            first_event_lines=[2, 2],
            parent_lines=[2, 2],
        )

    def read(cut):
        i = int(cut["month"])
        values = [
            row("baseline", "excess"),
            row("never", "matched"),
            row("last", "excess" if i == 6 else "matched"),
            row("recur", "excess" if i in [1, 4] else "matched"),
            row("low", "shortfall" if i >= 1 else "matched"),
        ]
        if i <= 1:
            values.append(row("gone", "excess" if i else "matched"))
        info = dict(master_rows=10, event_rows=6, unkeyed_masters=0, unkeyed_events=0, ambiguous_keys=0)
        return dict(info, groups=values), dict(info, groups=[])

    out = model.evaluate(cuts, read)
    assert out["outcomes"] == {"restored": 1, "persistent": 1, "unknown": 1, "censored": 2}, out[
        "outcomes"
    ]
    assert out["scores"]["flag"]["precision"] == 1 and out["scores"]["all"]["precision"] == 0.5
    assert out["scores"]["flag"]["months"] == {"2": 1}
    assert all(r["start"] != 2 for r in out["incidents"])


if __name__ == "__main__":
    model.sources()
    with tempfile.TemporaryDirectory() as folder:
        contracts(Path(folder))
    calendar()
    print(json.dumps(audit()))
