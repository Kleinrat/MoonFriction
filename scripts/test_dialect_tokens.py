"""Exchange string-separated CSV with Ruby CSV and check snapshot migration."""
import argparse
import csv
import io
import json
from pathlib import Path
import subprocess
import tempfile


SCRIPTS = Path(__file__).resolve().parent
CLI = SCRIPTS / 'cli.mjs'
RUBY = r'''
require 'csv'
require 'json'
request = JSON.parse(STDIN.read)
options = {col_sep: request['delimiter'], row_sep: request['lineTerminator']}
# Older Ruby writers do not always quote a custom row separator on their own.
wire = CSV.generate(**options, force_quotes: true) do |out|
  request['rows'].each { |row| out << row }
end
raise 'Ruby round trip changed data' unless CSV.parse(wire, **options) == request['rows']
begin
  CSV.parse(wire + '5' + options[:col_sep] + '"unfinished', **options)
  raise 'Ruby accepted an unfinished field'
rescue CSV::MalformedCSVError
end
puts JSON.generate({version: CSV::VERSION, wire: wire})
'''


def run(*args, status=0, cli=CLI):
    result = subprocess.run(['node', cli, *args], capture_output=True, encoding='utf8')
    assert result.returncode == status, (args, result.stdout, result.stderr)
    return json.loads(result.stdout)


def exercise(directory):
    cases = [('||', '<E>'), ('::', '\n'), (',', '<E>'), ('<c>', '<r>'),
             ('||', '\r\n'), ('||', '\r'), ('||', '\n\n')]
    requests, expected = [], []
    for sep, term in cases:
        rows = [['id', 'note'], ['1', 'foo' + sep + 'x'], ['2', 'bar' + term + 'x'],
                ['3', '"x"'], ['4', '茶🍃\r\ncafé\rtest\nend']]
        dialect = {'delimiter': sep, 'lineTerminator': term, 'doubleQuote': True}
        result = subprocess.run(['ruby', '-EUTF-8', '-e', RUBY],
                                input=json.dumps(dict(dialect, rows=rows)),
                                capture_output=True, encoding='utf8')
        assert not result.returncode, (dialect, result.stderr)
        data = json.loads(result.stdout)
        for chunk in [1, 2, 7, 65536]:
            for suffix in ['', '5' + sep + '"unfinished']:
                requests.append(dict(text=data['wire'] + suffix, dialect=dialect, chunkSize=chunk))
                expected.append((rows, bool(suffix)))
        if sep == '||' and term == '<E>':
            package_exchange(directory, data['wire'], rows, dialect)
    worker = subprocess.run(['node', SCRIPTS / 'test_normalize_oracle.mjs'],
                            input=''.join(json.dumps(r) + '\n' for r in requests),
                            capture_output=True, encoding='utf8', check=True)
    answers = worker.stdout.splitlines()
    assert len(answers) == len(requests)
    for answer, (rows, invalid), request in zip(answers, expected, requests):
        output = json.loads(answer)
        report = output['report']
        assert report['ok'] == report['complete'] == (not invalid), (request, report)
        assert report['rows'] == 4, (request, report)
        if invalid:
            error, = report['errors']
            assert (error['code'], error['row']) == ('csv', 5)
        actual = list(csv.reader(io.StringIO(output['csv'], newline=''), strict=True))
        assert actual == rows, (request, actual)
    print(f"Ruby CSV {data['version']} → MoonFriction → Python csv: "
          f"{len(cases)} dialects, {len(answers)} valid/malformed chunked inputs passed.")


