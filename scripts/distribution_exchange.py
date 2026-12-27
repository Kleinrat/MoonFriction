"""Validate generated packages with the actual native and JS delivery programs."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess

from distribution_cases import cases, reference, require


HOSTS = ("native", "native-external", "node", "node-external")
SHORT_READ = Path(__file__).resolve().with_name("distribution_one_byte.mjs")


def matches(case, code, report):
    expect = case.expected
    if isinstance(expect, int):
        return (code == 0 and report.get("ok") is True and report.get("errors") == []
                and report.get("resources") == [dict(name="ports", rows=expect)])
    if report.get("ok") is not False:
        return False
    message = report.get("message") or report.get("error") or ""
    if expect.startswith("bom:"):
        return code == 2 and expect[4:] in message and "Byte order mark contradicts" in message
    if expect == "malformed":
        return code == 2 and "part-2.csv" in message
    errors = report.get("errors") or []
    if code != 1 or len(errors) != 1:
        return False
    error = errors[0]
    if expect == "duplicate":
        return (error.get("code") == "primary-key-duplicate" and error.get("row") == 2
                and error.get("source") == dict(path="part-2.csv", startLine=2, endLine=2)
                and error.get("firstOccurrence") == dict(path="part-1.csv", startLine=2, endLine=2))
    field = "dialect.$schema" if case.path.parent.name == "negative-profile" else "dialect"
    return expect == "unsupported" and error.get("code") == "unsupported" and error.get("field") == field


def check_export(case, destination):
    if case.rows is None:
        require(not destination.exists(), f"{case.name}: rejected export left an output")
        return
    manifest = destination / "datapackage.json"
    require(json.loads(manifest.read_bytes()) == json.loads(case.path.read_bytes()),
            f"{case.name}: descriptor changed on export")
    for source in case.path.parent.glob("*.csv"):
        require(source.read_bytes() == (destination / source.name).read_bytes(),
                f"{case.name}: CSV bytes changed on export")
    require(reference(manifest)[1] == case.rows, f"{case.name}: reference rows changed after export")


def probe(case, mode, binary, cli, temp):
    env = os.environ.copy()
    if mode.startswith("native"):
        env["PATH"] = ""
        command = [binary, "validate", case.path]
        if mode == "native-external":
            command.extend(["--external", "--temp-dir", temp])
    elif mode == "reverse":
        destination = temp / ("export-" + case.path.parent.name)
        command = ["node", cli, "export", case.path, destination]
    elif mode == "node":
        command = ["node", cli, "validate", case.path]
    else:
        command = ["node"]
        if mode == "one-byte":
            counter = temp / (case.name.replace("/", "-") + ".count")
            env["MF_SHORT_READ_COUNT"] = str(counter)
            command.extend(["--import", SHORT_READ.as_uri()])
        command.extend([cli, "validate-external", case.path, "--temp-dir", temp])
    process = subprocess.run(command, cwd=case.path.parent, env=env, capture_output=True, timeout=30)
    raw = process.stdout or process.stderr
    try:
        report = json.loads(raw)
    except ValueError as error:
        raise ValueError(f"{case.name} {mode}: invalid JSON {raw[:200]!r}") from error
    require(matches(case, process.returncode, report),
            f"{case.name} {mode}: expected {case.expected}, exit {process.returncode}, {str(report)[:300]}")
    if mode == "reverse":
        check_export(case, destination)
    if mode == "one-byte":
        count = int(counter.read_text(encoding="utf-8"))
        if isinstance(case.expected, int) or case.expected == "duplicate":
            require(count == sum(p.stat().st_size for p in case.path.parent.glob("*.csv")),
                    f"{case.name}: incomplete one-byte reads")
        elif case.expected != "unsupported":
            require(count > 0, f"{case.name}: CSV stream was never read")
    return dict(case=case.name, mode=mode, exit=process.returncode, report=report)


def exchange(binary, cli, temp, quick):
    fixtures = temp / "fixtures"
    fixtures.mkdir()
    suite = cases(fixtures, quick)
    tasks = [(case, mode) for case in suite for mode in HOSTS]
    tasks.extend((case, "reverse") for case in suite if case.reverse)
    tasks.extend((case, "one-byte") for case in suite if case.family not in ("flat", "chunk"))
    groups = Counter(case.family for case in suite)
    modes = Counter(mode for _, mode in tasks)
    counts = (len(suite), modes["reverse"], modes["one-byte"])
    require(counts == ((11, 5, 9) if quick else (78, 34, 60)), f"Unexpected matrix size {counts}")
    with ThreadPoolExecutor(max_workers=4) as pool:
        reports = list(pool.map(lambda pair: probe(*pair, binary, cli, temp), tasks))
    fingerprint = hashlib.sha256(json.dumps(reports, sort_keys=True).encode()).hexdigest()
    return dict(descriptors=len(suite), groups=groups, checks=modes, results_sha256=fingerprint)
