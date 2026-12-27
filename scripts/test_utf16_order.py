"""Check per-file UTF-16 byte order in the native and Node package validators."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def cases():
    for order, opposite in (("le", "be"), ("be", "le")):
        for encoding in ("UTF-16" + order.upper(), "utf-16-" + order):
            yield encoding, "matching", [order, order + "-bare"], None
            yield encoding, "wrong-first", [opposite], "part1.csv"
            yield encoding, "wrong-second", [order, opposite], "part2.csv"
        yield "utf-16" + order, "truncated", [order, order + "-odd"], "part2.csv"
        yield "utf-16" + order, "surrogate", [order, order + "-high"], "part2.csv"
    yield "utf-16", "default", ["le-bare"], None
    yield "UTF-16", "mixed", ["be", "le", "be", "le-bare"], None


def package(folder, encoding, parts, bad):
    # On signed parts the two interior U+FFFE characters start at byte offsets
    # 4096 and 65536. A streaming reader must not treat them as new signatures.
    long_value = "x" * 2047 + "\ufffe" + "y" * 30719 + "\ufffe港"
    # The swapped negative fixture still consists of well-formed code units.
    rows = ["id", "北港"] if bad else [long_value, "北🚊"]
    field = dict(name="label", type="string")
    if not bad:
        field["constraints"] = dict(enum=rows)
    paths, raw = [], bytearray()
    for index, part in enumerate(parts, 1):
        prefix = "" if part.endswith("-bare") else "\ufeff"
        data = (prefix + "\r\n".join(rows) + "\r\n").encode("utf-16-" + part[:2])
        if part.endswith("-odd"):
            data = data[:-1]
        if part.endswith("-high"):
            data += "\ud800".encode("utf-16-" + part[:2], errors="surrogatepass")
        path = folder / f"part{index}.csv"
        path.write_bytes(data)
        paths.append(path.name)
        raw.extend(data)
    resource = dict(name="ports", format="csv", encoding=encoding, path=paths,
                    dialect=dict(header=False), schema=dict(fields=[field]),
                    bytes=len(raw), hash="sha256:" + hashlib.sha256(raw).hexdigest())
    manifest = folder / "datapackage.json"
    manifest.write_text(json.dumps(dict(resources=[resource])), encoding="utf-8")
    return manifest, len(rows) * len(parts)


def run(binary, cli):
    failures = []
    calls = 0
    with tempfile.TemporaryDirectory(prefix="moonfriction-utf16-") as tmp:
        folder = Path(tmp)
        for encoding, case, parts, bad in cases():
            manifest, count = package(folder, encoding, parts, bad)
            commands = {
                "native": [binary, "validate", manifest],
                "native-external": [binary, "validate", manifest, "--external", "--temp-dir", folder],
                "node": ["node", cli, "validate", manifest],
                "node-external": ["node", cli, "validate-external", manifest, "--temp-dir", folder],
            }
            for host, command in commands.items():
                calls += 1
                env = {**os.environ, "PATH": ""} if host.startswith("native") else None
                proc = subprocess.run(command, cwd=folder, env=env, capture_output=True, timeout=30)
                report = json.loads(proc.stdout or proc.stderr)
                if bad:
                    message = report.get("message") or report.get("error") or ""
                    ok = (proc.returncode == 2 and report.get("ok") is False and bad in message
                          and encoding.lower().replace("-", "") in message.lower().replace("-", ""))
                else:
                    ok = (proc.returncode == 0 and report.get("ok") is True and report.get("errors") == []
                          and report.get("resources") == [dict(name="ports", rows=count)])
                if not ok:
                    failures.append(f"{encoding}/{case} {host} exit={proc.returncode} {str(report)[:250]}")
        hidden = ".input/incoming.csv"
        (folder / ".input").mkdir()
        (folder / hidden).write_bytes(b"\xfe\xff\x00A")
        manifest.write_text(json.dumps(dict(resources=[dict(name="ports", path=hidden,
            encoding="utf-16-le", dialect=dict(header=False),
            schema=dict(fields=[dict(name="name", type="string")]))])), encoding="utf8")
        for cmd in ([binary, "validate", manifest], [binary, "validate", manifest, "--external"],
                    ["node", cli, "validate", manifest]):
            calls += 1
            proc = subprocess.run([*cmd, "--bind-hidden", hidden], cwd=folder, capture_output=True, timeout=30)
            if proc.returncode != 2 or hidden.encode() not in proc.stderr or b"__mf_bound__" in proc.stderr:
                failures.append(f"Expected original bound path on failure, got {proc.stderr[:240]}")
    if failures:
        raise SystemExit("\n".join(failures) + f"\n{len(failures)}/{calls} UTF-16 checks failed")
    print(f"PASS  {calls} UTF-16 byte order checks across four CLI paths")


def snapshot(cli, baseline=None):
    from test_index_rowrule_migration import index

    with tempfile.TemporaryDirectory(prefix="utf16-index-") as tmp:
        root = Path(tmp)
        manifest = root / "datapackage.json"
        db = root / "inventory.db"
        target, incoming = root / "target.csv", root / "incoming.csv"
        def save(encoding):
            manifest.write_text(json.dumps(dict(resources=[
                dict(name="target", path=target.name, encoding=encoding,
                     schema=dict(fields=[dict(name="id", type="string")])),
                dict(name="incoming", path=incoming.name, encoding="utf-16",
                     schema=dict(fields=[dict(name="ref", type="string")], foreignKeys=[
                         dict(fields="ref", reference=dict(resource="target", fields="id"))]))
            ])), encoding="utf-8")
        little = "\ufeffid\r\n港口\r\n".encode("utf-16le")
        big = "\ufeffid\r\n港口\r\n".encode("utf-16be")
        incoming.write_bytes("\ufeffref\r\n港口\r\n".encode("utf-16be"))
        save("utf-16le")
        target.write_bytes(little)
        if baseline:
            old = root / "old.db"
            assert index(baseline, "build", manifest, old, "target", "id")["ok"]
            assert index(cli, "verify", old)["ok"]
            for op in ("update", "validate"):
                assert "build a new index" in index(cli, op, manifest, old, code=2)["error"]
        assert index(cli, "build", manifest, db, "target", "id")["ok"]
        assert index(cli, "validate", manifest, db)["resources"] == [{"name":"incoming", "rows":1}]
        target.write_bytes(big)
        assert "target.csv" in index(cli, "update", manifest, db, code=2)["error"]
        assert index(cli, "verify", db)["revision"] == 1
        save("utf-16")
        fresh = root / "fresh.db"
        assert index(cli, "build", manifest, fresh, "target", "id")["ok"]
        assert index(cli, "validate", manifest, fresh)["ok"]
        target.write_bytes(little)
        assert index(cli, "update", manifest, fresh)["revision"] == 2
        assert index(cli, "validate", manifest, fresh)["ok"]
        print("PASS  UTF-16 indexed target, rollback and incoming keys")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--baseline-cli", type=Path)
    parser.add_argument("--cli", type=Path, default=Path(__file__).with_name("cli.mjs"))
    options = parser.parse_args()
    if not (options.binary or options.baseline_cli):
        parser.error("supply --binary for validation or --baseline-cli for snapshot migration")
    if options.binary:
        run(options.binary.resolve(), options.cli.resolve())
    snapshot(options.cli.resolve(), options.baseline_cli)
