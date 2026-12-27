"""Run with Python 3.12 and Frictionless: python scripts/test_exchange_replay.py --binary PATH."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

import test_native_exchange as exchange
from exchange_writers import check


def exercise(opts, root):
    def reject(report, reason):
        try:
            exchange.replay(opts, root, report)
        except ValueError as error:
            check(reason in str(error), error)
            return
        raise AssertionError(f"expected a replay failure containing {reason!r}")

    # Keep the real date reduction. Simulate both native modes overlooking a
    # separate hidden-directory violation, which has no reduced witness.
    run = exchange.run
    calls = []

    def overlook_hidden(opts, host, manifest, payload, records, protocol=None):
        errors = run(opts, host, manifest, payload, records, protocol)
        if json.loads(manifest.read_bytes())["resources"][0]["path"] == ".hidden/data.csv":
            check([e["code"] for e in errors] == ["descriptor"], errors)
            calls.append(host)
            return []
        return errors

    with patch.object(exchange, "run", overlook_hidden):
        report = json.loads(json.dumps(exchange.suite(opts, root)))
        check([w["case"] for w in report["reduced"]] == ["full-date"], report)
        check(len(report["unexpected"]) == 2, report)
        calls.clear()
        reject(report, "still failing")
        check(calls == list(exchange.HOSTS), calls)

    check(exchange.replay(opts, root, report) == 3, report)
    check(exchange.replay(opts, root, dict(report, reduced=[])) == 2, report)
    legacy = deepcopy(report)
    for item in legacy["unexpected"]:
        del item["data"], item["input_sha256"]
    check(exchange.replay(opts, root, legacy) == 3, legacy)

    # Reject altered inputs before starting a process or accessing a report path.
    with patch("subprocess.Popen", side_effect=AssertionError("unexpected child process")):
        reject(dict(legacy, inputs_sha256=""), "cannot reproduce legacy inputs")
        changed = deepcopy(report)
        changed["unexpected"][0]["data"][".hidden/data.csv"][0][1] = "changed"
        reject(changed, "cannot reproduce original input")
        for change, reason in [
            (dict(host="./other-program"), "unknown case or host"),
            (dict(data={"../outside.csv": [["1", "changed"]]}), "input paths changed"),
        ]:
            changed = deepcopy(report)
            changed["unexpected"][0].update(change)
            reject(changed, reason)
        check(not (root.parent / "outside.csv").exists(), "wrote outside replay directory")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.set_defaults(reference_python=None, baseline_cli=None)
    args = parser.parse_args()
    args.binary = args.binary.resolve()
    cases = [f for f in exchange.fixtures() if f[0]["name"] in ("full-date", "hidden-directory")]
    with tempfile.TemporaryDirectory() as tmp, patch.object(exchange, "fixtures", lambda: iter(cases)), \
            patch.object(exchange, "HOSTS", ("native", "native-external")):
        directory = Path(tmp) / "replay"
        directory.mkdir()
        exercise(args, directory)
    print("Native exchange replay checks passed")
