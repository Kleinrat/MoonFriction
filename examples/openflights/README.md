# When a code still matches, but identifies a different airport

A historical route in OpenFlights says that airline `7J` flies from `DYU` to
`IST` (destination ID `1701`). The airport directory changes between two
revisions; the route file is byte-for-byte unchanged.

| Directory | Airport ID 1701 | Airport ID 13696 |
|---|---|---|
| 2018-12-27 | IST / LTBA / Atatürk International Airport | ISL / LTFM / New Airport |
| 2019-05-10 | ISL / LTBA / Atatürk International Airport | IST / LTFM / Istanbul Airport |

Both the old ID and the old IATA code individually remain valid in the new
directory. A join on `code` still succeeds, but resolves to a different ID.
A join on the historical (ID, code) pair no longer succeeds. This is a
cross-version integration risk, not necessarily a data error. The
[Turkish Airlines account of the move](https://blog.turkishairlines.com/en/mega-move-the-story-of-turkish-airlines-great-migration/)
documents its 2019-04-06 migration to the new airport; [OpenFlights](https://openflights.org/data.php)
explains that its route updates ceased in June 2014.

## Reproduce without the network

From the MoonFriction project root (Python 3.9+, Node.js 24 and the built JS CLI;
first build with `moon update` and `sh scripts/build.sh` if using source):

```sh
python3 examples/openflights/replay.py
```

This verifies input hashes and compares every reported finding, count and
sample with independently derived SQLite results. For individual inspection:

```sh
node scripts/cli.mjs csv code-drift examples/openflights/before.csv examples/openflights/after.csv examples/openflights/ends.csv --code code --owner id --ref code --expected id
```

The CLI exits 1 (complete report requiring attention), while the replay
exits 0 on successful verification. The offline slice contains both affected
airport rows from each directory and every historical endpoint referring to
IST or ISL: **719 endpoints** on 719 different route rows, 358 departures,
361 arrivals, 70 distinct airline codes. All expect the previous IST owner
1701. ISL also changed ownership but has no route endpoints in this dataset.

For the route at raw record **2828**, side `dst`, the historical record is
`7J,DYU,IST` with `id=1701`. It is the first data line in `ends.csv`
(physical line 2); the old IST owner is on physical line 2 of `before.csv`,
the new IST owner on physical line 3 of `after.csv`. The `raw_line` columns
preserve original file locations, whereas CLI line positions refer to the
particular CSV being checked and include its header.

| Check | Offline findings |
|---|---:|
| ID reference impact | 0 |
| IATA code reference impact | 0 |
| Composite (ID, IATA code) reference impact | 719 newly missing pairs |
| Code drift | 719 references to a changed code; all expect its previous owner |

## Scan the full upstream snapshots from scratch

```sh
python3 examples/openflights/replay.py --full
```

Downloads four fixed raw files (about 8 MiB) into a temporary directory,
checks their SHA-256 digests before parsing, and never mutates the source
or the checked-in slice. To reuse local raw inputs named
`b985a7-airports-extended.dat`, `2431d4-airports-extended.dat` and the two
analogous `routes.dat` files, append `--cache DIRECTORY`. Cached inputs are
still checked; missing files are downloaded temporarily.

The replay scans **all shared IATA codes**, selects the changed mapping with
the most historical endpoints, rebuilds the slice, checks its original
SHA-256 digests, and independently checks the three impact reports and
code-drift report in full. Snapshot identifiers and digests are recorded in
[`replay.py`](replay.py). The directory revisions are
[2018-12-27](https://github.com/jpatokal/openflights/tree/b985a7dc0d7b0dd34ea5fa6dbfff7370023d4941/data)
and [2019-05-10](https://github.com/jpatokal/openflights/tree/2431d4d4089c1ab5ae41e56e03d331347b3a65dc/data),
not guaranteed effective dates of individual records.

The route file has 67,663 rows and 135,326 departure/arrival endpoints.
There are 441 endpoints without an ID. The three impact analyses compare only
the 134,885 endpoints with IDs. The ID-only check uses all airport records
(12,304 and 12,667); the other checks use only airports with IATA codes (6,889
and 6,924). In contrast, code-drift takes all 135,326 endpoints, with a
missing ID treated as unknown expected owner where applicable.

| Full impact | Newly missing | Already missing | Restored |
|---|---:|---:|---:|
| ID | 0 | 0 | 0 |
| IATA | 147 | 42 | 163 |
| ID + IATA | 884 | 231 | 6 |

Of the 884 newly missing ID+code pairs, 719 are IST, 131 INC, 18 JGS and
16 GSM. Here `target_removed` means the exact pair is no longer present; it
does not prove that the airport closed or that a flight ceased.

| Changed code in both snapshots | Old ID | New ID | Historical endpoints | Expect old ID |
|---|---:|---:|---:|---:|
| IST | 1701 | 13696 | 719 | 719 |
| JGS | 6428 | 6964 | 18 | 18 |
| ISL | 13696 | 1701 | 0 | 0 |

Full code-drift totals: **737 changed references, 134,121 stable, 468
unresolved**. Stable means the directory owner of a code is unchanged, not
that the historical ID is correct. Unresolved means the code does not appear
in both directories. JGS may represent duplicate catalog entries; the
mapping alone cannot establish a physical relocation. ISL shows why the
complete list of changed mappings includes codes with no references.

The historical data was not tested in a production integration system.
The findings demonstrate the risk of using later dictionaries for historical
records. Preserve original IDs and date-appropriate code mappings; this
replay does not correct the upstream records or infer live operations.

## Data attribution

OpenFlights airport and route data © OpenFlights contributors; route data
from Airline Route Mapper. These three derived CSVs are distributed under
[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/);
individual contents are subject to [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/).
See [DATA-LICENSE](DATA-LICENSE) and [upstream source and terms](https://openflights.org/data.php).
The software license does not replace the data licenses. Not for navigation.

This replay and its benchmark output contain information from [OpenFlights](https://openflights.org/data.php), available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The [three machine-readable tables and reconstruction script](https://github.com/Kleinrat/MoonFriction/tree/v0.45.2/examples/openflights) are available free of charge. Keep the attribution and license links with the data. Public derivative databases must retain share-alike terms and offer machine-readable access to the derivative or reproducible changes. Credit the source and ODbL in public reports.
