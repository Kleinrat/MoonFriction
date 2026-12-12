"""Replay a historical data correction using local snapshots. Python 3.9+."""
import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import zipfile

HERE = Path(__file__).resolve().parent
COLUMNS = ['sample', 'sepal_length', 'sepal_width', 'petal_length', 'petal_width', 'class']
CONFIG = json.loads((HERE / 'case.json').read_text(encoding='utf-8'))
RAW = 'https://raw.githubusercontent.com/scikit-learn/scikit-learn/'


def equal(actual, expected, label):
    if actual != expected:
        raise ValueError(f'{label}: {actual!r} != {expected!r}')


def checked(data, digest, name):
    equal(sha256(data).hexdigest(), digest, name)
    return data


def remote(url, digest):
    response = subprocess.check_output(['curl', '-qfsSL', '--proto', '=https', '--retry', '2',
                                        '--max-time', '25', url])
    return checked(response, digest, url)


def inputs(online):
    archive = checked((HERE / 'iris.zip').read_bytes(), CONFIG['archive_sha256'], 'iris.zip')
    checked((HERE / 'COPYING').read_bytes(), CONFIG['copying_sha256'], 'COPYING')
    if online:
        remote(CONFIG['archive'], CONFIG['archive_sha256'])
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        checked(z.read('iris.names'), CONFIG['names_sha256'], 'iris.names')
        for phase in ('before', 'after'):
            cfg = CONFIG[phase]
            base = RAW + cfg['revision'] + '/'
            if online:
                remote(base + 'sklearn/datasets/data/iris.csv', cfg['source_sha256'])
                remote(base + 'COPYING', CONFIG['copying_sha256'])
                docs = remote(base + 'doc/modules/clustering.rst', cfg['docs_sha256'])
                equal((cfg['score_prefix'] + '...').encode() in docs, True, 'documented score')
            source = (HERE / (cfg['revision'] + '.csv')).read_bytes()
            checked(source, cfg['source_sha256'], phase)
            meta, *rows = csv.reader(io.StringIO(source.decode('ascii')))
            equal(meta, ['150', '4', 'setosa', 'versicolor', 'virginica'], phase)
            decoded = [row[:4] + ['Iris-' + meta[2 + int(row[4])]] for row in rows]
            variant = checked(z.read(cfg['member']), cfg['member_sha256'], cfg['member'])
            original = [r for r in csv.reader(io.StringIO(variant.decode('ascii'))) if r]
            equal(len(original), 150, phase)
            equal(decoded, original, 'scikit-learn vs UCI')
            buf = io.StringIO()
            writer = csv.writer(buf, lineterminator='\n')
            writer.writerow(COLUMNS)
            writer.writerows([i, *row] for i, row in enumerate(decoded, 1))
            expected = checked(buf.getvalue().encode('ascii'), cfg['input_sha256'], phase)
            path = HERE / (phase + '.csv')
            equal(path.read_bytes(), expected, path.name)
            yield phase, path


def score(points):
    def distance(x, y):
        return sum((a - b) ** 2 for a, b in zip(x, y))

    def mean(group):
        return tuple(sum(column) / len(group) for column in zip(*group))

    centers = [points[i] for i in (0, 50, 100)]
    for _ in range(100):
        groups = [[], [], []]
        for x in points:
            i = min(range(3), key=lambda j: distance(x, centers[j]))
            groups[i].append(x)
        updated = [mean(group) for group in groups]
        if centers == updated:
            break
        centers = updated
    else:
        raise RuntimeError('Lloyd iteration failed to converge')
    center = mean(points)
    within = sum(distance(x, c) for c, group in zip(centers, groups) for x in group)
    between = sum(len(g) * distance(c, center) for c, g in zip(centers, groups))
    return {'sizes': list(map(len, groups)), 'calinski_harabasz': round(between / 2 / (within / 147), 9)}


