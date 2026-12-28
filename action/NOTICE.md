# Bundled validator

`validator.mjs` is generated from MoonFriction and MoonBit's standard library. The repository distributes the [MoonFriction MIT license](../LICENSE), the [standard library license](notices/moonbit-core-LICENSE) and its [third-party notices](notices/moonbit-core-NOTICE), and the [Unicode data license](../third_party/unicode/LICENSE). The [project notices](../NOTICE.md) identify the source dependencies, including NyaCSV and moonschema, both using [Apache License 2.0](../third_party/NyaCSV-APACHE-2.0.txt).

Keep these files with any redistributed bundle. The [software inventory](../docs/SOFTWARE-NOTICES.md) records versions, build inputs and which components ship with other targets. The runner supplies Node.js. To verify the generated code and the standard library notices, run `python3 scripts/build_action.py --check` with the release toolchain.
