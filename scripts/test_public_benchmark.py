"""Check benchmark guardrails (including intentionally wrong CLI output)."""
import argparse
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

from benchmark_public import DEFAULT_CACHE, FIXTURES, fixtures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, default=DEFAULT_CACHE)
    args = parser.parse_args()
    if not all((args.cache / name).is_file() for name in ('before.csv', 'after.csv')):
        raise SystemExit('Supply --cache DIR or prepare it with benchmark_public.py --download --cache DIR')
    with tempfile.TemporaryDirectory(prefix='moonfriction-public-test-') as directory:
        work = Path(directory)
        manifest = json.loads(FIXTURES.read_text(encoding='utf-8'))
        absent = work / 'absent'
        try:
            fixtures(work, manifest, absent)
        except SystemExit as error:
            assert '--download' in str(error) and '--cache' in str(error)
        else:
            raise AssertionError('missing offline cache passed')
        assert not absent.exists()
        with patch('benchmark_public.urlopen', return_value=BytesIO(b'truncated')):
            try:
                fixtures(work, manifest, absent, download=True)
            except AssertionError as error:
                assert 'checksum mismatch' in str(error)
            else:
                raise AssertionError('unverified download passed')
        assert not (absent / 'before.csv').exists()
        retried = work / 'retried'
        with patch('benchmark_public.time.sleep') as pause, patch('benchmark_public.urlopen', side_effect=[
            TimeoutError(), BytesIO((args.cache / 'before.csv').read_bytes()),
            BytesIO((args.cache / 'after.csv').read_bytes())]) as fetch:
            fixtures(work, manifest, retried, download=True)
            assert fetch.call_count == 3
            pause.assert_called_once_with(1)
        for side in ('before.csv', 'after.csv'):
            assert (retried / side).read_bytes() == (args.cache / side).read_bytes()
        corrupt = work / 'corrupt'
        corrupt.mkdir()
        before = corrupt / 'before.csv'
        before.write_bytes((args.cache / 'after.csv').read_bytes())
        try:
            fixtures(work, manifest, corrupt)
        except AssertionError as error:
            assert 'checksum mismatch' in str(error)
        else:
            raise AssertionError('swapped Austria snapshot passed')
        assert before.read_bytes() == (args.cache / 'after.csv').read_bytes()
        manifest['austria']['before_sha256'] = '0' * 64
        try:
            fixtures(work, manifest, args.cache)
        except AssertionError as error:
            assert 'checksum mismatch' in str(error)
        else:
            raise AssertionError('altered fixture checksum passed')
        # A program can emit valid JSON and an expected return code while giving
        # the wrong result. The independent comparator must fail this process.
        false_cli = work / 'false-cli.mjs'
        false_cli.write_text('console.log(JSON.stringify({ok:false,complete:true,report:{missing:[]}})); process.exitCode=1;\n',
                             encoding='utf-8')
        evidence = work / 'should-not-exist.json'
        run = subprocess.run([sys.executable, str(Path(__file__).with_name('benchmark_public.py')),
                              '--cache', str(args.cache), '--cli', str(false_cli), '--report', str(evidence)], capture_output=True, encoding='utf-8', timeout=60)
        assert run.returncode != 0 and 'diagnosis mismatch' in run.stderr, (run.returncode, run.stdout, run.stderr)
        assert not evidence.exists(), 'failed run must not emit successful evidence'
        print('public benchmark guardrails: passed')


if __name__ == '__main__':
    main()
