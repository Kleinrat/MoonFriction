"""Regenerate the versioned interoperability report. Run after scripts/build.sh."""
import argparse
import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET

import frictionless

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "docs" / "CONFORMANCE.md"
XSD = "http://www.w3.org/2001/XMLSchema"
ET.register_namespace("xs", XSD)

# Each evidence marker is emitted only after its independent assertions pass.
SUITES = [
    ("Table Schema / Data Resource · format、path", "紧凑日期、Unicode 日期文字、包内点段与连续斜杠、外置描述符及导出读回", "Unicode date literals and relative paths:", "Frictionless"),
    ("Table Schema · foreignKeys", "IANA 423 条时区与国家关系，以及追加的无效代码", "IANA country relationships:", "Frictionless"),
    ("Table Schema · types / constraints", "发货记录及非法日期、数量和外键", "Table Schema v1: typed CSV", "Frictionless"),
    ("Table Schema · primaryKey", "复合主键调换字段顺序、合法及重复元组", "composite-key order:", "Frictionless"),
    ("Table Schema · foreignKeys", "JSON 外键指向第二片 CSV，再注入重复键", "Mixed Table Schema:", "Frictionless"),
    ("Table Schema · enum", "paid 与 void", "enum-allowed-and-disallowed-reference PASS", "Frictionless"),
    ("Table Schema · maxLength", "IANA tzdb 的 312 行和 34 个超长值", "IANA tzdb 2025b:", "Frictionless"),
    ("Table Schema · datetime", "时区偏移含秒、小数秒及非法输入", "Second and fractional %z", "Python strptime / Frictionless"),
    ("Table Schema · date constraints", "自定义日期格式 + ISO 上下限（相等/越界/无效）", "ISO temporal bounds with custom formats:", "Python datetime / MoonFriction（Frictionless 5.21.0 抛 TypeError）"),
    ("Table Schema · pattern", "XML 字符类、Unicode 字母等五组正反例", "XML Schema regular expressions:", "xmllint"),
    ("Data Resource · path safety", "隐藏目录、隐藏文件、./、POSIX 冒号、URI/盘符", "Path policy:", "Data Resource v1 / Frictionless 5.21.0 与本地路径保护"),
    ("Data Package · resources", "本地分片、内嵌数据、远程位置导出读回", "Data Package v1: multipart", "Frictionless"),
    ("Data Package · profile", "内置表格 profile、缺 schema 和非法行", "Built-in tabular package profiles", "Frictionless"),
    ("Data Package · custom profiles", "包和资源的扩展字段及导出", "Data Package profiles:", "jsonschema"),
    ("CSV Dialect / Data Package · sources", "测站多行备注和来源邮箱正反例", "Annotated CSV export,", "Frictionless / jsonschema"),
]


# pattern, input, XSD result (None means an invalid schema), Frictionless 5.21.0 result.
# Keep the old ^ABC$ witnesses, including the value the old default wrongly accepted.
PATTERN_CASES = [
    ("AB", "AB", True, True),
    ("AB", "AB1", False, False),
    ("^AB$", "AB", False, True),
    ("^AB$", "^AB$", True, False),
    ("^AB", "^AB", True, False),
    ("AB$", "AB$", True, False),
    ("^[0-9]{2}$", "^32$", True, False),
    ("^[0-9]{2}$", "32", False, True),
    ("A^B", "A^B", True, False),
    ("A$B", "A$B", True, False),
    ("^AB", "AB", False, True),
    ("AB$", "AB", False, True),
    ("^ABC$", "ABC", False, True),
    ("^ABC$", "^ABC$", True, False),
    ("^", "^", True, False),
    ("$", "$", True, False),
    (r"\^AB$", "^AB$", True, False),
    (r"\^AB$", "^AB", False, True),
    (r"\\$", r"\$", True, False),
    (r"\\$", "\\", False, True),
    ("^(AB|CD)$", "^CD$", True, False),
    ("^(AB|CD)$", "CD", False, True),
    (r"\(\^$\)", "(^$)", True, False),
    (r"\(\^$\)", "()", False, False),
    (r"[\^$]+", "^$", True, True),
    ("[$^]+", "$^", True, True),
    ("[$^]+", "AB", False, False),
    ("[^$]+", "^AB", True, True),
    ("[^$]+", "AB$", False, False),
    (r"\$", "$", None, True),
    (r"\$", "X", None, False),
    (r"\^AB\$", "^AB$", None, True),
    (r"[\$]", "$", None, True),
    ("a+?", "a", None, True),
    ("a{1,2}?", "a", None, True),
    ("(ab|c){1,257}", "abc", True, True),
    ("(ab|c){1,257}", "abcd", False, False),
    ("[-ab]+", "a-b", True, True),
    ("[ab-]+", "-c", False, False),
    (r"\w+", "_", False, True),
    (r"\w+", "$", True, False),
]


