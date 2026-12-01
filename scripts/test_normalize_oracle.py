"""Compare normalized cells and record counts with Python csv; --full runs 4,800 cases."""
import argparse
import csv
import json
from pathlib import Path
import random
import subprocess

from test_csv_escape import csv_text, reference


SEED = 33991171
CHUNKS = (1, 2, 3, 7, 17, 67, 4096)
TOKENS = ('下', '🙂', '𠜎', '\u0301', 'ａ', '\u200d', '\ufeff', ' ', '\t', '\n', '\r', '\r\n',
          ',', '"', '|', ';', '~', '!', '\\', '#', 'NA', '000', 'A', 'a', '0')


def valid_case(rng):
    separator = rng.choice((',', ';', '|', '\t', '。'))
    escape = rng.choice(('!', '\\', '~', None))
    double = rng.choice((True, False)) if escape else True
    quote = '"' if escape else rng.choice(('"', '~', '「'))
    dialect = {'delimiter': separator, 'doubleQuote': double, 'header': rng.choice((True, False)),
               'nullSequence': 'NA'}
    dialect.update({'escapeChar': escape} if escape else {'quoteChar': quote})
    python_dialect = {'delimiter': separator, 'quotechar': quote, 'escapechar': escape,
                      'doublequote': double}

    width = rng.randint(1, 5)
    records = []
    wire = []
    for _ in range(rng.randint(0, 12)):
        row = [''.join(rng.choices(TOKENS, k=rng.randint(0, 8))) for _ in range(width)]
        quoting = rng.choice((csv.QUOTE_MINIMAL, csv.QUOTE_ALL))
        # Python 3.9's writer reliably doubles literal escape characters in QUOTE_NONE mode.
        if escape and any(escape in value for value in row):
            quoting = csv.QUOTE_NONE
        # Encode with CRLF so standalone CR and LF inside cells are always protected.
        # Vary only the actual record terminator. Always terminate an unquoted escaped LF.
        encoded = csv_text([row], python_dialect, quoting, '\r\n')[:-2]
        wire.append((encoded, rng.choice(('\r', '\n', '\r\n'))))
        records.append(row)
    if wire and quoting != csv.QUOTE_NONE and rng.randrange(2):
        wire[-1] = (wire[-1][0], '')

    text = ''.join(record + ending for record, ending in wire)
    assert [row for row, _, _ in reference(text, python_dialect)] == records, 'Python fixture round trip'
    # Use an explicit byte signature so any further U+FEFF in the first field is literal data.
    request = {'text': '\ufeff' + text, 'dialect': dialect, 'chunkSize': rng.choice(CHUNKS)}
    expected = {'ok': True, 'complete': True, 'records': len(records),
                'rows': max(0, len(records) - int(dialect['header'])), 'columns': width if records else 0}
    return request, records, expected


def invalid_case(rng):
    text, code = rng.choice((('a,z!', 'csv'), ('"a\nz', 'csv'), ('one', 'row-width'),
                             ('"a"z,b', 'csv'), ('aa"b,c', 'csv')))
    newline = rng.choice(('\r', '\n', '\r\n'))
    dialect = {'escapeChar': '!', 'header': rng.choice((True, False))}
    request = {'text': newline.join(('A,B', 'x,y', text)), 'dialect': dialect,
               'chunkSize': rng.choice(CHUNKS)}
    return request, [['A', 'B'], ['x', 'y']], code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--full', action='store_true')
    args = parser.parse_args()
    valid, invalid = (4000, 800) if args.full else (160, 40)
    rng = random.Random(SEED)
    cases = [valid_case(rng) for _ in range(valid)] + [invalid_case(rng) for _ in range(invalid)]
    requests = ''.join(json.dumps(request) + '\n' for request, _, _ in cases)
    worker = Path(__file__).with_suffix('.mjs')
    run = subprocess.run(['node', worker], input=requests, stdout=subprocess.PIPE,
                         encoding='utf8', check=True)
    # JSON.stringify leaves U+0085 and other Unicode line separators intact; only LF frames the protocol.
    responses = run.stdout.rstrip('\n').split('\n')
    assert len(responses) == len(cases)
    cells = 0
    for index, ((request, rows, expected), response) in enumerate(zip(cases, responses)):
        result = json.loads(response)
        label = (SEED, index, request)
        actual = [row for row, _, _ in reference(result['csv'].removeprefix('\ufeff'), {})]
        assert actual == rows, (label, rows, actual)
        report = result['report']
        if index < valid:
            assert report == expected, (label, expected, report)
            cells += sum(len(row) for row in actual)
        else:
            assert not report['ok'] and not report['complete'], (label, report)
            error, = report['errors']
            assert error['code'] == expected and error['source']['startLine'] == 3, (label, report)
    print(f'Seed {SEED}: {valid} valid cases, {cells} exact cells, {invalid} malformed cases; '
          'canonical output is byte-stable on a second pass.')


if __name__ == '__main__':
    main()