def counts(db, tables, fields):
    cols = ','.join(fields)
    def groups(table):
        sql = f'SELECT {cols}, COUNT(*) FROM {table} GROUP BY {cols}'
        return {tuple(r[:-1]): r[-1] for r in db.execute(sql)}
    a, b = map(groups, tables)
    changes = []
    for key in sorted(a.keys() | b.keys()):
        x, y = a.get(key, 0), b.get(key, 0)
        if x == y:
            continue
        kind = 'added' if not x else 'disappeared' if not y else 'decreased' if y < x else 'increased'
        changes.append(dict(key=list(key), kind=kind, old_count=x, new_count=y, delta=y-x, alert=y<x))
    alerts = sum(row['alert'] for row in changes)
    report = dict(group_by=fields, min_loss=1, min_percent=0,
                  old_rows=sum(a.values()), new_rows=sum(b.values()),
                  old_groups=len(a), new_groups=len(b), unchanged_groups=len(a.keys() | b.keys()) - len(changes),
                  alert_count=alerts, changes=changes)
    return dict(ok=not alerts, complete=True, report=report)


def diff(db, tables):
    a, b = tables
    changes = {}
    equal(db.execute(f'SELECT count(*) FROM {a} JOIN {b} USING(sample)').fetchone()[0], 150, 'matched keys')
    for field in sorted(COLUMNS[1:]):
        sql = (f'SELECT a.sample, a.rowid+1, b.rowid+1, a.{field}, b.{field} '
               f'FROM {a} a JOIN {b} b USING(sample) WHERE a.{field} <> b.{field}')
        for key, i, j, x, y in db.execute(sql):
            row = changes.setdefault(key, dict(key=[key], old_lines=[i, i], new_lines=[j, j], fields=[]))
            row['fields'].append(dict(field=field, before=x, after=y))
    report = dict(old_rows=150, new_rows=150, columns_added=[], columns_removed=[],
                  added=[], removed=[], changed=[changes[k] for k in sorted(changes)],
                  unchanged=150-len(changes), conflicts=[])
    return dict(ok=True, complete=True, report=report)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cli', type=Path, default=HERE.parents[1] / 'scripts/cli.mjs')
    parser.add_argument('--check', action='store_true', help='confirm the complete saved report')
    parser.add_argument('--online', action='store_true')
    args = parser.parse_args()
    db = sqlite3.connect(':memory:')
    paths = dict(inputs(args.online))
    result = {'measurements': {}, 'runs': {}}
    for phase, path in paths.items():
        with path.open(newline='', encoding='ascii') as f:
            header, *rows = csv.reader(f)
        equal(header, COLUMNS, phase)
        db.execute(f'CREATE TABLE {phase} (sample TEXT PRIMARY KEY, ' + ','.join(f + ' TEXT' for f in header[1:]) + ')')
        db.executemany(f'INSERT INTO {phase} VALUES (?,?,?,?,?,?)', rows)
        n = dict(db.execute(f'SELECT class, count(*) FROM {phase} GROUP BY class'))
        equal(sorted(n.values()), [50, 50, 50], phase)
        measure = score([tuple(map(float, row[1:5])) for row in rows])
        equal(str(measure['calinski_harabasz']).startswith(CONFIG[phase]['score_prefix']), True, phase)
        repeated = [sorted(map(int, group.split(','))) for group, in db.execute(
            f'SELECT group_concat(sample) FROM {phase} GROUP BY ' +
            ','.join(header[1:]) + ' HAVING COUNT(*) > 1')]
        result['measurements'][phase] = dict(classes=n, identical_rows=sorted(repeated), **measure)
    for name, pair in [('forward', ('before', 'after')), ('reverse', ('after', 'before')), ('self', ('after', 'after'))]:
        runs = result['runs'][name] = {}
        for task, fields in [('class', ['class']), ('combination', ['class', *COLUMNS[1:5]]), ('samples', ['sample'])]:
            op, flag = ('diff', '--key') if task == 'samples' else ('counts', '--group')
            expected = diff(db, pair) if op == 'diff' else counts(db, pair, fields)
            argv = ['node', str(args.cli), 'csv', op, *(str(paths[t]) for t in pair)]
            for field in fields:
                argv.extend([flag, field])
            proc = subprocess.run(argv, stdout=subprocess.PIPE, encoding='utf-8')
            equal(proc.returncode, int(not expected['ok']), name + '/' + task)
            actual = json.loads(proc.stdout)
            equal(actual, expected, name + '/' + task)
            runs[task] = dict(exit=proc.returncode, **actual)
    db.close()
    if args.check:
        equal(result, json.loads((HERE / 'result.json').read_text(encoding='utf-8')), 'stored report')
        print('Iris: 9 CLI reports and exit codes match SQLite. 150 observations, '
              '2 corrected samples, 3 changed values. Both clustering scores verified.')
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