def prepare_probe(directory, kind, builtin, constraint, value):
    """Give the XML and CSV validators the same lexical value and facet."""
    field = {"name": "value", "type": kind}
    schema = ET.Element(f"{{{XSD}}}schema")
    element = ET.SubElement(schema, f"{{{XSD}}}element", name="value")
    restriction = ET.SubElement(ET.SubElement(element, f"{{{XSD}}}simpleType"),
                                f"{{{XSD}}}restriction", base="xs:" + builtin)
    if constraint:
        rule, limit = constraint
        field["constraints"] = {rule: limit}
        facet = {"minimum": "minInclusive", "maximum": "maxInclusive", "pattern": "pattern"}[rule]
        ET.SubElement(restriction, f"{{{XSD}}}{facet}", value=limit)
    ET.ElementTree(schema).write(directory / "value.xsd", encoding="utf-8")
    element = ET.Element("value")
    element.text = value
    ET.ElementTree(element).write(directory / "value.xml", encoding="utf-8")
    (directory / "schema.json").write_text(json.dumps({"fields": [field]}), encoding="utf-8")
    with (directory / "data.csv").open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows([["value"], [value]])
    reference = subprocess.run(["xmllint", "--noout", "--schema", "value.xsd", "value.xml"],
                               cwd=directory, capture_output=True, text=True)
    return field, reference


def run_cli(directory, *args):
    local = subprocess.run(["node", str(ROOT / "scripts/cli.mjs"), *args],
                           cwd=directory, capture_output=True, text=True)
    if local.returncode not in (0, 1):
        raise RuntimeError(f"{args}: {local}")
    result = json.loads(local.stdout)
    if not isinstance(result["ok"], bool) or local.returncode != int(not result["ok"]):
        raise RuntimeError(f"{args}: {local}")
    return result


def schema_probe(directory, kind, builtin, constraint, value):
    _, reference = prepare_probe(directory, kind, builtin, constraint, value)
    if reference.returncode not in (0, 3):
        raise RuntimeError(reference.stderr)
    result = run_cli(directory, "validate-stream", "schema.json", "data.csv")
    if not result.get("complete"):
        raise RuntimeError(str(result))
    return result["ok"], reference.returncode == 0


# libxml2's xmlregexp.c explicitly lists \$ as a non-standard extension
# in 2.15.2. Detect only that extension. Never use the probe to decide
# which schemas MoonFriction should accept.
DOLLAR_ESCAPES = {r"\$": "$", r"\^AB\$": "^AB$", r"[\$]": "$"}


def escaped_dollar_extension(directory):
    def probe(pattern, value):
        _, xml = prepare_probe(directory, "string", "string", ("pattern", pattern), value)
        return xml.returncode

    profile = (probe(r"\$", "$"), probe(r"\$", "X"), probe(r"\q", "q"))
    if profile not in ((5, 5, 5), (0, 3, 5)):
        raise RuntimeError(f"Unexpected xmllint escape behavior: {profile}")
    print(f"xmllint escaped-dollar probe (match, miss, invalid control): {profile}")
    return profile == (0, 3, 5)


