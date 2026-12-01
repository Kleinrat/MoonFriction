"""Reproduce the MoonRainflow export CI check and its one-cell negative control."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def checkout(root, repo, commit):
    target = root / repo.split("/")[1]
    subprocess.run(["git", "init", "--quiet", str(target)], check=True)
    subprocess.run(["git", "fetch", "--quiet", "--depth=1", "https://github.com/" + repo + ".git", commit],
                   cwd=target, check=True)
    subprocess.run(["git", "checkout", "--quiet", "--detach", commit], cwd=target, check=True)
    return target


def generate(repo, path, *options):
    with path.open("wb") as output:
        subprocess.run(["node", "cmd/rainflow.mjs", *options, "examples/mathworks-nine.txt"],
                       cwd=repo, stdout=output, check=True)


def validate(cli, schema, path, expected_status, expected_rows):
    process = subprocess.run(["node", str(cli), "validate-stream", str(schema), str(path)],
                             capture_output=True, encoding="utf-8")
    if process.returncode != expected_status:
        raise ValueError(f"{path.name}: exit {process.returncode}\n{process.stdout}\n{process.stderr}")
    report = json.loads(process.stdout)
    if not report["complete"] or report["rows"] != expected_rows or report["ok"] != (expected_status == 0):
        raise ValueError(report)
    if expected_status == 0 and (report["error_count"] or report["errors"]):
        raise ValueError(report)
    return report


def replay(root):
    producer_sha = "48d559a4e6b729ffcb212dc6fc20f9785070df7d"
    validator_sha = "c2f640916f31ca87d3c07f0f266eaea86bbab12e"
    producer = checkout(root, "Kleinrat/MoonRainflow", producer_sha)
    validator = checkout(root, "Kleinrat/MoonFriction", validator_sha)
    subprocess.run(["moon", "build", "--target", "js", "--release", "cmd/bridge", "--deny-warn"],
                   cwd=producer, stdout=sys.stderr, check=True)
    subprocess.run(["moon", "update"], cwd=validator, stdout=sys.stderr, check=True)
    subprocess.run(["moon", "build", "src/api", "--target", "js", "--release"], cwd=validator, stdout=sys.stderr, check=True)
    schema = producer / "examples/cycles.schema.json"
    cli = validator / "scripts/cli.mjs"
    cycles, empty = root / "cycles.csv", root / "no-cycles.csv"
    generate(producer, cycles)
    generate(producer, empty, "--min-range", "10")
    with cycles.open(encoding="utf-8", newline="") as stream:
        original = stream.read()
    # Git can convert fixture line endings on checkout; compare the original records.
    if original.splitlines() != (producer / "examples/mathworks-nine.cycles.csv").read_text().splitlines():
        raise ValueError("Exporter disagrees with the upstream fixture")
    normal = validate(cli, schema, cycles, 0, 7)
    no_cycles = validate(cli, schema, empty, 0, 0)
    lines = original.splitlines(keepends=True)
    if lines[3] != "4,5,4,1,2\n":
        raise ValueError("The negative control requires the original full-cycle record at line 4")
    lines[3] = "4,5,4,1,3\n"
    with cycles.open("w", encoding="utf-8", newline="") as stream:
        stream.writelines(lines)
    rejected = validate(cli, schema, cycles, 1, 7)
    if rejected["error_count"] != 1 or len(rejected["errors"]) != 1:
        raise ValueError(rejected)
    error = rejected["errors"][0]
    if (error["code"], error["row"], error["field"], error["source"]) != (
            "enum", 3, "half_units", {"path": "cycles.csv", "startLine": 4, "endLine": 4}):
        raise ValueError(error)
    return {"producer_commit": producer_sha, "validator_commit": validator_sha,
            "normal": normal, "header_only": no_cycles, "negative_control": rejected}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="moonrainflow-replay-") as directory:
        print(json.dumps(replay(Path(directory)), indent=2))
