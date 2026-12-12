"""Check benchmark guardrails (including intentionally wrong CLI output)."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from benchmark_public import FIXTURES, fixtures


def main():
    with tempfile.TemporaryDirectory(prefix='moonfriction-public-test-') as directory:
        work = Path(directory)
        manifest = json.loads(FIXTURES.read_text(encoding='utf-8'))
        manifest['austria']['before_sha256'] = '0' * 64
        try:
            fixtures(work, manifest)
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
                              '--cli', str(false_cli), '--report', str(evidence)], capture_output=True, encoding='utf-8', timeout=60)
        assert run.returncode != 0 and 'diagnosis mismatch' in run.stderr, (run.returncode, run.stdout, run.stderr)
        assert not evidence.exists(), 'failed run must not emit successful evidence'
        print('public benchmark guardrails: passed')


if __name__ == '__main__':
    main()
