"""Compile the standalone MoonBit host with local sources or check its published dependency."""
import argparse
from package_docs import markdown, source_inventory
import hashlib
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEPENDENCIES = {
    "gmlewis/sha256": "0.18.3", "gmlewis/md5": "0.20.3", "gmlewis/base64": "0.16.15",
    "moonbitstack/moonschema": "0.2.0", "moonbit-community/NyaCSV": "0.3.4",
}


def version(module):
    found = re.search(r'^version\s*=\s*"([^"]+)"', (module / "moon.mod").read_text(encoding="utf-8"), re.M)
    if not found:
        raise ValueError(f"Missing module version in {module}")
    return found[1]


def platform_name():
    target = (platform.system(), platform.machine().lower())
    if target in (("Windows", "amd64"), ("Windows", "x86_64")):
        return "windows-x64"
    if target == ("Darwin", "arm64"):
        return "macos-arm64"
    if target == ("Linux", "x86_64"):
        return "linux-x64"
    raise ValueError(f"No release package defined for {target}")


def compile_host(work, registry, sources):
    release = version(ROOT)
    host = work / "host"
    host.mkdir()
    for file in sources.values():
        if file.parent == ROOT / "native" and (file.suffix in (".mbt", ".mbti", ".c") or file.name in ("moon.pkg", "moon.mod")):
            shutil.copyfile(file, host / file.name)
    manifest = (host / "moon.mod").read_text(encoding="utf-8")
    if version(host) != release or f'"Kleinrat/frictionless@{release}"' not in manifest:
        raise RuntimeError("Update the native module and dependency together with moon.mod")
    members = ["host"]
    if not registry:
        members.append("library")
        copy = work / "library"
        copy.mkdir()
        shutil.copyfile(sources["moon.mod"], copy / "moon.mod")
        for key, path in sources.items():
            if key.startswith("src/"):
                (copy / key).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, copy / key)
    (work / "moon.work").write_text("members = [\n" + "".join("  " + json.dumps(m) + ",\n" for m in members) + "]\n", encoding="utf-8")
    # The executable is a separate module, outside the root library test run.
    for cmd in [
        ["fmt", "--check"],
        ["check", ".", "--target", "native"],
        ["test", ".", "--target", "native", "--release"],
        ["build", ".", "--target", "native", "--release"],
    ]:
        subprocess.run(["moon", *cmd], cwd=host, check=True)
    modules = work / ".mooncakes"
    for name, expected in DEPENDENCIES.items():
        if version(modules / name) != expected:
            raise RuntimeError("Review dependency version and notices for " + name)
    lib = modules / "Kleinrat/frictionless"
    if registry and version(lib) != release:
        raise RuntimeError("Wrong public library version")
    if not registry and lib.exists():
        raise RuntimeError("Local sources were shadowed by a registry copy")
    candidates = list((work / "_build/native/release/build").rglob("frictionless_native.exe"))
    if len(candidates) != 1:
        raise RuntimeError(f"Expected exactly one release binary, found {candidates}")
    binary, = candidates
    if subprocess.check_output([binary, "--version"]).decode().strip() != "moonfriction " + release:
        raise RuntimeError("Binary version mismatch")
    return binary


def package(work, dest, registry):
    label = platform_name()
    release = version(ROOT)
    sources = source_inventory(ROOT)
    binary = compile_host(work, registry, sources)
    name = "moonfriction.exe" if label.startswith("windows") else "moonfriction"
    output = dest / f"MoonFriction-{release}-native-{label}.zip"
    files = {name: binary, "README.md": sources["native/README.md"], "LICENSE": sources["LICENSE"],
             "NOTICE.md": sources["NOTICE.md"], "notices/Go-LICENSE": sources["third_party/go-LICENSE"],
             "notices/Unicode-LICENSE": sources["third_party/unicode/LICENSE"],
             "notices/frictionless-LICENSE": sources["third_party/frictionless-LICENSE"],
             "notices/simdutf-LICENSE": sources["third_party/simdutf-LICENSE"]}
    for doc in ("docs/DATA-SOURCES.md", "docs/SOFTWARE-NOTICES.md", "examples/pair-audit/README.md"):
        files[doc] = sources[doc]
    for key in ("LICENSE", "NOTICE"):
        files["notices/moonbit-core-" + key] = sources["action/notices/moonbit-core-" + key]
    for dep in DEPENDENCIES:
        files["notices/" + dep.replace("/", "-") + "-LICENSE"] = work / ".mooncakes" / dep / "LICENSE"
    for sample in ("datapackage.json", "events.csv"):
        key = "examples/frictionless-import/" + sample
        files[key] = sources[key]
    for sample in ("stations.csv","stations.schema.json"):
        key = "examples/producer/" + sample
        files[key] = sources[key]
    for key, item in sources.items():
        if item.parent == ROOT / "examples/shop" and item.suffix in (".csv", ".json"):
            files[key] = item
        if key.startswith(("examples/csv-trace/", "examples/csv-versions/", "examples/csv-lineage/")):
            if item.suffix == ".csv" or item.name == "plan.json":
                files[key] = item
    for file in ("prior.csv", "fixed.csv", "goals.csv", "goalscorers.json", "change.json"):
        files["examples/pair-audit/" + file] = sources["examples/pair-audit/" + file]
    for example in ("before-airports.csv", "after-airports.csv", "before-runways.csv", "after-runways.csv", "extracts.json"):
        key = "examples/holdout/delivery/" + example
        files[key] = sources[key]
    dest.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as out:
        for key, source in sorted(files.items()):
            info = zipfile.ZipInfo("MoonFriction/" + key)
            info.create_system = 3
            info.external_attr = (0o100755 if key == name else 0o100644) << 16
            payload = markdown(ROOT, key, files, release, sources).encode() if key.endswith(".md") else source.read_bytes()
            out.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED)
    print(json.dumps({"archive": output.name, "files": len(files), "platform": label, "version": release,
                      "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
                      "library": "registry" if registry else "source", "dependencies": DEPENDENCIES}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--registry", action="store_true", help="Require the released library from Mooncakes")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mf-native-") as temp:
        package(Path(temp), options.output.resolve(), options.registry)
