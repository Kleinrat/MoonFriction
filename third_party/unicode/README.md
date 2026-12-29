# Unicode 16.0.0 property tables

The MoonBit interval tables in `src/core/unicode_properties.mbt` are generated from these Unicode Character Database files.

- [DerivedGeneralCategory.txt](https://www.unicode.org/Public/16.0.0/ucd/extracted/DerivedGeneralCategory.txt)
- [Blocks.txt](https://www.unicode.org/Public/16.0.0/ucd/Blocks.txt)
- [PropertyValueAliases.txt](https://www.unicode.org/Public/16.0.0/ucd/PropertyValueAliases.txt)

Place the three files in one directory. From the project root, run `python3 scripts/generate_unicode_properties.py DATA_DIRECTORY` and `moon fmt`. The generator verifies the three SHA-256 digests before use. The tables are covered by the [Unicode license](LICENSE).

## Date and time literals

Use CPython 3.12 (Unicode 15.0) with [CaseFolding.txt](https://www.unicode.org/Public/16.0.0/ucd/CaseFolding.txt) from Unicode 16.0.0. Run `python3.12 scripts/generate_temporal_case.py CaseFolding.txt`. The script checks the input digest and prints only the table at the start of `src/core/temporal_literal_case.mbt`. Keep the lookup function following it. The table uses simple/common mappings for assigned source characters and two explicit I variants to match the Python reader. The same [Unicode license](LICENSE) applies.

## Python-compatible regex classes

Run `python3.12 scripts/generate_python_pattern.py` with CPython 3.12 (Unicode 15.0.0) and the checked-in category table. The generator enumerates Unicode code points with `str.isalnum`, `str.isdecimal` and `str.isspace`. It writes compact differences and whitespace ranges to `src/core/python_pattern_unicode.mbt`. No Python runtime is needed to validate data. The same [Unicode license](LICENSE) applies.
