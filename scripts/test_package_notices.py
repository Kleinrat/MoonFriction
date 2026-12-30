"""Verify distributed texts and browser payloads against the release checkout and locked npm install."""
import argparse
from base64 import b64encode
from hashlib import sha256
from html import escape
from pathlib import Path
import re
from zipfile import ZipFile

from browser_sqlite import DIGESTS, SQL, check_sqlite
from package_notices import MANIFEST, NOTICES, PREFIX, ROOT, manifest, notices

NPM = ROOT / "tests/browser/node_modules"
DOCS = ["NOTICE.md", "docs/DATA-SOURCES.md", "docs/SOFTWARE-NOTICES.md"]
APACHE = "third_party/NyaCSV-APACHE-2.0.txt"
UNICODE = "third_party/unicode/LICENSE"
CORE = ["action/notices/moonbit-core-LICENSE", "action/notices/moonbit-core-NOTICE"]
WASM = ["third_party/sql.js/compiler-rt-LICENSE", "third_party/emscripten-LICENSE", "third_party/musl-COPYRIGHT"]
JS = ["LICENSE", UNICODE, APACHE, *CORE]
WEB_FILES = {"papaparse.min.js": NPM / "papaparse/papaparse.min.js", "sql-wasm.js": SQL / "sql-wasm.js",
             "sql-wasm.wasm": SQL / "sql-wasm.wasm"}
WEB_NOTICES = {"sql.js-AUTHORS": SQL / "AUTHORS", "PapaParse-LICENSE": NPM / "papaparse/LICENSE",
               "sql.js-LICENSE": SQL / "LICENSE"}


def check(ok, name):
    if not ok:
        raise ValueError(f"Missing or changed notice or component: {name}")


def same(raw, source):
    original = (ROOT / source).read_bytes()
    check(raw.replace(b"\r\n", b"\n") == original.replace(b"\r\n", b"\n"), source)


def document(raw, name):
    # Portable packages rewrite local Markdown destinations to match each ZIP.
    def prose(text):
        return re.sub(r"\]\((?!https?://(?!github.com/Kleinrat/MoonFriction/))[^)\s]+\)", "]()", text)
    check(prose(raw.decode()) == prose((ROOT / name).read_text(encoding="utf-8")), name)


def check_page(path, corrections):
    body = path.read_bytes()
    sources = [ROOT / f for f in [*JS, *DOCS]]
    if corrections:
        sources.extend(ROOT / f for f in WASM)
        check_sqlite()
        sources.extend(WEB_NOTICES.values())
        sources.extend((ROOT / "examples/corrections").glob("*/DATA-LICENSE"))
        for name in WEB_FILES.values():
            check(body.count(b64encode(name.read_bytes())) == 1, name)
    else:
        sources.extend(ROOT / "examples/row-rules" / f for f in ("NOTICE.md", "MoonRainflow-LICENSE.txt"))
    for source in sources:
        text = escape(source.read_text(encoding="utf-8")).encode()
        check(text and text in body, source)
    print("Verified", path.name, "corrections" if corrections else "trial")


def check_pages(folder):
    check_page(folder / "index.html", False)
    check_page(folder / "corrections/index.html", True)
    austria = folder / "austria"
    check(not list(austria.rglob("*.csv*")), "Austria raw feed must stay upstream")
    for target, name in {**WEB_FILES, **WEB_NOTICES}.items():
        check((austria / target).read_bytes() == name.read_bytes(), target)
    for name in ["LICENSE", *CORE, *WASM, "examples/austria-correction/DATA-LICENSE"]:
        same((austria / Path(name).name).read_bytes(), name)
    for target, name in (("Unicode-LICENSE", UNICODE), ("NyaCSV-LICENSE", APACHE), ("moonschema-LICENSE", APACHE)):
        same((austria / target).read_bytes(), name)
    for name in DOCS:
        document((austria / Path(name).name).read_bytes(), name)
    print("Verified Austria browser notices and JS/Wasm")


