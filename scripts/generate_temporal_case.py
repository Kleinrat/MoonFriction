"""Generate only the non-ASCII data table for src/core/temporal_literal_case.mbt."""
from hashlib import sha256
from pathlib import Path
import unicodedata, sys
source = Path(sys.argv[1]).read_bytes()
assert sha256(source).hexdigest() == '6f1f9c588eb4a5c718d9e8f93b782685e5c7fec872cf05e8e6878053599e09bb'
assert unicodedata.unidata_version == '15.0.0'
codes = {}
for line in source.decode().splitlines():
    body = line.split('#')[0].strip()
    if not body:
        continue
    before, status, after, _ = [item.strip() for item in body.split(';')]
    code = int(before, 16)
    if status in ('C','S') and code >= 128 and unicodedata.category(chr(code)) != 'Cn':
        codes[code] = int(after, 16)
codes.update({0x0130: 0x0069, 0x0131: 0x0069})
assert len(codes) == 1433
rows = []
for x, y in sorted(codes.items()):
    if rows:
        lo, hi, step, delta = rows[-1]
        if y - x == delta and ((lo == hi and x-hi in (1,2)) or (x-hi == step)):
            rows[-1] = lo, x, x-hi, delta
            continue
    rows.append((x,x,1,y-x))
print("""///|
// Unicode 16.0.0 CaseFolding.txt, © 2024 Unicode, Inc.
// https://www.unicode.org/Public/16.0.0/ucd/CaseFolding.txt
// SHA-256 6f1f9c588eb4a5c718d9e8f93b782685e5c7fec872cf05e8e6878053599e09bb
// See third_party/unicode/LICENSE. Keep C/S entries for non-ASCII sources
// assigned in Unicode 15.0 (CPython 3.12). Also map U+0130 and U+0131 to
// U+0069 for strptime's case-insensitive match. In source order, merge
// adjacent mappings with the same delta and a constant step of one or two.
// Each row is (first, last inclusive, step, delta).
let temporal_literal_ranges : FixedArray[(Int32, Int32, Int32, Int32)] = [""")
for lo, hi, step, delta in rows:
    print(f'  (0x{lo:04X}, 0x{hi:04X}, {step}, {delta}),')
print(']')
print(f'{len(rows)} rows, {len(codes)} non-ASCII entries',file=sys.stderr)
