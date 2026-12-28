"""Build a deterministic date/path fixture archive for a released CLI."""
import argparse
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

runner = '''"""Check every fixture with the supplied built CLI and compare its diagnostics."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

p = argparse.ArgumentParser()
p.add_argument("--cli", type=Path, required=True)
p.add_argument("--node", default="node")
args = p.parse_args()
root = Path(__file__).resolve().parent
cli = args.cli.resolve()
cases = json.loads((root / "expected.json").read_text(encoding="utf-8"))
with TemporaryDirectory() as tmp:
    work = Path(tmp) / "examples"
    shutil.copytree(root / "examples", work)
    for case, expected in cases.items():
        directory = work / case
        # Windows cannot unpack POSIX colon names. Materialize them on POSIX only.
        for placeholder, local in expected.get("rename", []):
            if os.name != "nt":
                (directory / placeholder).rename(directory / local)
        result = subprocess.run([args.node, str(cli), "validate", str(directory / "datapackage.json")],
                                capture_output=True, encoding="utf-8")
        if os.name == "nt" and expected.get("rename"):
            if result.returncode != 2 or "Windows host" not in result.stdout + result.stderr:
                raise SystemExit(f"{case}: expected Windows filename diagnostic, got {result}")
        else:
            if result.returncode != expected["exit"]:
                raise SystemExit(f"{case}: expected exit {expected['exit']}, got {result}")
            report = json.loads(result.stdout)
            observed = sorted([[e["row"], e["code"]] for e in report.get("errors", [])])
            if report["ok"] != (expected["exit"] == 0) or observed != sorted(expected["errors"]):
                raise SystemExit(f"{case}: unexpected report {report}")
        print(f"{case}: verified (exit {result.returncode})")
print(f"Verified {len(cases)} cases.")
'''

def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"

def build(version, out):
    files = {"verify.py": runner,
             "LICENSE": (Path(__file__).resolve().parents[1] / "LICENSE").read_text(encoding="utf-8")}
    expected = {}
    def case(name, path="./data/./events.csv", fmt="%Y年%m月%d日", rows=("2024年02月29日",),
             constraints=None, errors=(), external=False, rename=()):
        field = {"name":"day", "type":"date", "format":fmt}
        if constraints:
            field["constraints"] = constraints
        schema = {"fields":[field]}
        prefix = "examples/" + name + "/"
        resource = {"name":"events", "path":path, "schema":schema}
        real = Path(path).as_posix()
        if external:
            resource["schema"] = "data/schema:2024.json"
            files[prefix + "data/schema-portable.json"] = dump(schema)
        if rename and not external:
            real = rename[0][0]
        # The private path is rejected before any read. Ship only its descriptor.
        if name != "private-directory":
            files[prefix + real] = "day\n" + "\n".join(rows) + "\n"
        files[prefix + "datapackage.json"] = dump({"resources":[resource]})
        expected[name] = {"exit":int(bool(errors)), "errors":errors}
        if rename:
            expected[name]["rename"] = rename

    case("dot-segments")
    case("repeated-separators", path="./data//./比赛 记录.csv")
    case("dot-file", path=".events.csv")
    case("hidden-directory", path=".hidden/events.csv")
    case("private-directory", path=".env/events.csv", errors=[(0, "descriptor")])
    case("colon-file", path="data/events:2024.csv", rename=[("data/events-portable.csv","data/events:2024.csv")])
    case("colon-schema", external=True, rename=[("data/schema-portable.json","data/schema:2024.json")])
    same_day = {"minimum":"2024-02-29","maximum":"2024-02-29"}
    case("equal-bounds-pass", constraints=same_day)
    case("outside-bounds-fail", constraints=same_day, rows=["2024年02月28日","2024年03月01日"],
         errors=[(1,"minimum"),(2,"maximum")])
    case("invalid-calendar-fail", rows=["2023年02月29日"], errors=[(1,"type")])
    for name, pattern, date, iso in [
        ("compact-leap","%Y%m%d","2024229","2024-02-29"),
        ("compact-short","%Y%m%d","202412","2024-01-02"),
        ("compact-ambiguous","%Y%m%d","2024129","2024-12-09"),
        ("compact-day-first","%d%m%Y","322024","2024-02-03"),
    ]:
        case(name, fmt=pattern, rows=[date], constraints={"minimum":iso,"maximum":iso})
    case("compact-invalid", fmt="%Y%m%d", rows=["2023229"], errors=[(1,"type")])
    files["expected.json"] = dump(expected)
    files["README.txt"] = f"""MoonFriction {version} 日期与包内路径复验

解压后打开终端，进入解压目录。需要 Python 3.9+、Node.js 22+ 和本版已构建的 MoonFriction CLI。
在项目仓库执行 moon update 和 sh scripts/build.sh 可构建 CLI。将下列路径替换为实际路径。

python3 verify.py --cli /path/to/MoonFriction/scripts/cli.mjs

脚本逐个执行实际 CLI，核对退出码、数据行号和错误码。全部符合时，脚本退出 0 并打印 Verified {len(expected)} cases。
也可直接检查单个例子，例如 node /path/to/MoonFriction/scripts/cli.mjs validate examples/equal-bounds-pass/datapackage.json。
equal-bounds-pass 整包通过。outside-bounds-fail 含两条越界记录，整包退出 1，对应 minimum、maximum。
hidden-directory 从包内 .hidden 读取数据。private-directory 访问受保护的 .env 目录，预期以 descriptor 拒绝。
无分隔数字日期含短字段、歧义组合和非法闰日。等值边界同时核查解析出的日期。
冒号文件名在 POSIX 下由脚本在临时目录还原。Windows 验证同一描述符时应给出文件系统限制提示并退出 2。
expected.json 中列出每个样例的 POSIX 预期退出码和错误位置。行号从表头后的第 1 条数据算起。
"""
    with ZipFile(out, "w") as archive:
        for name, data in sorted(files.items()):
            item = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            archive.writestr(item, data.encode(), compress_type=ZIP_DEFLATED)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("version")
    p.add_argument("output", type=Path)
    args = p.parse_args()
    build(args.version, args.output)
