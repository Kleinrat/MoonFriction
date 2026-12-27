"""Compare a tagged release with installed files, then exercise its two public CLIs."""
import argparse
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from zipfile import BadZipFile, ZipFile

from build_native import platform_name, version as module_version
from distribution_cases import require
from distribution_exchange import exchange


ROOT = Path(__file__).resolve().parents[1]
API = "_build/js/release/build/src/api/api.js"
PACKAGE = "Kleinrat/frictionless"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def names(archive):
    files = set()
    for entry in archive.infolist():
        name = entry.filename
        parts = name.split("/")
        require(name not in files and not any(part in ("", ".", "..") for part in parts)
                and "\\" not in name and ":" not in name and entry.orig_filename == name
                and stat.S_IFMT(entry.external_attr >> 16) in (0, stat.S_IFREG),
                f"Duplicate or unsafe ZIP member: {name}")
        files.add(name)
    return files


def same_files(expected, actual, channel):
    require(expected == actual,
            f"{channel}: missing {sorted(expected - actual)[:4]}, extra {sorted(actual - expected)[:4]}")


def tagged_files(release, commit):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)

    tag = f"refs/tags/v{release}"
    sha = git("rev-parse", "--verify", tag + "^{commit}").decode().strip()
    require(not commit or sha == commit, f"Tag v{release} resolves to {sha}, expected {commit}")
    tracked, excluded = {}, []
    for item in git("ls-tree", "-rz", sha).split(b"\0"):
        if not item:
            continue
        attrs, raw_name = item.split(b"\t", 1)
        name = raw_name.decode("utf-8")
        if name.startswith(".github/") or name in (".gitignore", ".moonignore", ".gitattributes"):
            excluded.append(name)
            continue
        mode, kind, oid = attrs.decode().split()
        require(kind == "blob" and mode in ("100644", "100755"), f"Unexpected Git entry: {name}")
        tracked[name] = (int(mode, 8) & 0o777, oid)
    return sha, tracked, excluded


def registry_record(index, release):
    text = index.read_text(encoding="utf-8")
    try:
        records = [json.loads(text)]
    except json.JSONDecodeError:
        records = [json.loads(line) for line in text.splitlines() if line.strip()]
    entries = [r for r in records if r.get("name") == PACKAGE and r.get("version") == release]
    require(len(entries) == 1 and entries[0].get("yanked") is False and entries[0].get("license") == "MIT",
            f"Expected one active MIT record for {PACKAGE}@{release}")
    return entries[0]


def compare_files(source, registry, installed, tracked, release):
    require(installed.is_dir() and not installed.is_symlink(), "Expected a real installation directory")
    require(module_version(installed) == release, "Installed version mismatch")
    actual = set()
    for path in installed.rglob("*"):
        name = path.relative_to(installed).as_posix()
        require(not path.is_symlink(), f"Link in installed tree: {name}")
        if not path.is_dir():
            require(path.is_file(), f"Unexpected installation entry: {name}")
            actual.add(name)
    same_files(set(tracked), actual, "installed")
    differences = []
    with ZipFile(source) as github, ZipFile(registry) as mooncakes:
        same_files(set(tracked), names(github), "source ZIP")
        same_files(set(tracked), names(mooncakes), "registry ZIP")
        for name, (mode, oid) in tracked.items():
            data = github.read(name)
            # Match the Git object, independent of local edits or checkout line endings.
            blob = b"blob " + str(len(data)).encode() + b"\0" + data
            require(hashlib.new("sha1" if len(oid) == 40 else "sha256", blob).hexdigest() == oid,
                    f"Source ZIP differs from tag: {name}")
            require(data == mooncakes.read(name), f"Registry ZIP differs from tag: {name}")
            require(data == (installed / name).read_bytes(), f"Installed file differs from tag: {name}")
            a = (github.getinfo(name).external_attr >> 16) & 0o777
            b = (mooncakes.getinfo(name).external_attr >> 16) & 0o777
            if mode != a or mode != b:
                differences.append(dict(path=name, git=oct(mode), github_zip=oct(a), mooncakes_zip=oct(b)))
    return dict(source_file_count=len(tracked), content_mismatches=[], mode_differences=differences)


def unpack_clients(assets, temp):
    binary = temp / ("moonfriction.exe" if os.name == "nt" else "moonfriction")
    with ZipFile(assets["native"]) as archive:
        entry = "MoonFriction/" + binary.name
        require(entry in names(archive), "Missing native executable")
        binary.write_bytes(archive.read(entry))
        binary.chmod(0o755)
    js = temp / "js"
    with ZipFile(assets["transit-replay"]) as archive, ZipFile(assets["source"]) as source:
        members = names(archive)
        require({API, "scripts/cli.mjs", "package.json", "moon.mod"} <= members, "Incomplete JS package")
        # Copy only known code paths. The compiled API is generated, not a Git blob.
        for name in members:
            if name not in (API, "package.json", "moon.mod") and not name.startswith("scripts/"):
                continue
            data = archive.read(name)
            if name != API:
                require(data == source.read(name), f"Offline JS package differs from source: {name}")
            target = js / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
    return binary, js


