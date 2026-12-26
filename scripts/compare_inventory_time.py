"""Use only public 0.44.8 and tagged 0.44.9 CI binaries. The 100k-entry inventory covers 10 selected files."""
import json
import platform
import statistics
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from test_native import encoded_state, reference, digest

windows = platform.system() == 'Windows'
label = 'windows-x64' if windows else 'linux-x64'
versions = ['0.44.8', '0.44.9']
archives = [Path(f'MoonFriction-{v}-native-{label}.zip') for v in versions]
old_hash = {'windows-x64': 'fd5656388244f6c7131a061190d4081152789a9bf0b5906d45cadaa26365a3a0',
            'linux-x64': 'c91d506a3a1efe71a68f70ed407778c67c619d6caac9e3ed6b1eab4757072400'}
assert digest(archives[0].read_bytes()) == old_hash[label]
verified = json.loads(Path('verified.json').read_bytes())
assert verified['version'] == versions[1]
report = dict(system=platform.platform(), files_in_inventory=100000, files_on_disk=10,
              selected=10, bytes_per_file=22, rounds=8, binaries={}, timing={}, archives={})
with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    bins = []
    for version, arc in zip(versions, archives):
        report["archives"][version] = digest(arc.read_bytes())
        member = 'MoonFriction/moonfriction' + ('.exe' if windows else '')
        with zipfile.ZipFile(arc) as src:
            program = Path(src.extract(member, work / version))
        program.chmod(0o755)
        actual = digest(program.read_bytes())
        if version == versions[1]:
            assert actual == verified['binary_sha256']
        assert subprocess.check_output([program, '--version'], text=True).strip() == 'moonfriction ' + version
        bins.append(program)
        report['binaries'][version] = actual
    data = work / 'data'
    data.mkdir()
    def row(i, revision):
        return f'id,stock\n{i:010d},{revision}\n'.encode()
    entries = {f'set-{i//1000}/{i:010d}.csv': digest(row(i, 1)) for i in range(100000)}
    original = encoded_state(entries, 1)
    root, base = reference(entries, 1)
    (work / 'state').write_bytes(original)
    changes = {}
    for i in range(0, 100000, 10000):
        name = f'set-{i//1000}/{i:010d}.csv'
        path = data / name
        path.parent.mkdir()
        path.write_bytes(row(i, 2))
        changes[name] = digest(row(i, 2))
    edits = dict(base=base, files=list(changes.items()))
    (work / 'edits').write_text(json.dumps(edits), encoding='utf-8')
    revised = {**entries, **changes}
    expected_root, expected_receipt = reference(revised, 2)
    expected_state = encoded_state(revised, 2)
    report.update(input_sha256=digest(original), output_sha256=digest(expected_state),
                  original_receipt=base, revised_receipt=expected_receipt)
    times = [[], []]
    for run in range(8):
        for j in (run % 2, 1 - run % 2):
            argv = [bins[j], 'shards', 'update', 'data', 'state', '--trusted-changes', 'edits', '--out', 'out']
            begin = time.perf_counter_ns()
            result = subprocess.run(argv, cwd=work, capture_output=True, timeout=90, check=True)
            elapsed = (time.perf_counter_ns() - begin) / 1e6
            reply = json.loads(result.stdout)
            assert reply['ok'] and reply['coverage'] == 'selected' and reply['count'] == 100000
            assert reply['checkedFiles'] == reply['changedFiles'] == 10 and reply['checkedBytes'] == 220
            assert reply['revision'] == 2 and reply['receipt'] == expected_receipt and reply['root'] == expected_root
            assert (work / 'state').read_bytes() == original and (work / 'out').read_bytes() == expected_state
            (work / 'out').unlink()
            times[j].append(round(elapsed, 3))
    for version, values in zip(versions, times):
        report['timing'][version] = dict(samples_ms=values, median_ms=statistics.median(values))
    report['reduction_pct'] = round(100*(1-statistics.median(times[1])/statistics.median(times[0])), 2)
print(json.dumps(report, indent=2))
Path('comparison.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
