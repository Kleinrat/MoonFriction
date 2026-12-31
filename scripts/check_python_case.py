"""Check the shared single-scalar table with python3.12 scripts/check_python_case.py."""

import _sre
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path
from re._casefix import _EXTRA_CASES

if sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12) or unicodedata.unidata_version != "15.0.0":
    raise SystemExit("Expected CPython 3.12 with Unicode 15.0.0")


def groups(mapping):
    classes = defaultdict(set)
    for source, target in mapping.items():
        classes[target].update((source, target))
    return {frozenset(group) for group in classes.values()}


# Read the existing licensed table. Its representative may differ from
# CPython's; compare partitions, not the spelling of a chosen representative.
table = Path(__file__).resolve().parents[1] / "src/core/temporal_literal_case.mbt"
rows = re.findall(r"\((0x[0-9A-F]+), (0x[0-9A-F]+), ([12]), (-?\d+)\)", table.read_text(encoding="utf-8"))
fold = {i: i + 32 for i in range(65, 91)}
for first, last, step, delta in rows:
    for i in range(int(first, 16), int(last, 16) + 1, int(step)):
        fold[i] = i + int(delta)
if any(target in fold for target in fold.values()):
    raise SystemExit("Expansion requires a one-step canonical mapping")

# Unicode re.IGNORECASE uses simple lowercase plus additional equivalent
# lowercase forms. Include every code point so a missing group also fails.
expected = {}
for i in range(0x110000):
    lower = _sre.unicode_tolower(i)
    key = min((lower, *_EXTRA_CASES.get(lower, ())))
    if key != i:
        expected[i] = key
actual, reference = groups(fold), groups(expected)
if actual != reference:
    raise SystemExit(f"Unexpected classes {actual - reference}, missing classes {reference - actual}")

# Check the public regex engine too, including the reverse direction.
pairs = 0
for group in reference:
    for i in group:
        pattern = re.compile(f"(?i:{re.escape(chr(i))})")
        for j in group:
            if not pattern.fullmatch(chr(j)):
                raise SystemExit(f"Mismatch U+{i:04X} U+{j:04X}")
            pairs += 1
print(f"CPython {sys.version.split()[0]}, Unicode {unicodedata.unidata_version}: "
      f"{len(reference)} nontrivial classes, {pairs} ordered matches")