def pattern_probe(directory, pattern, value, expected, python_expected, dollar_extension):
    field, xml = prepare_probe(directory, "string", "string", ("pattern", pattern), value)
    witness = f"pattern={pattern!r}, value={value!r}"
    # xmllint distinguishes a facet violation (3) from schema compilation failure (5).
    observed_rule = expected
    if dollar_extension and pattern in DOLLAR_ESCAPES:
        observed_rule = value == DOLLAR_ESCAPES[pattern]
    if xml.returncode != {True: 0, False: 3, None: 5}[observed_rule]:
        raise RuntimeError(f"{witness}: unexpected xmllint exit {xml.returncode}: {xml.stderr}")
    resource = {"name": "values", "path": "data.csv", "schema": {"fields": [field]}}
    package = directory / "datapackage.json"
    package.write_text(json.dumps({"resources": [resource]}), encoding="utf-8")
    # Check the independent reference and the fixed witnesses before testing the CLI.
    report = frictionless.validate(str(package))
    task, = report.tasks
    failures = [(e.type, e.field_name, e.row_number) for e in task.errors]
    expected_failures = [] if python_expected else [("constraint-error", "value", 2)]
    if report.valid != python_expected or task.stats["rows"] != 1 or failures != expected_failures:
        raise RuntimeError(f"{witness}: unexpected Frictionless report {report.to_descriptor()}")
    modes = [
        (("validate", package.name), expected),
        (("validate", package.name, "--strict"), expected),
        (("validate-stream", "schema.json", "data.csv"), expected),
        (("validate", package.name, "--reference-frictionless"), report.valid),
        (("validate", package.name, "--pattern-mode", "python"), report.valid),
        (("validate", package.name, "--reference-frictionless", "--pattern-mode", "xsd"), expected),
    ]
    wanted = {True: [], False: [("pattern", "value", 1)], None: [("descriptor", "value", 0)]}
    for args, outcome in modes:
        result = run_cli(directory, *args)
        errors = [(e["code"], e["field"], e["row"]) for e in result["errors"]]
        if result["ok"] != (outcome is True) or errors != wanted[outcome]:
            raise RuntimeError(f"{witness}: {args} expected {outcome}, got {result}")
        if args[0] == "validate-stream":
            status = (False, 0) if outcome is None else (True, 1)
            if (result["complete"], result["rows"]) != status:
                raise RuntimeError(f"{witness}: unexpected stream status {result}")
        elif outcome and result["resources"] != [{"name": "values", "rows": 1}]:
            raise RuntimeError(f"{witness}: {args} did not validate the row: {result}")

    return report.valid


def period_start(kind, raw):
    # Independent UTC start interval for the four-digit witnesses in this report.
    width = 4 if kind == "year" else 7
    day = raw[:width] + ("-01-01" if kind == "year" else "-01")
    zone = raw[width:]
    if zone:
        instant = datetime.fromisoformat(day + "T00:00:00" + zone.replace("Z", "+00:00"))
        return (instant, instant)
    center = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    return center - timedelta(hours=14), center + timedelta(hours=14)


