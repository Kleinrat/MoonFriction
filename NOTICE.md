# Sources and third-party notices

- Original project implementation: MIT, see LICENSE. AI-assisted development and review use Codex and DeepSeek Harness (DeepSeek-V4.1-Flash 1017). The maintainer is responsible for reviewing behavior and scope.
- CSV parsing reuses moonbit-community/NyaCSV 0.3.4 (Apache-2.0): https://github.com/moonbit-community/NyaCSV . Dependency source is not vendored. Bundled distributions include the [Apache-2.0 license](third_party/NyaCSV-APACHE-2.0.txt). Our strict quote-framing guard is a separate implementation, not a replacement parser.
- Custom profile checks reuse [moonbitstack/moonschema 0.2.0](https://github.com/moonbitstack/moonschema) (Apache-2.0) as a registry dependency.
- The conformance targets are [Data Package v1 and Table Schema v1](https://specs.frictionlessdata.io/). [Coverage and limits](docs/SCOPE.md) distinguish tested behavior from the full target. It is not a port of the Python Framework and is not endorsed by Frictionless.
- Frictionless Framework 5.21.0 is used only as an optional independent test oracle. It is not a runtime dependency of the library or CLI.

- The historical UTC leap-second dates are derived from the public-domain [IANA tzdb leapseconds file](https://data.iana.org/time-zones/tzdb/leapseconds).

- The example CSV files in examples/iana-tzdb are derived from the public-domain zone1970.tab and iso3166.tab in IANA tzdata2025b. The zone projection preserves the records. The relationship example expands each comma-separated country list into individual links. See the [example README](examples/iana-tzdb/README.md) for upstream attribution, license, hashes and reproduction.

- XML Schema regular expressions and case-insensitive literals in temporal patterns use data derived from Unicode Character Database 16.0.0. See [Unicode license](third_party/unicode/LICENSE) and [regeneration instructions](third_party/unicode/README.md).

- Data Package license identifiers are sourced from the [Open Definition license registry](https://github.com/okfn/licenses/tree/086d0bfabce15ad0d587c7e0449c695dc0f66fcf/licenses). The project retains the identifiers only.

The MoonRainflow example in `examples/row-rules/cycles.csv` is redistributed under Apache-2.0. [Original source and license](examples/row-rules/NOTICE.md)

## Historical correction replays

See [data sources and redistribution terms](docs/DATA-SOURCES.md) and [software notices](docs/SOFTWARE-NOTICES.md). Project MIT terms cover original code. Other rights remain with the respective authors.

[Seven published corrections and one synthetic timetable](docs/CORRECTIONS.md) use ONS and Met Office (Crown copyright, OGL v3.0), data.gouv.fr / DGCL (Licence Ouverte), Mart Jürisoo (Unlicense, April 2022 extract with two historical facts), F1DB (CC BY 4.0) and Trainline EU (ODbL 1.0). The 2021 full match files are read on demand from upstream. The synthetic timetable contains no SEPTA data.

Massachusetts Department of Transportation (MassDOT) provides the historical MBTA GTFS data for the separate transit comparisons. Use is subject to the [MassDOT agreement](https://github.com/mbta/gtfs-documentation/blob/master/developers-license-agreement.pdf). No affiliation, endorsement or warranty is implied.

## Public monitoring exercise

The airport snapshots in [examples/public-watch](examples/public-watch/) come from [OurAirports](https://ourairports.com/data/) (public domain). The bundled regional extracts cover two regions. The separate [time holdout](examples/holdout/) contains changes across 14 OurAirports revisions and airport/runway excerpts for two identifiers from the same public-domain source. Source revisions, digests and attribution are retained alongside the samples. The [delivery example](docs/DELIVERY-REPLAY.md) preserves all changed lines from the airport and runway tables on November 17–18, 2026. Its size-based change list is simulated. Monitoring runs in this project. No upstream adoption or endorsement is implied.

## OpenFlights

The derived CSV tables in [examples/openflights](examples/openflights/README.md)
are from OpenFlights contributors and Airline Route Mapper. The database is
covered by ODbL 1.0 and individual contents by DbCL 1.0. The
[data attribution](examples/openflights/DATA-LICENSE) and links to original
snapshots accompany the tables. These terms apply separately from the MIT
license on the software.

## Iris correction example

[examples/iris-correction](examples/iris-correction/README.md) uses Fisher, R. (1936). [Iris](https://doi.org/10.24432/C56C76). UCI Machine Learning Repository, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The example preserves the archive and two scikit-learn snapshots, adds stable sample numbers for these ordered files, and expands the class labels in the comparison inputs. The snapshots include the original [BSD 3-Clause notice](examples/iris-correction/COPYING). See the [input manifest](examples/iris-correction/case.json) for source revisions, hashes and the upstream correction.

## Standalone executable

The native executable module uses [gmlewis/md5 0.20.3](https://github.com/gmlewis/moonbit-md5) for legacy v1 resource checksums and [gmlewis/sha256 0.18.3](https://github.com/gmlewis/moonbit-sha256) with [gmlewis/base64 0.16.15](https://github.com/gmlewis/moonbit-base64). These dependencies are Apache-2.0. Each digest package credits the Go implementation. [Go copyright and license](third_party/go-LICENSE) from [Go 1.23.0](https://github.com/golang/go/blob/go1.23.0/LICENSE). The standalone archives include third-party license texts and the MoonBit core notices under `notices/`. Library users do not need these extra packages.
