"""Pack historical and synthetic cases, MoonBit and independent SQLite into one offline page."""
from base64 import b64encode
from hashlib import sha256
import html
import json
import re

from browser_sqlite import SQL, check_sqlite
from build_trial import digest
from replay_corrections import CASES, LOCK, ROOT, SCOPE

LABELS = {
    "population": "人口统计 · 数值归零", "timetable": "合成时刻表 · 删去三站",
    "austria": "足球赛果 · 补回比赛", "trade": "原油出口 · 两项指标",
    "weather": "日均气温 · 小数截断", "geography": "行政区划 · 年份错用",
    "transit": "铁路车站 · 字段错列", "sports": "赛车积分 · 赛后更正",
}


def b64(data):
    return b64encode(data).decode("ascii")


def generate():
    check_sqlite()
    modules = ROOT / "tests/browser/node_modules"
    source = ROOT / "trial/corrections"
    target = ROOT / "work/trial/corrections"
    target.mkdir(exist_ok=True, parents=True)
    version = re.search(r'^version = "([^"]+)"', (ROOT/"moon.mod").read_text(), re.M)[1]
    notice = []
    items = []
    for row in json.loads(LOCK.read_bytes())["cases"]:
        name = row["id"]
        folder = CASES/name

        def checked(file, key):
            data = (folder/file).read_bytes()
            if sha256(data).hexdigest() != row[key + "_sha256"]:
                raise ValueError("Unverified input: " + name + "/" + file)
            return data

        meta = json.loads(checked("case.json", "metadata"))
        notice.append(meta["license"])
        if "license_sha256" in meta:
            license_text = (folder/"DATA-LICENSE").read_bytes()
            if sha256(license_text).hexdigest() != meta["license_sha256"]:
                raise ValueError("Unverified data license: " + name)
            notice.append(name + "/DATA-LICENSE\n" + license_text.decode("utf-8"))
        if row["kind"] != meta.get("kind", "retrospective"):
            raise ValueError("Wrong source type: " + name)
        items.append(dict(id=name, kind=row["kind"], label=LABELS[name], meta=meta,
                          hashes=[row["before_sha256"], row["after_sha256"]], scope=SCOPE[name],
                          before=b64(checked("before.csv", "before")), after=b64(checked("after.csv", "after"))))
    if [item["id"] for item in items] != list(SCOPE):
        raise ValueError("Missing or reordered cases")
    for file in [ROOT/"LICENSE", ROOT/"NOTICE.md", ROOT/"docs/SOFTWARE-NOTICES.md", ROOT/"docs/DATA-SOURCES.md",
                 ROOT/"third_party/NyaCSV-APACHE-2.0.txt", ROOT/"third_party/emscripten-LICENSE", ROOT/"third_party/musl-COPYRIGHT",
                 ROOT/"third_party/unicode/LICENSE", ROOT/".mooncakes/moonbitstack/moonschema/LICENSE",
                 ROOT/"action/notices/moonbit-core-LICENSE", ROOT/"action/notices/moonbit-core-NOTICE",
                 modules/"papaparse/LICENSE", SQL/"LICENSE", SQL/"AUTHORS", SQL/"compiler-rt-LICENSE"]:
        notice.append(("MoonFriction" if file.parent == ROOT else file.parent.name) + "/" + file.name + "\n" + file.read_text(encoding="utf8"))
    module = "data:text/javascript;base64,"
    app = (source/"app.mjs").read_text(encoding="utf8")
    app = app.replace("@@VERSION@@", version).replace("@@WASM@@", b64((SQL/"sql-wasm.wasm").read_bytes()))
    app = app.replace("@@CORE@@", module+b64((ROOT/"_build/js/release/build/src/api/api.js").read_bytes()))
    app = app.replace("@@CASES@@", json.dumps(items, ensure_ascii=False).replace("<", r"\u003c"))
    css = (source/"style.css").read_text(encoding="utf8")
    policy = (f"default-src 'none'; img-src data:; script-src {digest(app)} data: 'wasm-unsafe-eval'; "
              f"style-src {digest(css)}; connect-src 'none'; base-uri 'none'; form-action 'none'")
    page = (source/"index.html").read_text(encoding="utf8")
    for key, val in [("STYLE",css), ("POLICY",html.escape(policy,quote=True)), ("VERSION",version),
                     ("PAPA",module+b64((modules/"papaparse/papaparse.min.js").read_bytes())),
                     ("SQL",module+b64((SQL/"sql-wasm.js").read_bytes())),
                     ("NOTICE",html.escape("\n\n".join(notice))), ("APP",app)]:
        page = page.replace("@@"+key+"@@", val)
    (target/"index.html").write_bytes(page.encode())


if __name__ == "__main__":
    generate()