def generate():
    version = re.search(r'^version = "([^"]+)"', (ROOT / "moon.mod").read_text(), re.M)[1]
    if frictionless.__version__ != "5.21.0":
        raise RuntimeError(f"Expected Frictionless 5.21.0, got {frictionless.__version__}")
    suite = subprocess.run([sys.executable, "scripts/test_reference.py"], cwd=ROOT, text=True,
                           stdout=subprocess.PIPE, check=True)
    paths = subprocess.run([sys.executable, "scripts/test_path_policy.py", "--reference"], cwd=ROOT, text=True,
                           stdout=subprocess.PIPE, check=True)
    executed = suite.stdout + paths.stdout
    upstream = json.loads(subprocess.check_output(
        [sys.executable, "scripts/test_upstream_v1.py"], cwd=ROOT, text=True))
    strict = json.loads(subprocess.check_output(
        [sys.executable, "scripts/test_upstream_v1.py", "--strict"], cwd=ROOT, text=True))
    if any(result["moonfriction"] != version for result in (upstream, strict)):
        raise RuntimeError("Upstream field report was built for a different version")
    if (upstream["policy"] != "frictionless5" or strict["policy"] != "strict"
            or any(upstream[k] != strict[k] for k in ("frictionless", "upstream", "included", "reference"))):
        raise RuntimeError("Inconsistent policy or reference inputs in upstream field reports")
    # test_upstream_v1 verifies each difference by upstream identity and logical value.
    rejected = strict["moonbit"]["error"] - strict["reference"]["error"]
    lines = [f"# MoonFriction {version} 符合性实测报告", "",
             '[跨宿主对照与复验命令](NATIVE-VALIDATION.md#复核一致性与历史失败) · [逐项判定和缩减样例](benchmarks/native-exchange.json)。这组对照覆盖本地 UTF-8 CSV、内联 schema 与方言。外部 JSON、远程获取、自定义 profile 不在这组差分的覆盖范围内。', "",
             "[数据包导入实验](INTEROP.md)分别记录兼容和严格读取结果。[时间约定](TEMPORAL-POLICY.md)单独验证键值与诊断。", "",
             f"[上游字段样本](UPSTREAM-V1.md)另有 {upstream['included']} 个对照。"
             f"命令行默认读法与 Frictionless {upstream['frictionless']} 一致的有 {upstream['equal']} 个，"
             f"其中 {len(upstream['warnings'])} 个附有告警。严格读取有 {strict['equal']} 个一致，"
             f"{rejected} 个额外拒绝。此组与导入实验各自统计。"
             "用[发布版本复验脚本](VERIFY-DISTRIBUTION.md)检查下载的原生程序、离线工具与注册表源码。", "",
             "下表列出实际运行的用例。结果只适用于列出的输入。完整范围及待验证条款见[兼容性记录](COMPATIBILITY.md)。", "",
             "| 条款 | 复验数据 | 对照工具 | 结果 |", "|---|---|---|---|"]
    for clause, data, marker, reference in SUITES:
        if not any(line.startswith(marker) for line in executed.splitlines()):
            raise RuntimeError("Missing executed reference case: " + marker)
        lines.append(f"| {clause} | {data} | {reference} | 通过 |")
    lines.extend(["", "## 单值和边界对照", "",
                  "| 类型 | 原始值 | 限制 | MoonFriction | xmllint |", "|---|---|---|---|---|"])
    with tempfile.TemporaryDirectory() as tmp:
        cases = [("number", "decimal", None, v, valid, valid)
                 for v, valid in [(".5", True), ("5.", True), ("+.5", True), ("-.5", True),
                                  (".", False), ("+.", False), ("-.", False), ("5..", False)]]
        for kind, builtin, period, later in [("year", "gYear", "2024", "2025"),
                                             ("yearmonth", "gYearMonth", "2024-06", "2024-07")]:
            for suffix, valid in [("Z", True), ("+14:00", True), ("-14:00", True), ("+14:01", False)]:
                cases.append((kind, builtin, None, period + suffix, valid, valid))
            for rule, value, valid in [
                ("minimum", period + "-00:00", True), ("minimum", period + "+02:00", False),
                ("maximum", period + "-02:00", False), ("minimum", period, False),
                ("minimum", later, True),
            ]:
                bound = period + "Z"
                start, end = period_start(kind, value)
                limit, _ = period_start(kind, bound)
                comparable = start > limit if start != end else start >= limit
                if rule == "maximum":
                    comparable = end < limit if start != end else end <= limit
                if comparable != valid:
                    raise RuntimeError("Unexpected UTC boundary witness: " + value)
                # libxml2 2.9 compares these reduced-precision offset facets differently.
                reference = True if value in (period + "+02:00", period + "-02:00") else valid
                cases.append((kind, builtin, (rule, bound), value, valid, reference))
        for kind, builtin, rule, value, local, reference in cases:
            actual = schema_probe(Path(tmp), kind, builtin, rule, value)
            if actual != (local, reference):
                raise RuntimeError(f"{kind} {rule} {value}: expected {(local, reference)}, got {actual}")
            label = " ".join(rule) if rule else "类型"
            verdict = ["接受" if ok else "拒绝" for ok in actual]
            lines.append(f"| {kind} | \x60{value}\x60 | \x60{label}\x60 | {verdict[0]} | {verdict[1]} |")
        lines.extend(["", "带时区年月按周期起点比较。对同一周期的 +02:00 下限及 -02:00 上限，MoonFriction 与 Python UTC 起点计算一致，xmllint 的原生年月 facet 在 `year` 和 `yearmonth` 上共返回四个不同结果。", "",
                      "## 字符串 pattern 的整值匹配", "",
                      "[Table Schema v1](https://specs.frictionlessdata.io/table-schema/#constraints) 要求 `pattern` 遵循 "
                      "[XML Schema 1.0 附录 F](https://www.w3.org/TR/xmlschema-2/#regexs)。"
                      "整值匹配隐含首尾边界。字符类外的 `^` 和 `$` 表示字符本身。`[^$]` 排除美元符。"
                      r"规则 [24] 允许 `\^`，不允许 `\$`。", "",
                      f"以下 {len(PATTERN_CASES)} 例逐项对照 xmllint、Node CLI 和 Python Frictionless {upstream['frictionless']}。"
                      "XSD 列要求 `validate` 默认、`--strict`、`validate-stream` 以及 "
                      "`validate --reference-frictionless --pattern-mode xsd` 均符合规范预期。"
                      "模式无效时 CLI 报 `descriptor`（`row=0`），值不匹配时报 `pattern`（数据行 `row=1`）。", "",
                      r"另用正例、反例和 `\q` 探测 xmllint 的 `\$` 扩展。"
                      r"libxml2 2.9.13 将含 `\$` 的四例判为模式无效，2.15.2 按字面美元符匹配这四例。"
                      "脚本分别校验模式无效（退出 5）、不匹配（退出 3）和匹配（退出 0）。其余用例要求 xmllint 与 XSD 列一致。", "",
                      "Python 列记录 Frictionless 对同一数据包的实测结果，脚本逐项核对预期值和错误行号。每例都要求 `validate --reference-frictionless` 和 "
                      "`validate --pattern-mode python` 与这一列一致。"
                      r"例如 `A^B` 和 `A$B` 中的锚点不能匹配内部字符，`a+?` 是合法的惰性量词，`\w` 包含下划线。"
                      r"本表仅比较列出的通用模式。XML 字符类减法与 Unicode 区块（如 `\p{IsGreek}`）采用 XSD 语义，"
                      "上表的五组正反例以 xmllint 作对照。", "",
                      "| pattern | 输入 | XSD / 默认 / strict / 流式 | --reference-frictionless / python 模式 | Python Frictionless |",
                      "|---|---|---|---|---|"])
        labels = {True: "接受", False: "不匹配", None: "模式无效"}
        extension = escaped_dollar_extension(Path(tmp))
        for pattern, value, expected, python_expected in PATTERN_CASES:
            python_valid = pattern_probe(Path(tmp), pattern, value, expected, python_expected, extension)
            display = pattern.replace("|", r"\|")
            lines.append(f"| `{display}` | `{value}` | {labels[expected]} | {labels[python_expected]} | {labels[python_valid]} |")
    lines.extend(["", "## 复验说明",
                  "", "Frictionless 5.21.0 在自定义日期格式配 ISO 约束值时抛 `TypeError`（`datetime.date` 与 `None` 比较）。该组合以 Python `datetime.date` 和 MoonFriction 自身的上/下界断言为独立判据。[v1 路径](https://specs.frictionlessdata.io/data-resource/#url-or-path)允许包内普通隐藏目录。实测 .hidden/data.csv 与 Frictionless 5.21.0 一致。保留敏感路径及包外链接保护。",
                  "", "在仓库根目录执行 `bash scripts/build.sh` 后运行 \x60python scripts/conformance.py\x60 可重新生成；"
                  "\x60--check\x60 校验仓库中的报告。运行需要 xmllint 和参考测试的 Python 依赖。"
                  " [用例生成器](../scripts/conformance.py) · [交换测试](../scripts/test_reference.py)",
                  "", "[Table Schema v1](https://specs.frictionlessdata.io/table-schema/) · "
                  "[Data Package v1](https://specs.frictionlessdata.io/data-package/) · "
                  "[XML Schema 1.0](https://www.w3.org/TR/xmlschema-2/)", ""])
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = generate()
    if args.check:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != report:
            if TARGET.exists():
                from difflib import unified_diff
                sys.stderr.writelines(unified_diff(
                    TARGET.read_text(encoding="utf-8").splitlines(True), report.splitlines(True),
                    fromfile="docs/CONFORMANCE.md", tofile="regenerated report"))
            sys.exit("Regenerate docs/CONFORMANCE.md with python scripts/conformance.py")
    else:
        TARGET.write_text(report, encoding="utf-8")
    print(f"Verified {TARGET.name}")
