"""Complete notices for the three small example ZIPs before signing off their checksums."""
import argparse
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from build_native import ROOT, version

PREFIX = f"MoonFriction-{version(ROOT)}-"
NOTICES = {
    "equipment-demo": ("", "The four CSVs are synthetic MoonFriction examples for comparing "
                      "equipment and loan records before and after correction."),
    "moonbit-receipt": ("moonbit-receipt/", "The data directory contains public-domain excerpts "
                        "from [OurAirports](https://ourairports.com/data/). Source rows and checksums "
                        "are recorded in data/extracts.json. Mooncakes dependencies are installed separately."),
    "quality-evidence": ("evidence/", "The CSV cases are synthetic. Their descriptors include "
                         "output from [Frictionless 5.21.0](https://pypi.org/project/frictionless/5.21.0/) "
                         "(MIT, Open Knowledge Foundation). The reference implementation is installed "
                         "separately. The airport report records results and source revisions for "
                         "[OurAirports](https://ourairports.com/data/) public-domain data."),
}
MANIFEST = "evidence/SHA256SUMS"


def notices(kind):
    base, explanation = NOTICES[kind]
    text = "# MoonFriction\n\nOriginal project materials are covered by the accompanying MIT LICENSE.\n\n"
    return {base + "LICENSE": (ROOT / "LICENSE").read_bytes(),
            base + "NOTICE.md": (text + explanation + "\n").encode()}


def manifest(files):
    return "".join(f"{sha256(files[k]).hexdigest()}  {k.removeprefix('evidence/')}\n"
                   for k in sorted(files) if k != MANIFEST).encode("ascii")


def complete(path, kind):
    if path.is_symlink():
        raise ValueError(f"Unexpected archive link: {path}")
    with ZipFile(path) as archive:
        members = archive.namelist()
        base, _ = NOTICES[kind]
        if len(set(members)) != len(members) or any(not n.startswith(base) for n in members):
            raise ValueError(f"Wrong archive layout: {path}")
        files = {n: archive.read(n) for n in members}
    if kind == "quality-evidence" and files.get(MANIFEST) != manifest(files):
        raise ValueError("Stale evidence checksums before adding notices")
    required = notices(kind)
    for name, value in required.items():
        if name in files and files[name] != value:
            raise ValueError(f"Conflicting {name} in {path}")
    if required.keys() <= files.keys():
        return
    files.update(required)
    if kind == "quality-evidence":
        files[MANIFEST] = manifest(files)
    with TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        with ZipFile(staged, "w") as archive:
            for name, value in sorted(files.items()):
                archive.writestr(ZipInfo(name), value, compress_type=ZIP_DEFLATED)
        staged.replace(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    assets = parser.parse_args().assets
    if (assets / "SHA256SUMS.txt").exists():
        raise SystemExit("Use an unsigned staging directory before generating SHA256SUMS.txt")
    for kind in NOTICES:
        archive = assets / (PREFIX + kind + ".zip")
        complete(archive, kind)
        print("Checked", archive.name)
