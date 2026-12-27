"""Replay an old-table review rule, then check it against two historical records."""
import argparse
from contextlib import closing
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import sqlite3
import subprocess
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / 'examples/iris-correction'
OLD = CASE / 'before.csv'
FIELDS = ['sepal_length', 'sepal_width', 'petal_length', 'petal_width', 'class']


def check(condition, message):
    if not condition:
        raise ValueError(message)


def observations(path):
    with path.open(encoding='ascii', newline='') as file:
        header, *rows = csv.reader(file, strict=True)
    check(header == ['sample', *FIELDS] and len(rows) == 150, f'{path.name}: shape')
    for i, row in enumerate(rows, 1):
        check(len(row) == len(header) and row[0] == str(i) and all(row),
              f'{path.name}: invalid observation {i}')
    return {int(row[0]): row[1:] for row in rows}


def sqlite_conflicts(rows):
    """Independent text grouping. Every record in these pinned CSVs spans one line."""
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('CREATE TABLE iris (sample INTEGER PRIMARY KEY, a TEXT, b TEXT, c TEXT, d TEXT, species TEXT)')
        db.executemany('INSERT INTO iris VALUES (?,?,?,?,?,?)', ((i, *r) for i, r in rows.items()))
        for *key, ids in db.execute('''SELECT a,b,c,d,species,group_concat(sample)
                                     FROM iris GROUP BY a,b,c,d,species HAVING count(*) > 1
                                     ORDER BY a,b,c,d,species'''):
            lines = [[i + 1, i + 1] for i in sorted(map(int, ids.split(',')))]
            yield dict(key=key, reason='duplicate_key', old_lines=lines, new_lines=lines)


def review(keys, size, expected):
    command = ['node', str(ROOT / 'scripts/cli.mjs'), 'csv', 'diff', str(OLD), str(OLD)]
    for field in keys:
        command.extend(['--key', field])
    result = subprocess.run(command, stdout=subprocess.PIPE, encoding='utf-8')
    check(result.returncode == int(bool(expected)), f'csv diff: unexpected exit for {keys}')
    body = json.loads(result.stdout)
    report = dict(old_rows=size, new_rows=size, columns_added=[], columns_removed=[],
                  added=[], removed=[], changed=[], conflicts=expected,
                  unchanged=size - sum(len(item['old_lines']) for item in expected))
    check(body == dict(ok=not expected, complete=True, report=report),
          f'csv diff: report disagrees with independent grouping for {keys}')
    return [[start - 1 for start, end in group['old_lines']] for group in body['report']['conflicts']]


def freeze():
    """Only before.csv is required. All selections precede the archive and Git comparison."""
    rows = observations(OLD)
    groups = review(FIELDS, len(rows), list(sqlite_conflicts(rows)))
    sample_groups = review(['sample'], len(rows), [])
    decisions = {
        'moonfriction': frozenset(i for group in groups for i in group),
        'except_first': frozenset(i for group in groups for i in group[1:]),
        'except_last': frozenset(i for group in groups for i in group[:-1]),
        'sample_key': frozenset(i for group in sample_groups for i in group),
        'review_all': frozenset(rows),
    }
    frozen = dict(input_sha256=sha256(OLD.read_bytes()).hexdigest(), samples=len(rows),
                  rule='review every member of duplicate_key', keys=FIELDS, groups=groups)
    # Include every decision, even the unflagged rows, in the digest.
    payload = dict(frozen, selections={name: sorted(ids) for name, ids in decisions.items()})
    encoded = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('ascii')
    frozen['decisions_sha256'] = sha256(encoded).hexdigest()
    return frozen, decisions


def labels(frozen):
    # Reuse the original replay's byte checks and full Git-to-UCI row comparisons.
    replay = runpy.run_path(str(CASE / 'run.py'))
    paths = dict(replay['inputs'](online=False))
    source = replay['CONFIG']
    check(source['before']['input_sha256'] == frozen['input_sha256'], 'old snapshot changed')
    before, after = observations(paths['before']), observations(paths['after'])
    revised = {i: after[i] for i in before if before[i] != after[i]}
    with ZipFile(CASE / 'iris.zip') as archive:
        text = archive.read('iris.names').decode('ascii')
    errata = {}
    for number, values in re.findall(r'The (\d+)(?:st|nd|rd|th) sample(?: should be)?: ([^\r\n]+)', text):
        sample = int(number)
        check(sample not in errata, 'duplicate UCI correction')
        errata[sample] = next(csv.reader([values], strict=True))
    check(errata and errata == revised, 'UCI errata and full revision differ')
    changes = [dict(sample=i, field=field, before=x, after=y)
               for i in revised for field, x, y in zip(FIELDS, before[i], after[i]) if x != y]
    evidence = dict(before=source['before']['revision'], after=source['after']['revision'],
                    case_sha256=sha256((CASE / 'case.json').read_bytes()).hexdigest(),
                    uci_errata=sorted(errata), changes=changes)
    return evidence, set(before), set(revised), set(errata)


def score(population, flags, positive, negative):
    unknown = population - positive - negative
    return dict(review=len(flags), tp=len(flags & positive), fp=len(flags & negative),
                fn=len(positive - flags), tn=len(negative - flags),
                unknown=len(unknown), unknown_review=len(flags & unknown))


def evaluate(frozen, decisions):
    evidence, population, revised, errata = labels(frozen)
    return dict(design='retrospective', frozen=frozen, evidence=evidence,
                revision={k: score(population, v, revised, population - revised)
                          for k, v in decisions.items()},
                errata_only={k: score(population, v, errata, set()) for k, v in decisions.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--freeze-only', action='store_true', help='inspect old-table decisions without labels')
    args = parser.parse_args()
    frozen, decisions = freeze()
    if args.freeze_only:
        print(json.dumps(frozen, indent=2))
        return
    report = evaluate(frozen, decisions)
    check(json.dumps(report, indent=2) + '\n' == (CASE / 'audit.json').read_text(encoding='ascii'),
          'Iris audit differs from the pinned report')
    print('Iris revision:', report['revision']['moonfriction'])
    print('Iris errata only:', report['errata_only']['moonfriction'])


if __name__ == '__main__':
    main()
