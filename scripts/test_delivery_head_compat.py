"""Compare two Native indexed monitors through --stdin. Python 3.9+, no packages."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def seal(body):
    # MoonBit hashes UTF-16 code units with signed 32-bit wrapping.
    value = 1
    for (unit,) in struct.iter_unpack("<H", body.encode("utf-16-le")):
        value = (65599 * value + unit) & 0xffffffff
    return encode([body, value if value < 2**31 else value - 2**32])


def batch(period, revision=0, puts=(), deletes=(), links=(), unlinks=()):
    return dict(period=period, revision=revision, puts=puts, deletes=deletes,
                links=links, unlinks=unlinks)


def histories():
    yield "empty", [batch(0), batch(0, 1), batch(1), batch(2), batch(3), batch(4)]
    row = dict(key=["01"], group=["A"], values=[])
    yield "link-first", [
        batch(1, links=[[["x"], row["key"]]]), batch(1, 1, puts=[row]),
        batch(2, deletes=[row["key"]]), batch(2, 1, unlinks=[["x"]]),
        batch(3, puts=[row]), batch(2147483647), batch(2147483647, 1)]
    parts = ['雪🚀', 'é', 'e\u0301', '\u2028\u2029', '"', '\\', '\\"', ',"count":1}]',
             '],"history":[', '},"active":[', '[]{}:",/', r'\u0000', r'\n',
             ''.join(map(chr, range(32))), 'a\x00z', '\uffff', '😀' * 250 + '\\']
    rows = [dict(key=[s, "001"], group=[s, "a", "b"], values=["", s])
            for s in parts]
    victim = rows[0]
    child = ['\\"', '],"active":[', '🦊', 'x']
    yield "unicode", [
        batch(0, puts=rows, links=[[child, victim["key"]]]), batch(1), batch(2),
        batch(3, deletes=[victim["key"]]), batch(3, 1),
        batch(3, 2, puts=[victim]), batch(4, deletes=[victim["key"]]),
        batch(4, 1, puts=[victim]), batch(5, puts=[dict(victim, group=rows[1]["group"])]),
        batch(6), batch(6, 1, puts=[victim]), batch(7)]
    # Exercise the same characters with a large enough head to use batched reads.
    large = rows + [dict(key=[f"key{i}", "001"], group=[f"g{i}", parts[i % len(parts)], "x"],
                         values=["", ""]) for i in range(514)]
    yield "unicode-wide", [batch(0, puts=large, links=[[child, victim["key"]]]),
                           batch(1), batch(2), batch(3, deletes=[victim["key"]]),
                           batch(3, 1), batch(3, 2, puts=[victim])]
    shared = [dict(key=[str(i)], group=["shared"], values=[]) for i in range(6)]
    yield "fractional-median", [
        batch(0, puts=shared[:5]), batch(1, puts=shared[5:]),
        batch(2, deletes=[r["key"] for r in shared]), batch(2, 1, puts=shared),
        batch(3)]
    wide = dict(key=["k"] * 17, group=["g"] * 23, values=[""] * 31)
    yield "wide", [batch(0, puts=[wide]), batch(1), batch(2, deletes=[wide["key"]]),
                   batch(2, 1, puts=[wide]), batch(3)]
    many = [dict(key=[str(i)], group=[f"区{i:05d}"], values=[])
            for i in reversed(range(2049))]
    yield "partitions", [batch(0, puts=many), batch(1), batch(2), batch(3),
                         batch(4, deletes=[many[-1]["key"]]), batch(4, 1, puts=[many[-1]])]


def pages(batches):
    """Project from an in-memory index. Keep prior occurrence records as a superset."""
    rows, links, originals, seen = {}, {}, {}, {}
    sequence, head = 0, ""
    for b in batches:
        deleted = set(map(tuple, b["deletes"]))
        changed = deleted | {tuple(r["key"]) for r in b["puts"]}
        targets = changed | {tuple(k) for c, k in b["links"]}
        children = {tuple(c) for c, k in b["links"]} | set(map(tuple, b["unlinks"]))
        changed_existence = deleted | (changed - rows.keys())
        children.update(c for c, k in links.items() if k in changed_existence)
        page = dict(sequence=sequence, head=head,
                    rows=[rows[k] for k in sorted(targets) if k in rows],
                    links=[[c, links[c]] for c in sorted(children) if c in links],
                    originals=[[k, originals[k]] for k in sorted(changed) if k in originals],
                    seen=list(seen.values()))
        patch = yield page, b
        sequence, head = patch["sequence"], patch["head"]
        if patch["reset_originals"]:
            originals.clear()
        originals.update((tuple(k), g) for k, g in patch["originals"])
        seen.update(((s[0], tuple(s[1])), s) for s in patch["seen"])
        rows.update((tuple(r["key"]), r) for r in b["puts"])
        for k in deleted:
            del rows[k]
        links.update((tuple(c), tuple(k)) for c, k in b["links"])
        for c in b["unlinks"]:
            del links[tuple(c)]


def corruptions(head):
    body, stamp = json.loads(head)
    state = json.loads(body)
    if seal(body) != head or encode(state) != body:
        raise AssertionError("Resealing must round-trip the actual emitted head")
    yield "bad checksum", encode([body, stamp ^ 1])
    yield "bad envelope", head[:-1]
    yield "outer exponent", head[:-1] + "e0]"
    yield "outer trailing token", head + "0"
    yield "extra envelope element", encode([body, stamp, 0])
    yield "outer whitespace", "[ " + head[1:]
    yield "outer escape", head.replace("雪", r"\u96ea", 1)
    for name, text in [
        ("bad body", body[:-1]), ("trailing object", body + "{}"),
        ("inner whitespace", body + " "), ("inner escape", body.replace("雪", r"\u96ea", 1)),
        ("escaped field", body.replace("version", r"\u0076ersion", 1)),
        ("escaped slash", body.replace("/", r"\/", 1)),
        ("duplicate field", '{"version":1,' + body[1:]),
        ("unknown field", body[:-1] + ',"extra":0}'),
        ("negative zero", body.replace('"revision":0', '"revision":-0', 1)),
        ("overflow", body.replace('"version":1', '"version":4294967297', 1)),
        ("fraction", body.replace('"version":1', '"version":1.0', 1)),
        ("exponent", body.replace('"version":1', '"version":1e0', 1)),
        ("active duplicate", body.replace('"kind":', '"kind":"unknown","kind":', 1)),
        ("active unknown", body.replace('"kind":', '"unknown":0,"kind":', 1)),
        ("active bad kind", body.replace('"broken_reference"', '"other"', 1)),
        ("active null optional", body.replace('"first_seen":', '"previous":null,"first_seen":', 1)),
        ("false alert", body.replace('"alert":true', '"alert":false', 1)),
        ("future sighting", body.replace('"first_seen":{"period":3', '"first_seen":{"period":5', 1)),
        ("nested duplicate", body.replace('"count":1', '"count":1,"count":1', 1)),
        ("nested unknown", body.replace('"count":1', '"count":1,"other":1', 1)),
        ("reordered", encode(dict(reversed(list(state.items()))))),
        ("missing active", encode({k: v for k, v in state.items() if k != "active"})),
        ("wrong version", encode(dict(state, version=2))),
        ("wrong sequence", encode(dict(state, sequence=0))),
        ("wrong policy", encode(dict(state, policy=dict(state["policy"], window=9)))),
        ("wrong width", encode(dict(state, widths=dict(state["widths"], group=1)))),
        ("negative width", encode(dict(state, widths=dict(state["widths"], key=-1)))),
        ("empty history item", encode(dict(state, history=[[]]))),
        ("reversed history", encode(dict(state, history=state["history"][::-1]))),
        ("duplicate active", encode(dict(state, active=state["active"] * 2))),
    ]:
        if text == body:
            raise AssertionError("No mutation: " + name)
        yield name, seal(text)
    if len(state["sample"]["partitions"]) > 512:
        for n in (255, 256, 511, 512):
            token = encode(state["sample"]["partitions"][n])
            for mutant in [token[:-1] + ',"count":1}', token[:-1] + ',"extra":1}', token + ","]:
                if token not in body:
                    raise AssertionError("Missing boundary token")
                yield f"boundary {n}", seal(body.replace(token, mutant, 1))
    for label in ("current", "history"):
        for name in ("bad total", "duplicate group", "empty component", "zero count", "wrong type"):
            obj = json.loads(body)
            sample = obj["sample"] if label == "current" else obj["history"][1][1]
            parts = sample["partitions"]
            if name == "bad total":
                sample["total"] += 1
            elif name == "duplicate group":
                parts[-1]["group"] = parts[0]["group"]
            elif name == "empty component":
                parts[-1]["group"][0] = ""
            elif name == "zero count":
                parts[-1]["count"] = 0
            else:
                parts[-1]["count"] = "1"
            yield label + " " + name, seal(encode(obj))


def compare(args, label, page, b, reject=False):
    data = encode(dict(page=page, batch=b)).encode()
    outputs = []
    for exe in (args.reference, args.candidate):
        proc = subprocess.run([str(exe.resolve()), "--stdin"], input=data,
                              capture_output=True, timeout=60)
        if proc.returncode:
            raise AssertionError((label, str(exe), proc.returncode, proc.stderr[:300]))
        try:
            obj = json.loads(proc.stdout)
        except ValueError as exc:
            raise AssertionError((label, str(exe), proc.stdout[:300])) from exc
        if reject:
            ok = (isinstance(obj, dict) and set(obj) == {"error"}
                  and isinstance(obj["error"], str) and obj["error"].strip())
        else:
            ok = (isinstance(obj, dict) and "error" not in obj and
                  obj.get("sequence") == page["sequence"] + 1 and "report" in obj and obj.get("head"))
        if not ok:
            if reject and not outputs and isinstance(obj, dict) and "report" in obj:
                # An invalid head accepted by the reference is a finding, not
                # an expected success. The candidate must still reject it.
                args.accepted_before.append(label)
            else:
                raise AssertionError((label, str(exe), proc.stdout[:300]))
        outputs.append(proc.stdout)
    if not reject and outputs[0] != outputs[1]:
        left, right = outputs
        pos = next((i for i, (a, b) in enumerate(zip(left, right)) if a != b), min(map(len, outputs)))
        raise AssertionError((label, "first different byte", pos, left[pos:pos+100], right[pos:pos+100]))
    return outputs[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    args = parser.parse_args()
    args.accepted_before = []
    digest = hashlib.sha256()
    success = {}
    rejected = 0
    for name, batches in histories():
        host = pages(batches)
        page, b = next(host)
        for i in range(len(batches)):
            raw = compare(args, f"{name}/{i}", page, b)
            digest.update(raw)
            if name in ("unicode", "unicode-wide") and (b["period"], b["revision"]) == (3, 1):
                for case, head in corruptions(page["head"]):
                    compare(args, name + "/" + case, dict(page, head=head), b, reject=True)
                    rejected += 1
            if i + 1 < len(batches):
                page, b = host.send(json.loads(raw))
        success[name] = len(batches)
    print(encode(dict(byte_identical=sum(success.values()), cases=success,
                      rejected_by_candidate=rejected, accepted_before=args.accepted_before,
                      stdout_sha256=digest.hexdigest())))


if __name__ == "__main__":
    main()
