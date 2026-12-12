"""Compare two published MBTA feeds, including the physical lines of every change."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

from test_diagnose_external import ROOT, arguments, assert_report, oracle


def replay(archives, directory):
    index = json.loads((ROOT / 'docs/benchmarks/transit-replay-manifest.json').read_text(encoding='utf8'))
    dates = ['20250110', '20250117']
    files = []
    for day in dates:
        entry, = [s for s in index['samples'] if s['sample_date'] == day]
        archive = archives / (day + '.zip')
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == entry['sha256']
        file = directory / (day + '.csv')
        with zipfile.ZipFile(archive) as z, z.open('stop_times.txt') as stream, file.open('wb') as out:
            shutil.copyfileobj(stream, out)
        files.append(file)

    keys, groups = ['trip_id', 'stop_sequence'], ['stop_id']
    cmd = arguments(ROOT / 'scripts/cli.mjs', files, keys, groups, memory=4, heap_mib=256)
    result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', timeout=600)
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr[:1000])
    expected = oracle(files, keys, groups, db_file=str(directory / 'check.db'), unique=True)
    summary = assert_report(result.stdout, result.stderr, result.returncode, expected)
    assert summary['old_rows'] + summary['new_rows'] == 3322870
    examples = {}
    for event in expected[0]:
        examples.setdefault(event['type'], event)
    return dict(dates=dates, keys=keys, groups=groups, summary=summary, samples=examples,
                sqlite_verified=True, meaning='Snapshot differences only. A changed service schedule may be intentional.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archives', type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        print(json.dumps(replay(args.archives, Path(temp)), indent=2))
