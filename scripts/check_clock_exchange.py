"""Exercise the public MoonBit API from an isolated module, with an exact clock oracle."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODULE = "Kleinrat/frictionless"
TIMES = ("00:00:00", "08:00:00", "00:15:12.000001", "12:00:00.100", "23:45:00",
         "23:59:59.999999", "23:59:59.000000000000000001")
CLOCK = re.compile(r"([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]+))?(Z|[+-][0-9]{2}:[0-9]{2})")
SOURCE = r'''
fn main {
  for i in 0..<2879 {
    let delta = i - 1439
    let offset = if delta < 0 { -delta } else { delta }
    let hh = (100 + offset / 60).to_string()
    let mm = (100 + offset % 60).to_string()
    let zone = (if delta < 0 { "-" } else { "+" }) +
      hh[1:].to_owned() + ":" + mm[1:].to_owned()
    for time in CLOCKS {
      let raw = time + zone
      let value = @core.normalize_temporal("time", raw).unwrap()
      if @core.normalize_temporal("time", value) != Ok(value) ||
        @core.normalize_temporal_format("time", raw, "any") != Ok(value) ||
        @core.cast_cell(raw, Time, []).unwrap() != @core.cast_cell(value, Time, []).unwrap() {
        abort("Clock did not round trip " + raw + " -> " + value)
      }
      println(raw + " " + value)
    }
  }
}
'''


def seconds(text):
    match = CLOCK.fullmatch(text)
    if not match:
        raise ValueError(f"Not an ISO clock with a minute offset: {text}")
    h, m, s = map(int, match.groups()[:3])
    digits, zone = match.groups()[3:]
    if h >= 24 or m >= 60 or s >= 60:
        raise ValueError(text)
    offset = 0
    if zone != "Z":
        zh, zm = int(zone[1:3]), int(zone[4:])
        if zh >= 24 or zm >= 60:
            raise ValueError(text)
        offset = (1 if zone[0] == "+" else -1) * (zh * 60 + zm)
    fraction = Fraction(int(digits), 10**len(digits)) if digits else 0
    # Keep the signed displacement. Wrapping by 86400 would hide a lost day.
    return (h * 60 + m - offset) * 60 + s + fraction


def verify(module, target):
    version = re.search(r'(?m)^version\s*=\s*"([^"]+)"', (module / "moon.mod").read_text())[1]
    with tempfile.TemporaryDirectory(prefix="clock-consumer-") as folder:
        root = Path(folder)
        app = root / "consumer"
        app.mkdir()
        (root / "moon.work").write_text("members = " + json.dumps(["consumer", module.as_posix()]) + "\n")
        (app / "moon.mod").write_text(
            f'name = "integration/clock"\nversion = "0.0.1"\nimport {{ "{MODULE}@{version}" }}\n')
        (app / "moon.pkg").write_text(
            f'import {{ "{MODULE}/src/core" }}\npkgtype(kind: "executable")\n')
        (app / "main.mbt").write_text(SOURCE.replace("CLOCKS", json.dumps(TIMES)), encoding="utf-8")
        result = subprocess.run(["moon", "run", ".", "--target", target], cwd=app,
                                stdout=subprocess.PIPE, encoding="utf-8", check=True)
        if (root / ".mooncakes" / MODULE).exists():
            raise RuntimeError("Unexpected registry fallback")
    expected = {t + f"{'+' if z >= 0 else '-'}{abs(z)//60:02d}:{abs(z)%60:02d}"
                for t in TIMES for z in range(-1439, 1440)}
    size = len(expected)
    by_value = {}
    for line in result.stdout.splitlines():
        raw, output = line.split()
        expected.remove(raw)
        moment = seconds(raw)
        if seconds(output) != moment or by_value.setdefault(moment, output) != output:
            raise ValueError(f"Lost precision or inconsistent representation: {line}")
    if expected:
        raise RuntimeError(f"Missing {len(expected)} results")
    print(f"{target}: {size} zoned clocks passed exact rational comparison and public API read-back")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, default=ROOT, help="module root or unpacked local distribution")
    parser.add_argument("--target", default="js", choices=("js", "native", "wasm-gc"))
    args = parser.parse_args()
    verify(args.local.resolve(), args.target)
