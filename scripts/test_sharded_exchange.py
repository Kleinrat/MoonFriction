"""Cross-shard physical locations, Unicode date literals, local path resolution and readback."""
import json
import subprocess
import tempfile
from pathlib import Path

import frictionless


CLI = Path(__file__).with_name("cli.mjs")
PARTS = ["./观测 数据//./记录:甲.csv", "观测 数据/./记录:乙.csv"]


def validate(path, code=None):
    reference = frictionless.Package(str(path)).validate()
    result = subprocess.run(["node", CLI, "validate", path], capture_output=True, encoding="utf-8")
    data = json.loads(result.stdout)
    assert reference.valid == data["ok"] == (code is None), (reference, data)
    assert result.returncode == int(not reference.valid)
    if code:
        error, = data["errors"]
        assert (error["code"], error["row"]) == (code, 2), error
        assert error["source"] == dict(path=PARTS[1], startLine=2, endLine=2)
        if code == "primary-key-duplicate":
            assert error["firstOccurrence"] == dict(path=PARTS[0], startLine=2, endLine=2)
    else:
        assert data["resources"] == [{"name": "stations", "rows": 2}]


def main():
    # Colon is a valid filename character on the POSIX hosts of this suite.
    resource = dict(name="stations", path=PARTS, schema="./规则//./日期表.json", dialect="规则/./方言.json")
    schema = dict(fields=[dict(name="站号", type="string"), dict(name="日期", type="date", format="%Y年%m月%d日")],
                  primaryKey=["日期", "站号"])
    for value, code in [("2024年3月1日", None), ("2024年02月29日", "primary-key-duplicate"),
                        ("2023年2月29日", "type")]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "datapackage.json"
            for name, data in [(path, dict(resources=[resource])), (resource["schema"], schema),
                               (resource["dialect"], dict(delimiter=","))]:
                target = root / name
                target.parent.mkdir(exist_ok=True)
                target.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            for name, date in zip(PARTS, ["2024年2月29日", value]):
                target = root / name
                target.parent.mkdir(exist_ok=True)
                target.write_text(f"站号,日期\n甲,{date}\n", encoding="utf-8")
            validate(path, code)
            dest = root / "export"
            result = subprocess.run(["node", CLI, "export", path, dest], capture_output=True)
            assert result.returncode == int(bool(code)), result.stdout
            if code:
                assert not dest.exists()
            else:
                validate(dest / "datapackage.json")
                for name in PARTS:
                    assert (root / name).read_bytes() == (dest / name).read_bytes()
    print("Verified sharded path readback, logical duplicates and invalid leap day locations.")


if __name__ == "__main__":
    main()
