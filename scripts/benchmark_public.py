"""Reproducible omission and attribution benchmark (Python 3.9+ / Node 24+)."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
import zipfile

from test_csv_diagnosis import arguments as diagnosis_arguments, expected_report
from test_csv_trace import oracle as trace_oracle

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "examples/public-benchmark/cases.json"
AUSTRIA_COMMITS = {
    "before": "3b7588c3890b28942c9bb96a422024d0ff0cf14d",
    "after": "dc0bf9bf4a1558b40d004c3418e5fdc186fa4b65",
}
DEFAULT_CACHE = Path(os.environ.get("MF_AUSTRIA_CACHE", "work/austria-cache"))


def require(condition, explanation):
    if not condition:
        raise AssertionError(explanation)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        header = reader.fieldnames
        start = reader.line_num + 1
        rows = []
        for row in reader:
            require(None not in row and all(v is not None for v in row.values()), f"malformed row in {path}")
            rows.append((row, [start, reader.line_num]))
            start = reader.line_num + 1
    return header, rows


def write(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=header, lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


def keys(records, columns):
    result = defaultdict(list)
    for row, span in records:
        result[tuple(row[c] for c in columns)].append((row, span))
    return result


def diff_oracle(files, columns):
    """Independent Python full-row multiset and keyed logical CSV diff."""
    (h0, rows0), (h1, rows1) = [read(path) for path in files]
    stable = sorted(set(h0) & set(h1))
    old, new = keys(rows0, columns), keys(rows1, columns)
    result = dict(old_rows=len(rows0), new_rows=len(rows1), columns_added=sorted(set(h1)-set(h0)),
                  columns_removed=sorted(set(h0)-set(h1)), added=[], removed=[], changed=[], conflicts=[], unchanged=0)
    for key in old.keys() | new.keys():
        left, right = old.get(key, []), new.get(key, [])
        if not all(key) or len(left) > 1 or len(right) > 1:
            result['conflicts'].append(dict(key=list(key), reason='empty_key' if not all(key) else 'duplicate_key',
                                            old_lines=[s for _, s in left], new_lines=[s for _, s in right]))
        elif not right:
            (row, span), = left
            result['removed'].append(dict(key=list(key), lines=span, values=row))
        elif not left:
            (row, span), = right
            result['added'].append(dict(key=list(key), lines=span, values=row))
        else:
            (a, sa), (b, sb) = left[0], right[0]
            changes = [dict(field=c, before=a[c], after=b[c]) for c in stable if a[c] != b[c]]
            if changes:
                result['changed'].append(dict(key=list(key), old_lines=sa, new_lines=sb, fields=changes))
            else:
                result['unchanged'] += 1
    # This baseline compares old and new full logical rows, as bags (not text lines).
    # Retain column names so column reorder is not interpreted as data removal.
    a, b = [Counter(tuple(sorted(row.items())) for row, _ in data) for data in (rows0, rows1)]
    valid_old = sum(len(r) == 1 and all(k) and len(new.get(k, [])) <= 1 for k, r in old.items())
    return result, sum((a-b).values()), sum((b-a).values()), valid_old


def normalize_diff(report):
    result = dict(report)
    for name in ('added', 'removed', 'conflicts', 'changed'):
        result[name] = sorted(result[name], key=lambda r: r['key'])
        if name == 'changed':
            result[name] = [dict(r, fields=sorted(r['fields'], key=lambda item: item['field'])) for r in result[name]]
    return result


def measure_child(stats, command):
    """Fresh Python wrapper measures its one child; stdout/stderr transparently forwarded."""
    start = time.perf_counter()
    result = subprocess.run(command, check=False)
    rss = None
    try:
        import resource
        value = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        if sys.platform == 'darwin':
            rss = value / (1024**2)
        elif sys.platform.startswith('linux'):
            rss = value / 1024
    except ImportError:
        pass
    Path(stats).write_text(json.dumps({'wall_seconds': round(time.perf_counter()-start, 6),
                                       'peak_child_rss_mib': round(rss, 3) if rss is not None else None}),
                          encoding='utf-8')
    return result.returncode


def measured(command, work, tag):
    temp = work / ('temp-' + tag)
    temp.mkdir()
    stats = work / (tag + '-measurement.json')
    env = dict(os.environ, TMPDIR=str(temp), TMP=str(temp), TEMP=str(temp), PYTHONDONTWRITEBYTECODE='1')
    started = time.perf_counter()
    run = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--_measure', str(stats), *map(str, command)],
                         capture_output=True, encoding='utf-8', env=env, timeout=120)
    require(stats.exists(), f"measurement failed: {tag}: {run.stderr[:1200]}")
    metrics = json.loads(stats.read_text(encoding='utf-8'))
    metrics['wrapper_wall_seconds'] = round(time.perf_counter()-started, 6)
    metrics['exit_code'] = run.returncode
    metrics['stdout_bytes'] = len(run.stdout.encode('utf-8'))
    metrics['stderr_bytes'] = len(run.stderr.encode('utf-8'))
    metrics['scratch_final_bytes'] = sum(p.stat().st_size for p in temp.rglob('*') if p.is_file())
    metrics['scratch_peak_bytes'] = None  # Not a peak measurement; files can be unlinked during execution.
    require(run.returncode in (0, 1, 2) and (run.stdout or run.stderr), f"{tag}: {run.stderr[:1200]}")
    return run, metrics


def cli_report(cli, work, name, operation, params, status):
    run, metrics = measured(['node', cli, 'csv', operation, *params], work, name)
    require(run.returncode == status, f"{name}: expected exit={status}, got={run.returncode}; {run.stderr[:1000]}")
    require(not (run.stderr if status < 2 else run.stdout), f"{name}: unexpected output stream")
    response = json.loads(run.stderr if status == 2 else run.stdout)
    require(response.get('complete') == (status < 2) and response.get('ok') == (status == 0), f"{name}: invalid status")
    if status == 2:
        require('report' not in response, f"{name}: invalid input must not produce report")
        return response, metrics
    return response['report'], metrics


def oracle_result(spec):
    files = list(map(Path, spec['files']))
    report = expected_report(files, spec['keys'], spec['groups'], spec['child_keys'], spec['refs'], 1, 0)
    diff, removed, added, valid_old = diff_oracle(files[:2], spec['keys'])
    return dict(diagnosis=report, diff=diff, full_rows_removed=removed, full_rows_added=added, valid_old_keys=valid_old)


def scenario(name, source, files, key, group, missing, child=(), refs=(), score=True):
    return dict(name=name, source=source, files=list(map(str, files)), keys=list(key), groups=list(group),
                child_keys=list(child), refs=list(refs), expected_missing=missing, score=score)


def flags(flag, values):
    return [arg for col in values for arg in (flag, col)]


def austria_csv(cache, side, expected, download):
    """Read the pinned original bytes. Never replace user-supplied snapshots."""
    path = cache / (side + '.csv')
    url = f'https://raw.githubusercontent.com/martj42/international_results/{AUSTRIA_COMMITS[side]}/results.csv'
    cached = path.is_file()
    if cached:
        data = path.read_bytes()
    else:
        if not download:
            raise SystemExit(f'Missing {path}. Use --download --cache DIR once online or provide '
                             f'before.csv and after.csv from examples/austria-correction/README.md')
        for attempt in range(3):
            try:
                with urlopen(url, timeout=45) as response:
                    data = response.read(4 * 1024 * 1024)
                break
            except OSError as error:
                if attempt == 2 or getattr(error, "code", 500) < 500:
                    raise SystemExit(f'Cannot fetch {url}: {error}. Supply the verified files with --cache DIR.') from error
                time.sleep(2 ** attempt)
    require(hashlib.sha256(data).hexdigest() == expected, f'Austria {side} checksum mismatch: {path}')
    if not cached:
        cache.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as output:
            output.write(data)
    return data


def fixtures(work, manifest, cache, download=False):
    examples = ROOT / 'examples'
    for filename, digest in manifest['static_fixture_sha256'].items():
        require(sha(ROOT / filename) == digest, f'{filename}: pinned fixture checksum mismatch')
    paths = {}
    for side in ('before', 'after'):
        path = work / ('austria-' + side + '.csv')
        paths[side] = path
        path.write_bytes(austria_csv(cache, side, manifest['austria'][side+'_sha256'], download))
    ak, ag = ('date','home_team','away_team'), ('country','city')
    cases = [
        scenario('austria-correction-reversed', 'real_historical_correction', [paths['after'], paths['before']], ak, ag,
                 manifest['austria']['missing_keys']),
        scenario('austria-forward', 'real_correction_negative_control', [paths['before'], paths['after']], ak, ag, []),
    ]
    iana, membership = [examples / 'iana-tzdb' / (n+'.csv') for n in ('zones','memberships')]
    require(sha(iana) == manifest['iana_zones_sha256'] and sha(membership) == manifest['iana_memberships_sha256'], 'IANA checksums mismatch')
    header, zone_records = read(iana)
    replacement = 'Benchmark/Artificial-Zurich'
    modified = [dict(r, zone=replacement) if r['zone']=='Europe/Zurich' else r for r, _ in zone_records]
    injected = write(work / 'iana-replacement.csv', header, modified[::-1])
    reordered = write(work / 'iana-reordered.csv', header[::-1], [r for r, _ in zone_records][::-1])
    cases += [scenario('iana-equal-group-replacement', 'public_data_controlled_mutation', [iana, injected, membership, membership],
                       ['zone'], ['country_codes'], [['Europe/Zurich']], ['zone','country'], ['zone']),
              scenario('iana-header-row-reorder', 'public_data_negative_control', [iana,reordered], ['zone'], ['country_codes'], [])]
    transit = examples / 'transit-replay'
    times = lambda week: transit / week / 'stop_times.txt'
    stops = lambda week: transit / week / 'stops.txt'
    cases += [scenario('transit-missing-stop-time', 'synthetic_bus_omission', [times('week-1'), times('missing-stop')],
                       ['trip_id','stop_sequence'], ['trip_id'], [['T1','2']]),
              scenario('transit-reference-edited', 'synthetic_bus_negative_control', [times('week-1'), times('week-3')],
                       ['trip_id','stop_sequence'], ['trip_id'], []),
              scenario('transit-removed-stop-catalog', 'synthetic_bus_target_removal',
                       [stops('week-1'),stops('week-2'),times('week-1'),times('week-2')],
                       ['stop_id'], ['stop_name'], [['001']], ['trip_id','stop_sequence'], ['stop_id'])]
    store = examples / 'store-counts'
    files = [store / (n+'.csv') for n in ('before','after','before-orders','after-orders')]
    cases += [scenario('store-offset-references', 'synthetic_store_omission', files, ['流水号'], ['商品','门店'],
                       [['B02'],['B03']], ['订单号'], ['流水号'])]
    # Artificial multi-period statistical panel: values intentionally change between
    # periods; stable row identities are region + series. No official statistics.
    rng = random.Random(manifest['seed'])
    header = ['region','series','district','indicator','value','note']
    panel = []
    for i in range(8):
        for j in range(24):
            panel.append(dict(region=f'R{i:02}', series=f'{j+1:03}', district=f'D{i%4}', indicator=f'I{j%6}',
                              value=str(rng.randrange(100, 10000)), note='Revision pending\nsecond physical line' if j==0 else 'unchanged'))
    require(len(panel)==manifest['panel']['rows'], 'synthetic panel cardinality drift')
    first = write(work / 'panel-period-1.csv', header, panel)
    revised = [dict(r, value=str(int(r['value'])+rng.randrange(1, 11))) for r in panel]
    rng.shuffle(revised)
    second = write(work / 'panel-period-2.csv', header[::-1], revised)
    keys_panel, groups_panel = ['region','series'], ['district','indicator']
    label = manifest['panel']['missing_keys']
    def variant(name, dropped, replacements=0, moved=False, conflict=False):
        targets = set(map(tuple,dropped))
        rows = [dict(r) for r in revised if (r['region'], r['series']) not in targets]
        originals = [r for r in revised if (r['region'], r['series']) in targets]
        for j in range(replacements):
            r = originals[j % len(originals)]
            rows.append(dict(r, series=f'REPLACEMENT-{j}', note='artificial replacement'))
        if moved:
            for r in rows:
                if (r['region'],r['series'])==('R03','001'):
                    r['district']='D-new'
        if conflict:
            rows.append(dict(next(r for r in rows if (r['region'],r['series'])==('R04','001'))))
            rows.append(dict(rows[0], region='', series='missing-component'))
        return write(work / (name+'.csv'), header, rows)
    third = variant('panel-period-3-unbalanced', label['unbalanced'])
    fourth = variant('panel-period-4-balanced', label['balanced'], replacements=2)
    fifth = variant('panel-period-5-offset', label['offset'], replacements=2)
    moved = variant('panel-move-only', [], moved=True)
    duplicate = variant('panel-conflict-control', [], conflict=True)
    cases += [scenario('panel-normal-revision', 'synthetic_statistics_negative_control', [first,second], keys_panel,groups_panel, []),
              scenario('panel-unbalanced-loss', 'synthetic_statistics_omission', [second,third], keys_panel,groups_panel,label['unbalanced']),
              scenario('panel-balanced-loss', 'synthetic_statistics_omission', [second,fourth], keys_panel,groups_panel,label['balanced']),
              scenario('panel-growth-offset-loss', 'synthetic_statistics_omission', [second,fifth], keys_panel,groups_panel,label['offset']),
              scenario('panel-group-move', 'synthetic_statistics_negative_control', [second,moved], keys_panel,groups_panel,[]),
              scenario('panel-conflict-not-confirmed-loss', 'synthetic_statistics_conflict_control', [second,duplicate], keys_panel,groups_panel,[])]
    return cases


def diagnosis_status(report):
    impact = report['impact'] or {}
    return int(bool(report['missing'] or report['conflicts'] or report['counts']['alert_count'] or impact.get('child_conflicts') or
                    any(r['new_status'] in ('missing','ambiguous') for r in impact.get('findings', []))))


def quality(report):
    # Denominators are independently enumerated from the SQLite report (not from
    # the CLI). Every field is compared exactly before computing a success count.
    attribution = len(report['missing']) * 2 + len((report['impact'] or {}).get('findings', []))
    def span_fields(records):
        return sum(bool(v) for record in records for name, v in record.items() if name.endswith('_lines'))
    locations = sum(span_fields(report[name]) for name in ('missing','added','moved','conflicts'))
    impact = report['impact'] or {}
    locations += span_fields(impact.get('child_conflicts', [])) + span_fields(impact.get('findings', []))
    return attribution, locations


def check_case(spec, cli, work):
    name = spec['name']
    folder = work / name
    folder.mkdir()
    spec_path = folder / 'spec.json'
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding='utf-8')
    run, reference_usage = measured([sys.executable, Path(__file__).resolve(), '--_oracle', spec_path], folder, 'python-reference')
    require(run.returncode==0 and not run.stderr, f'{name}: Python/SQLite reference failed: {run.stderr[:1800]}')
    reference = json.loads(run.stdout)
    expected, expected_diff = reference['diagnosis'], reference['diff']
    expected_keys = sorted([row['key'] for row in expected['missing']])
    if spec['score']:
        require(expected_keys == sorted(spec['expected_missing']), f'{name}: input oracle disagrees with predeclared missing labels')
    actual, diagnosis_usage = cli_report(cli, folder, 'diagnose', 'diagnose',
        diagnosis_arguments(spec['files'], spec['keys'], spec['groups'], spec['child_keys'], spec['refs']), diagnosis_status(expected))
    for field, value in expected.items():
        require(field in actual and actual[field] == value, f'{name}: diagnosis mismatch at {field}')
    counts, counts_usage = cli_report(cli, folder, 'counts', 'counts',
        [*spec['files'][:2], *flags('--group', spec['groups'])], int(expected['counts']['alert_count']>0))
    require(counts == expected['counts'], f'{name}: counts mismatch')
    diff, diff_usage = cli_report(cli, folder, 'diff', 'diff',
        [*spec['files'][:2], *flags('--key', spec['keys'])], int(bool(expected_diff['conflicts'])))
    require(normalize_diff(diff) == normalize_diff(expected_diff), f'{name}: keyed CSV diff mismatch')
    require(sorted([row['key'] for row in diff['removed']]) == expected_keys, f'{name}: diff removal keys mismatch')
    attribution, locations = quality(expected)
    old_rows,new_rows = counts['old_rows'],counts['new_rows']
    truth_groups = {tuple(row['group']) for row in expected['missing']}
    truth_keys = {tuple(key) for key in (spec['expected_missing'] if spec['score'] else expected_keys)}
    diagnosed_keys = {tuple(row['key']) for row in actual['missing']}
    diff_keys = {tuple(row['key']) for row in diff['removed']}
    def identity_confusion(predicted):
        return dict(tp=len(truth_keys & predicted), fp=len(predicted-truth_keys), fn=len(truth_keys-predicted),
                    tn=reference['valid_old_keys']-len(truth_keys | predicted))
    alerted_groups = {tuple(row['key']) for row in counts['changes'] if row['alert']}
    return dict(name=name, source=spec['source'], score=spec['score'], key_columns=spec['keys'], group_columns=spec['groups'],
                files=[dict(bytes=Path(p).stat().st_size, sha256=sha(Path(p))) for p in spec['files']],
                old_rows=old_rows, new_rows=new_rows, old_groups=counts['old_groups'], new_groups=counts['new_groups'],
                expected_missing_keys=spec['expected_missing'] if spec['score'] else None,
                oracle_missing_keys=expected_keys, diagnose_missing=[r for r in actual['missing']],
                group_alerts=sorted(alerted_groups), key_conflicts=len(actual['conflicts']),
                child_findings=(actual['impact'] or {}).get('findings', []),
                moved_keys=len(actual['moved']), added_keys=len(actual['added']),
                csv_diff=dict(removed=len(diff['removed']), added=len(diff['added']), changed=len(diff['changed']), unchanged=diff['unchanged']),
                full_row_multiset_diff=dict(removed=reference['full_rows_removed'], added=reference['full_rows_added']),
                classification=dict(row_count_drop=old_rows>new_rows, group_count_drop=bool(alerted_groups),
                    full_row_multiset_diff=reference['full_rows_removed']>0, keyed_csv_diff=bool(diff['removed']),
                    moonfriction_diagnose=bool(actual['missing'])),
                group_omission_detection=dict(tp=len(truth_groups & alerted_groups), fp=len(alerted_groups-truth_groups),
                    fn=len(truth_groups-alerted_groups), tn=counts['unchanged_groups']+len(counts['changes'])-len(truth_groups|alerted_groups)),
                diagnose_identity_detection=identity_confusion(diagnosed_keys),
                keyed_diff_identity_detection=identity_confusion(diff_keys),
                attribution=dict(correct=attribution,total=attribution), physical_span_checks=dict(correct=locations,total=locations),
                resources=dict(python_csv_sqlite_reference=reference_usage, moonfriction_diagnose=diagnosis_usage,
                               moonfriction_counts=counts_usage, moonfriction_keyed_csv_diff=diff_usage))


def ratio(num, den):
    return num/den if den else None


def summarize(cases):
    scored = [case for case in cases if case['score']]
    counts = {}
    for method in scored[0]['classification']:
        total = Counter()
        for case in scored:
            truth, pred = bool(case['expected_missing_keys']), case['classification'][method]
            total['tp' if truth and pred else 'fn' if truth else 'fp' if pred else 'tn'] += 1
        t = {k:total[k] for k in ('tp','fn','fp','tn')}
        counts[method] = dict(t, detection_rate=ratio(t['tp'],t['tp']+t['fn']), false_positive_rate=ratio(t['fp'],t['fp']+t['tn']))
    def merged(field):
        total = Counter()
        for case in scored:
            total.update(case[field])
        return dict(total)
    def confusion(field):
        v = merged(field)
        return dict(v, detection_rate=ratio(v['tp'],v['tp']+v['fn']), false_positive_rate=ratio(v['fp'],v['fp']+v['tn']))
    def accuracy(field):
        v = merged(field)
        return dict(v, accuracy=ratio(v['correct'],v['total']))
    return dict(scored_cases=len(scored), positive_cases=sum(bool(c['expected_missing_keys']) for c in scored),
                negative_cases=sum(not c['expected_missing_keys'] for c in scored), scenario_level=counts,
                group_alert_level=confusion('group_omission_detection'),
                diagnose_identity_level=confusion('diagnose_identity_detection'), keyed_diff_identity_level=confusion('keyed_diff_identity_detection'),
                attribution=accuracy('attribution'), physical_spans=accuracy('physical_span_checks'))


def trace_check(cli, work):
    folder = work / 'trace'
    folder.mkdir()
    plan = ROOT / 'examples/csv-trace/plan.json'
    report, usage = cli_report(cli, folder, 'trace', 'trace', [str(plan)], 1)
    trace_oracle(plan, report)
    roots = report['roots']
    require(len(roots)==1 and roots[0]['root']['key']==['north','001'], 'fixed trace root does not match')
    expected = [('orders',['A'],1),('shipments',['S1'],2),('events',['E1'],2),('events',['E3'],2),('audits',['T1'],3)]
    affected = [(a['target']['table'],a['target']['key'],a['hops']) for a in roots[0]['affected']]
    require(affected==expected and roots[0]['root']['old_lines']==[2,3], 'fixed trace labels mismatch')
    return dict(root=roots[0]['root'], affected=roots[0]['affected'], affected_count=len(affected),
                direct_count=sum(h==1 for _,_,h in affected), potential_count=sum(h>1 for _,_,h in affected), resources=usage)


def invalid_check(cli, work):
    folder = work / 'invalid'
    folder.mkdir()
    before = folder / 'before.csv'
    after = folder / 'after.csv'
    before.write_text('id,g\n001,A\n',encoding='utf-8')
    after.write_text('id,g\n001,"unterminated\n',encoding='utf-8')
    _, usage = cli_report(cli, folder, 'diagnose-invalid', 'diagnose',
                          [str(before),str(after),'--key','id','--group','g'],2)
    return dict(rejected_incomplete=True, resources=usage)


def mbta_cases(archives, work):
    manifest = json.loads((ROOT / 'docs/benchmarks/transit-replay-manifest.json').read_text(encoding='utf-8'))
    files = []
    for sample in manifest['samples']:
        original = archives / (sample['sample_date']+'.zip')
        require(sha(original)==sample['sha256'], f'{original.name}: MBTA archive checksum mismatch')
        path = work / ('mbta-'+sample['sample_date']+'.csv')
        with zipfile.ZipFile(original) as archive:
            path.write_bytes(archive.read('stops.txt'))
        files.append(path)
    # The historical archive is an observational comparison only. Real service
    # changes do not constitute known omissions, so these pairs are unscored.
    return [scenario('mbta'+b.stem[4:], 'real_historical_observational_pair', [a,b], ['stop_id'], ['location_type'], None, score=False)
            for a,b in zip(files, files[1:])]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, default=DEFAULT_CACHE,
                        help='Austria before.csv and after.csv (default MF_AUSTRIA_CACHE or work/austria-cache)')
    parser.add_argument('--download', action='store_true',
                        help='fetch missing Austria CSVs from two fixed upstream commits and verify before caching')
    parser.add_argument('--prepare-only', action='store_true',
                        help='check and optionally cache the two input files without running the benchmark')
    parser.add_argument('--cli', type=Path, default=ROOT/'scripts/cli.mjs')
    parser.add_argument('--report', type=Path, help='write JSON evidence to this file (stdout by default)')
    parser.add_argument('--mbta-archives', type=Path, help='optional directory with the five pinned MBTA ZIP files; never downloads')
    args = parser.parse_args()
    require(__debug__, 'do not run with python -O; imported independent oracles use assertions')
    require(sys.version_info >= (3,9), 'Python 3.9+ required')
    manifest = json.loads(FIXTURES.read_text(encoding='utf-8'))
    if args.prepare_only:
        if args.report or args.mbta_archives:
            parser.error('--prepare-only cannot write reports or compare transit feeds')
        for side in ('before', 'after'):
            data = austria_csv(args.cache, side, manifest['austria'][side+'_sha256'], args.download)
            print(side, len(data), hashlib.sha256(data).hexdigest())
        return
    node = subprocess.check_output(['node','--version'], encoding='utf-8').strip()
    require(int(node[1:].split('.')[0])>=24, 'Node.js 24+ required')
    require(args.cli.is_file(), f'CLI missing: {args.cli}')
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='moonfriction-public-') as directory:
        work = Path(directory)
        options = fixtures(work, manifest, args.cache, args.download)
        if args.mbta_archives:
            options += mbta_cases(args.mbta_archives,work)
        results = [check_case(spec,args.cli.resolve(),work) for spec in options]
        trace = trace_check(args.cli.resolve(),work)
        malformed = invalid_check(args.cli.resolve(),work)
        result = dict(protocol_version=manifest['version'], seed=manifest['seed'], fixture_manifest_sha256=sha(FIXTURES),
                      environment=dict(platform=platform.platform(), machine=platform.machine(), python=platform.python_version(),
                                       node=node, sqlite=sqlite3.sqlite_version), summary=summarize(results), cases=results,
                      trace=trace, malformed_input=malformed, mbta_optional_included=bool(args.mbta_archives),
                      peak_scratch_bytes=None, wall_seconds=round(time.perf_counter()-started, 6))
    payload = json.dumps(result, ensure_ascii=False, indent=2)+'\n'
    if args.report:
        args.report.write_text(payload,encoding='utf-8')
    else:
        sys.stdout.write(payload)


if __name__ == '__main__':
    if len(sys.argv)>2 and sys.argv[1]=='--_measure':
        sys.exit(measure_child(sys.argv[2], sys.argv[3:]))
    elif len(sys.argv)==3 and sys.argv[1]=='--_oracle':
        print(json.dumps(oracle_result(json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))),ensure_ascii=False))
    else:
        main()