def released_assets(args, temp, release):
    folder = args.assets or temp
    target = platform_name()
    assets = {key: folder / f"MoonFriction-{release}-{suffix}.zip" for key, suffix in
              (("source", "source"), ("native", "native-" + target), ("transit-replay", "transit-replay"))}
    manifest = folder / "SHA256SUMS.txt"
    if args.download:
        base = f"https://github.com/Kleinrat/MoonFriction/releases/download/v{release}/"
        for file in [manifest, *assets.values()]:
            subprocess.run(["curl", "--proto", "=https", "--proto-redir", "=https", "-fsSL", "--retry", "3",
                            "--max-time", "180", "-o", file, base + file.name], check=True)
    if args.checksums_sha256:
        require(digest(manifest) == args.checksums_sha256, "SHA256SUMS.txt digest mismatch")
    expected = {}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        checksum, sep, name = line.partition("  ")
        require(sep and re.fullmatch("[0-9a-f]{64}", checksum) and name not in expected,
                f"Invalid checksum entry: {line[:100]}")
        expected[name] = checksum
    for path in assets.values():
        require(expected.get(path.name) == digest(path), f"Release asset checksum mismatch: {path.name}")
    return assets, {path.name: expected[path.name] for path in assets.values()} | {manifest.name: digest(manifest)}


def install(temp, release):
    folder = temp / "consumer"
    folder.mkdir()
    (folder / "moon.mod").write_text('name = "verify/moonfriction"\nversion = "0.0.1"\n', encoding="utf-8")
    (folder / "moon.pkg").write_text('import { "Kleinrat/frictionless/src/core" }\n', encoding="utf-8")
    for command in [["moon", "update"], ["moon", "add", PACKAGE + "@" + release], ["moon", "check", "--target", "js"]]:
        subprocess.run(command, cwd=folder, check=True, stdout=sys.stderr)
    return folder / ".mooncakes" / PACKAGE


def public_clients(args, temp, release):
    sha, tracked, excluded = tagged_files(release, args.commit)
    assets, checksums = released_assets(args, temp, release)
    installed = args.installed or install(temp, release)
    home = Path(os.environ.get("MOON_HOME", Path.home() / ".moon")) / "registry"
    registry = args.registry_zip or home / "cache" / PACKAGE / f"{release}.zip"
    index = args.registry_index or home / "index/user" / (PACKAGE + ".index")
    record = registry_record(index, release)
    require(record["checksum"] == digest(registry), "Registry ZIP checksum mismatch")
    files = compare_files(assets["source"], registry, installed, tracked, release)
    evidence = dict(commit=sha, git_omitted=excluded, release_sha256=checksums,
                    registry_sha256=record["checksum"], **files)
    binary, js = unpack_clients(assets, temp)
    return binary, js, evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--assets", type=Path, help="Release ZIPs and SHA256SUMS.txt, offline")
    source.add_argument("--download", action="store_true", help="Fetch public attachments and install if needed")
    source.add_argument("--binary", type=Path, help="Test a local build only, with this checkout's compiled JS")
    parser.add_argument("--version", default=module_version(ROOT), help="Public release, default from moon.mod")
    parser.add_argument("--commit", help="Also require this exact full Git SHA for the release tag")
    parser.add_argument("--installed", type=Path, help="Installed .mooncakes/Kleinrat/frictionless directory")
    parser.add_argument("--registry-index", type=Path, help="Mooncakes .index or one index record as JSON")
    parser.add_argument("--registry-zip", type=Path, help="Archive from the Moon package cache")
    parser.add_argument("--checksums-sha256", help="Pin the release checksum manifest independently")
    parser.add_argument("--quick", action="store_true", help="One descriptor per family")
    args = parser.parse_args()
    if args.assets and not args.installed:
        parser.error("--assets requires --installed for offline verification")
    if args.binary and (args.installed or args.registry_index or args.registry_zip or args.commit
                        or args.checksums_sha256 or args.version != module_version(ROOT)):
        parser.error("--binary only checks this build, omit public release options")
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.version), "Expected a release version x.y.z")
    require(version("frictionless") == "5.21.0", "Install scripts/requirements-reference.txt")
    with tempfile.TemporaryDirectory(prefix="moonfriction-distribution-") as work:
        temp = Path(work).resolve()
        if args.binary:
            binary, js, channels = args.binary.resolve(), ROOT, None
        else:
            binary, js, channels = public_clients(args, temp, args.version)
        actual = subprocess.check_output([binary, "--version"], text=True, timeout=10).strip()
        require(actual == "moonfriction " + args.version, "Wrong native version: " + actual)
        require(module_version(js) == args.version, "Wrong JS package version")
        report = dict(version=args.version, mode="candidate" if args.binary else "release",
                      quick=args.quick, channels=channels, binary_sha256=digest(binary), api_sha256=digest(js / API),
                      node=subprocess.check_output(["node", "--version"], text=True).strip(),
                      python=sys.version.split()[0], frictionless=version("frictionless"))
        report["exchange"] = exchange(binary, js / "scripts/cli.mjs", temp, args.quick)
        print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, BadZipFile, subprocess.SubprocessError) as error:
        sys.exit(f"Distribution verification failed: {error}")
