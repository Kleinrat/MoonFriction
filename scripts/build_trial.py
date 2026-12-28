"""Build one self-contained CSV trial for GitHub Pages and offline release downloads."""
import argparse
import base64
import hashlib
import html
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def digest(text):
    raw = hashlib.sha256(text.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(raw).decode("ascii") + "'"


def main(output):
    version = re.search(r'^version = "([^"]+)"', (ROOT / "moon.mod").read_text(), re.M)[1]
    core = ROOT / "_build/js/release/build/src/api/api.js"
    if not core.is_file():
        raise SystemExit("Build the MoonBit core first: moon build --target js --release")
    # A data module also works when a downloaded HTML is opened with file://.
    module = "data:text/javascript;base64," + base64.b64encode(core.read_bytes()).decode("ascii")
    sample = ROOT / "examples/iana-tzdb"
    demo = {"csv": (sample / "zones.csv").read_text(encoding="utf-8"),
            "schema": json.loads((sample / "schema.json").read_text(encoding="utf-8"))}
    app = (ROOT / "trial/app.mjs").read_text(encoding="utf-8").replace("@@CORE@@", module)
    app += "\n" + (ROOT / "trial/reconcile.mjs").read_text(encoding="utf-8")
    app = app.replace("@@DEMO@@", json.dumps(demo).replace("<", r"\u003c")).replace("@@VERSION@@", version)
    audit_dir = ROOT / "examples/equipment-audit"
    audit = {key: (audit_dir / file).read_text(encoding="utf-8-sig") for key, file in
             [("master", "master.csv"), ("detail", "loans.csv")]}
    app = app.replace("@@AUDIT@@", json.dumps(audit).replace("<", r"\u003c"))
    cycles = ROOT / "examples/row-rules"
    original = (cycles / "cycles.csv").read_text(encoding="utf-8")
    lines = original.splitlines(keepends=True)
    if lines[3] != "4,5,4,1,2\n":
        raise ValueError("Expected the unchanged upstream MoonRainflow record at physical line 4")
    lines[3] = "4,4,4,1,2\n"
    cycle_example = {"original": original, "changed": "".join(lines),
                     "schema": json.loads((cycles / "cycles.schema.json").read_text(encoding="utf-8"))}
    app += "\n" + (ROOT / "trial/row-rules.mjs").read_text(encoding="utf-8").replace(
        "@@CYCLES@@", json.dumps(cycle_example).replace("<", r"\u003c"))
    transit = ROOT / "examples/transit-replay"
    count_example = {side: (transit / period / "stop_times.txt").read_text(encoding="utf-8")
                     for side, period in [("old", "week-1"), ("new", "missing-stop")]}
    stores = ROOT / "examples/store-counts"
    store_example = {side: (stores / filename).read_text(encoding="utf-8")
                     for side, filename in [("old", "before.csv"), ("new", "after.csv")]}
    order_example = {side: (stores / filename).read_text(encoding="utf-8")
                     for side, filename in [("old", "before-orders.csv"), ("new", "after-orders.csv")]}
    app += "\n" + (ROOT / "trial/counts.mjs").read_text(encoding="utf-8").replace(
        "@@COUNTS@@", json.dumps({"bus": count_example, "stores": store_example, "orders": order_example}).replace("<", r"\u003c"))
    style = (ROOT / "trial/style.css").read_text(encoding="utf-8")
    policy = (f"default-src 'none'; img-src data:; script-src {digest(app)} data:; style-src {digest(style)}; "
              "connect-src 'none'; base-uri 'none'; form-action 'none'")
    notices = ["IANA tzdb 2025b · zone1970.tab (public domain)\nhttps://data.iana.org/time-zones/releases/tzdata2025b.tar.gz"]
    core_dir = Path(os.environ.get("MOON_CORE_OVERRIDE") or
                    Path(os.environ.get("MOON_HOME", Path.home() / ".moon")) / "lib/core")
    for file in [ROOT / "LICENSE", ROOT / "NOTICE.md", ROOT / "docs/SOFTWARE-NOTICES.md",
                 ROOT / "docs/DATA-SOURCES.md", cycles / "NOTICE.md", cycles / "MoonRainflow-LICENSE.txt", ROOT / "third_party/NyaCSV-APACHE-2.0.txt",
                 ROOT / ".mooncakes/moonbitstack/moonschema/LICENSE", ROOT / "third_party/unicode/LICENSE",
                 core_dir / "LICENSE", core_dir / "NOTICE"]:
        notices.append(file.name + "\n" + file.read_text(encoding="utf-8"))
    page = (ROOT / "trial/index.html").read_text(encoding="utf-8")
    for key, value in [("STYLE", style), ("POLICY", html.escape(policy, quote=True)), ("VERSION", version),
                       ("NOTICES", html.escape("\n\n".join(notices))), ("APP", app)]:
        page = page.replace("@@" + key + "@@", value)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(page.encode("utf-8"))
    print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=ROOT / "work/trial/index.html")
    main(parser.parse_args().output)