def package_exchange(directory, text, rows, dialect):
    wire = directory / 'wire.csv'
    descriptor = directory / 'datapackage.json'
    with (directory / 'expected.csv').open('w', encoding='utf8', newline='') as target:
        csv.writer(target).writerows(rows)
    fields = [{'name': name} for name in rows[0]]
    descriptor.write_text(json.dumps({'resources': [
        {'name': 'expected', 'path': 'expected.csv',
         'schema': {'fields': fields, 'primaryKey': rows[0]}},
        {'name': 'wire', 'path': 'wire.csv', 'dialect': dialect,
         'schema': {'fields': fields, 'foreignKeys': [
             {'fields': rows[0], 'reference': {'resource': 'expected', 'fields': rows[0]}}]}},
    ]}), encoding='utf8')
    wire.write_bytes(text.encode())
    for mode in ['validate', 'validate-external']:
        report = run(mode, descriptor)
        assert report['ok'] and [r['rows'] for r in report['resources']] == [4, 4], report
    destination = directory / 'exported'
    run('export', descriptor, destination)
    assert (destination / 'wire.csv').read_bytes() == wire.read_bytes()
    assert run('validate', destination / 'datapackage.json')['ok']
    wire.write_bytes(text.replace('café', 'cafe').encode())
    for mode in ['validate', 'validate-external']:
        error, = run(mode, descriptor, status=1)['errors']
        assert (error['code'], error['row'], error['source']) == (
            'foreign-key', 4, {'path': 'wire.csv', 'startLine': 1, 'endLine': 4}), error


def compare_framework(directory):
    from frictionless import Resource, formats, __version__
    from frictionless.exception import FrictionlessException
    path = directory / 'framework.csv'
    path.write_bytes(b'id||note\n1||ok\n')
    try:
        Resource(path=str(path), control=formats.CsvControl(delimiter='||')).read_rows()
    except FrictionlessException as exc:
        assert 'delimiter' in str(exc) and '1-character' in str(exc), exc
    else:
        raise AssertionError('Framework now accepts ||, recheck the documented difference')
    path.write_bytes(b'id,note<E>1,ok<E>')
    with Resource(path=str(path), control=formats.CsvControl(line_terminator='<E>')) as r:
        assert list(r.header) == ['id', 'note<E>1', 'ok<E>'] and r.read_rows() == []
    print(f'Frictionless {__version__} rejected || and read <E> as field content.')


def snapshot(directory, baseline):
    descriptor = directory / 'datapackage.json'
    target = {'name': 'catalog', 'path': 'catalog.csv',
              'schema': {'fields': [{'name': 'id'}, {'name': 'label'}]}}
    orders = {'name': 'orders', 'path': 'orders.csv', 'schema': {
        'fields': [{'name': 'id'}], 'foreignKeys': [
            {'fields': 'id', 'reference': {'resource': 'catalog', 'fields': 'id'}}]}}
    (directory / 'orders.csv').write_bytes(b'id\nfirst\nsecond\n')
    (directory / 'catalog.csv').write_bytes(b'id|label\rfirst|a\r\nsecond|b\n')
    for i, extra in enumerate([{}, {'lineTerminator': '\n'}, {'lineTerminator': '\r\n'}]):
        target['dialect'] = dict(extra, delimiter='|')
        descriptor.write_text(json.dumps({'resources': [target, orders]}), encoding='utf8')
        old = directory / f'legacy-{i}.sqlite'
        run('index', 'build', descriptor, old, 'catalog', 'id', cli=baseline)
        assert run('index', 'update', descriptor, old)['stats']['parsedRows'] == 0
        assert run('index', 'validate', descriptor, old)['ok']
    for sep, term in [('||', '\n'), ('|', '<E>')]:
        target['dialect'] = {'delimiter': sep, 'lineTerminator': term}
        descriptor.write_text(json.dumps({'resources': [target, orders]}), encoding='utf8')
        (directory / 'catalog.csv').write_bytes(
            term.join([sep.join(pair) for pair in [['id', 'label'], ['first', 'a'], ['second', 'b']]]).encode())
        errors = run('validate', descriptor, cli=baseline, status=1)['errors']
        assert any(e['field'] == 'dialect' and e['code'] == 'unsupported' for e in errors)
        assert run('validate', descriptor)['ok']
    print('Reused three legacy indexes without reparsing. Both previously unsupported dialects passed.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', action='store_true', help='also compare Frictionless 5.21.0')
    parser.add_argument('--baseline-cli', type=Path, help='compiled MoonFriction 0.44.0 scripts/cli.mjs')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='moonfriction-tokens-') as folder:
        directory = Path(folder)
        exercise(directory)
        if args.reference:
            compare_framework(directory)
        if args.baseline_cli:
            snapshot(directory, args.baseline_cli)