def check_bundle(archive, kind):
    with ZipFile(archive) as z:
        check(len(z.namelist()) == len(set(z.namelist())), archive)
        if kind in NOTICES:
            for name, value in notices(kind).items():
                check(z.read(name) == value, name)
            if kind == "quality-evidence":
                check(z.read(MANIFEST) == manifest({n: z.read(n) for n in z.namelist()}), MANIFEST)
            return
        base = "" if kind in ("source", "transit-replay") else "MoonFriction/"
        check(not any(n.startswith(base + "examples/austria-correction/") and ".csv" in n
                      for n in z.namelist()), "Austria raw feed must stay upstream")
        for name in DOCS:
            document(z.read(base + name), name)
        same(z.read(base + "LICENSE"), "LICENSE")
        for sample in ("datapackage.json", "events.csv"):
            name = "examples/frictionless-import/" + sample
            same(z.read(base + name), name)
        if kind.startswith("native-"):
            for name in CORE + ["third_party/simdutf-LICENSE", "third_party/frictionless-LICENSE"]:
                same(z.read(base + "notices/" + Path(name).name), name)
            for target, name in (("Unicode", UNICODE), ("Go", "third_party/go-LICENSE"),
                                 ("moonbit-community-NyaCSV", APACHE), ("moonbitstack-moonschema", APACHE)):
                same(z.read(base + "notices/" + target + "-LICENSE"), name)
            for dep in ("base64", "md5", "sha256"):
                raw = z.read(base + "notices/gmlewis-" + dep + "-LICENSE").replace(b"\r\n", b"\n")
                check(sha256(raw).hexdigest() == "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4", dep)
            document(z.read(base + "examples/pair-audit/README.md"), "examples/pair-audit/README.md")
            return
        for name in [UNICODE, APACHE, "third_party/frictionless-LICENSE", "examples/openflights/DATA-LICENSE"]:
            same(z.read(base + name), name)
        for name in CORE:
            target = "third_party/" + Path(name).name if kind == "windows-x64" else name
            same(z.read(base + target), name)
        for name in DIGESTS:
            rel = base + "third_party/sql.js/" + name
            if kind == "source":
                check(z.read(rel) == (SQL / name).read_bytes(), rel)
            else:
                check(rel not in z.namelist(), rel)
        if kind != "source":
            same(z.read(base + "third_party/moonschema-LICENSE"), APACHE)
        else:
            for name in ["action/NOTICE.md", "third_party/go-LICENSE", "third_party/simdutf-LICENSE", *WASM]:
                same(z.read(name), name)
        if kind == "windows-x64":
            license_text = z.read(base + "runtime/LICENSE")
            check(all(word in license_text for word in [b"Node.js", b"OpenSSL", b"V8", b"ICU", b"Permission is hereby granted"]), kind)
        if kind in ("windows-x64", "source"):
            same(z.read(base + "examples/row-rules/MoonRainflow-LICENSE.txt"), "examples/row-rules/MoonRainflow-LICENSE.txt")
            document(z.read(base + "examples/row-rules/NOTICE.md"), "examples/row-rules/NOTICE.md")
        if kind in ("transit-replay", "source"):
            for name in ["examples/iris-correction/COPYING", "examples/public-watch/DATA-LICENSE",
                         "examples/corrections/austria/DATA-LICENSE", "examples/corrections/austria/licensed-2022.csv"]:
                same(z.read(name), name)


def check_assets(folder):
    kinds = [*NOTICES, "source", "windows-x64", "transit-replay",
             "native-windows-x64", "native-linux-x64", "native-macos-arm64"]
    for kind in kinds:
        path = folder / (PREFIX + kind + ".zip")
        check_bundle(path, kind)
        print("Verified", path.name)
    for name in ("trial", "corrections"):
        check_page(folder / (PREFIX + name + ".html"), name == "corrections")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--pages", type=Path)
    choice.add_argument("--assets", type=Path)
    args = parser.parse_args()
    if args.pages:
        check_pages(args.pages)
    else:
        check_assets(args.assets)
