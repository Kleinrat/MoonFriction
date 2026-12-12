"""Independent streaming-manifest oracle: csv/hashlib and keyed row accounting."""
import csv
import hashlib
import json
import pathlib
import os
import subprocess
import tempfile
from collections import Counter
from test_csv_manifest import write_rows


def read_records(path):
    # Python <3.11 rejects NUL in csv.reader even though the lexer treats
    # ordinary field characters alike. A fixture-reserved sentinel preserves it.
    sentinel = "\ue123"
    with path.open(encoding="utf-8", newline="") as f:
        def safe_lines():
            for line in f:
                assert sentinel not in line
                yield line.replace("\x00", sentinel)
        reader = csv.reader(safe_lines())
        header = next(reader)
        rows=[]
        end=reader.line_num
        for row in reader:
            rows.append((dict(zip(header,(v.replace(sentinel,"\x00") for v in row))), [end+1, reader.line_num]))
            end=reader.line_num
        return header, rows

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/cli.mjs"
EXAMPLE = ROOT / "examples/csv-manifest"


def canonical(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":")).encode()


def digest(b):
    return hashlib.sha256(b).hexdigest()


def run(work, *args, expected=0, external=True):
    scratch = work / "scratch"
    scratch.mkdir(exist_ok=True)
    cmd = ["node", str(CLI), "csv", "manifest", *map(str, args)]
    if external:
        cmd += ["--external", "--memory-mib", "1", "--temp-dir", str(scratch)]
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == expected, (cmd, result.returncode, result.stdout, result.stderr)
    assert not list(scratch.iterdir()), list(scratch.iterdir())
    assert not list(work.glob(".moonfriction-manifest-*"))
    return json.loads(result.stdout if expected != 2 else result.stderr)


def verify_artifact(path, source, keys, groups):
    raw = path.read_bytes()
    lines = raw.splitlines(keepends=True)
    parts = [json.loads(line) for line in lines]
    meta, footer, pin = parts[0], parts[-2], parts[-1]["manifest_sha256"]
    assert pin == digest(b"".join(lines[:-1]))
    header, rows = read_records(source)
    value_columns = sorted(set(header) - set(keys) - set(groups))
    assert meta["header"] == header and meta["keys"] == keys and meta["groups"] == groups
    assert meta["value_columns"] == value_columns
    assert footer == {"row_count":len(rows), "file_bytes":source.stat().st_size,
                      "file_sha256":digest(source.read_bytes())}
    for v, (row, span) in zip(parts[1:-2], rows):
        assert v == [[row[k] for k in keys], [row[g] for g in groups], *span,
                     digest(canonical([row[c] for c in value_columns]))]
    return parts, pin


def oracle(source, received, report, keys, groups):
    _, old_rows = read_records(source)
    _, new_rows = read_records(received)
    def key(row):
        return tuple(row[k] for k in keys)
    def group(row):
        return tuple(row[g] for g in groups)
    old = {key(r):r for r, _ in old_rows}
    new = {}
    for r, _ in new_rows:
        new.setdefault(key(r), []).append(r)
    losses, gains = set(old) - set(new), set(new) - set(old)
    ambiguous = {k for k,rs in new.items() if "" in k or len(rs)>1}
    added = gains - ambiguous
    moved = {k for k in old.keys() & new.keys() - ambiguous if group(old[k]) != group(new[k][0])}
    values = set(old_rows[0][0]) - set(keys) - set(groups) if old_rows else set()
    changed = {k for k in old.keys() & new.keys() - ambiguous
               if any(old[k][v]!=new[k][0][v] for v in values)}
    for category, expected in (("missing",losses),("added",added),("moved",moved),
                               ("value_changed",changed),("ambiguous",ambiguous)):
        assert report["counts"][category] == len(expected), (category, report)
        sample = {tuple(r["key"]) for r in report[category]}
        assert sample <= expected
        if not report["truncated"][category]:
            assert sample == expected
    assert report["counts"]["ambiguous_expected"] == len(ambiguous & old.keys())
    assert report["counts"]["ambiguous_received"] == sum(len(new[k]) for k in ambiguous)
    old_counts, new_counts = Counter(group(r) for r,_ in old_rows), Counter(group(r) for r,_ in new_rows)
    assert report["counts"]["group_balances"] == len(old_counts.keys()|new_counts.keys())
    for b in report["group_balances"]:
        g=tuple(b["group"])
        assert b["expected_count"]==old_counts[g] and b["received_count"]==new_counts[g]
        assert b["missing_count"]==sum(group(old[k])==g for k in losses)
        assert b["added_count"]==sum(group(new[k][0])==g for k in added)
        assert b["moved_out"]==sum(group(old[k])==g for k in moved)
        assert b["moved_in"]==sum(group(new[k][0])==g for k in moved)
        assert b["ambiguous_expected"]==sum(group(old[k])==g for k in ambiguous&old.keys())
        assert b["ambiguous_received"]==sum(group(r)==g for k in ambiguous for r in new[k])


def rewrite(path, parts):
    body=b"".join(canonical(v)+b"\n" for v in parts[:-1])
    path.write_bytes(body+canonical({"manifest_sha256":digest(body)})+b"\n")


def test():
    with tempfile.TemporaryDirectory() as d:
        w=pathlib.Path(d)
        source=w/"producer.csv"
        source.write_bytes((EXAMPLE/"producer.csv").read_bytes())
        received=EXAMPLE/"received.csv"
        manifest=w/"delivery.jsonl"
        keys=["tenant","order"]; groups=["date","store"]
        opts=["--batch-id","批次","--key","tenant","--key=order","--group","date","--group","store"]
        created=run(w,"create",source,manifest,*opts)
        parts,pin=verify_artifact(manifest,source,keys,groups)
        assert created["manifest_sha256"]==pin
        assert run(w,"verify",manifest,source,"--manifest-sha256",pin)["integrity_pin_checked"]
        old_bytes=manifest.read_bytes()
        run(w,"create",source,manifest,*opts,expected=2)
        assert manifest.read_bytes()==old_bytes
        report=run(w,"verify",manifest,received,expected=1)["report"]
        oracle(source,received,report,keys,groups)
        baseline=w/"baseline.json"
        run(w,"create",source,baseline,*opts,external=False)
        v1=run(w,"verify",baseline,received,external=False,expected=1)["report"]
        for k in ("missing","added","moved","value_changed","group_balances","missing_sequences"):
            assert sorted(map(canonical,report[k]))==sorted(map(canonical,v1[k])),k
        for i,g in enumerate(report["missing_ranges"]):
            assert all(g[k]==v for k,v in v1["missing_ranges"][i].items())
        assert [x["hypothesis"] for x in report["rekey_suspicions"]]==[x["hypothesis"] for x in v1["rekey_suspicions"]]
        hdr, rows=read_records(source)
        prefix=w/"prefix.csv"
        write_rows(prefix,hdr,rows[:-2])
        pr=run(w,"verify",manifest,prefix,expected=1)["report"]
        assert pr["prefix_truncation_candidate"] and pr["missing_sequences"][0]["count"]==2
        # Verify independently after producer disappears.
        source.unlink()
        run(w,"verify",manifest,received,expected=1)
        run(w,"verify",manifest,received,"--manifest-sha256","0"*64,expected=2)
        bad=w/"bad.jsonl"
        for content in (old_bytes[:-1],old_bytes+b"{}\n",old_bytes.replace(b"east",b"west",1),
                        old_bytes.replace(b"east",b"\xffast",1), b"SQLite format 3\x00"):
            bad.write_bytes(content)
            run(w,"verify",bad,received,expected=2)
        # Rehashed but internally invalid artifacts.
        for edit in ("count","span","gap","impossible","duplicate","overlap","digest","values"):
            modified=json.loads(json.dumps(parts))
            if edit=="count": modified[-2]["row_count"]+=1
            elif edit=="gap": modified[-3][2:4]=[1000000000,1000000001]
            elif edit=="impossible": modified[-3][3]=1000000001
            elif edit=="span": modified[2][2]=modified[1][2]
            elif edit=="duplicate": modified[2][0]=modified[1][0]
            elif edit=="overlap": modified[1][0]=[""]
            elif edit=="digest": modified[1][4]="x"*64
            else: modified[0]["value_columns"].reverse()
            rewrite(bad,modified)
            run(w,"verify",bad,received,expected=2)
        write_rows(source,hdr,rows)
        modified=json.loads(json.dumps(parts))
        modified[1][4]="0"*64
        rewrite(bad,modified)
        run(w,"verify",bad,source,expected=2) # matching bytes require coherent record digest
        malformed=w/"malformed.csv"
        malformed.write_text('tenant,order,date,store,note,amount\nA,1,d,s,"unterminated')
        run(w,"create",malformed,w/"absent",*opts,expected=2)
        assert not (w/"absent").exists()
        run(w,"verify",manifest,malformed,expected=2)
        duplicate=w/"duplicate.csv"
        write_rows(duplicate,hdr,rows+[rows[0]])
        run(w,"create",duplicate,w/"absent",*opts,expected=2)

        # The first data line follows all lines of a quoted header.
        wrapped=w/"wrapped.csv"
        wrapped.write_bytes(b'id,g,"v\r\nfield"\r\n1,x,"a\nb"\r\n2,y,z')
        for external in (True,False):
            dest=w/("wrapped"+str(external))
            run(w,"create",wrapped,dest,"--key","id","--group","g","--batch-id","day",external=external)
            assert run(w,"verify",dest,wrapped,external=external)["file_match"]
            if os.name!="nt":
                blank=w/" "
                blank.write_bytes(wrapped.read_bytes())
                run(w,"create",blank,w/"absent","--key","id","--group","g","--batch-id","day",
                    expected=2,external=external)
                assert not (w/"absent").exists()

        # Composite keys include delimiter-looking values, NUL, non-BMP and quotes.
        keys=["tenant","order"]; groups=["tenant","store"]
        header=["tenant","order","store","v"]
        opts=["--batch-id","odd","--key","tenant","--key","order","--group","tenant","--group","store"]
        src=w/"odd.csv"; dst=w/"odd-received.csv"; art=w/"odd.jsonl"
        records=[["a\x00b","01","x","p\nq"],["a","b\x00c","x","same"],["a\t","01","z","same"],
                 ["😀","001","\uE000","\""],["\uE000","001","😀",""],["a\t","02","z","same"]]
        now=[records[0],records[1],["a\t","03","z","same"],["😀","001","x","changed"],
             ["\uE000","001","😀",""],["\uE000","001","z","dup"],["","blank","z",""]]
        for f,rs in ((src,records),(dst,now)):
            with f.open("w",encoding="utf8",newline="") as fd:
                csv.writer(fd,lineterminator="\n").writerows([header,*rs])
        run(w,"create",src,art,*opts)
        verify_artifact(art,src,keys,groups)
        report=run(w,"verify",art,dst,expected=1)["report"]
        oracle(src,dst,report,keys,groups)
        assert report["counts"]["missing_sequences"]==1
        assert report["counts"]["rekey_suspicions"]==1
        assert report["rekey_suspicions"][0]["ambiguous"]
        # Malicious overlap rehash must be rejected.
        parts=[json.loads(l) for l in art.read_bytes().splitlines()]
        parts[1][1][0]="forged"
        rewrite(bad,parts)
        run(w,"verify",bad,dst,expected=2)

        # Exceeds v1 supported row threshold; exact counts, bounded examples,
        # conflicts crossing partitions, all rows in independent Python oracle.
        large=w/"large.csv"; large_received=w/"large-received.csv"; art=w/"large.jsonl"
        opts=["--batch-id","large","--key","id","--group","g"]
        count=100025
        with large.open("w",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(["id","g","v"])
            writer.writerows((f"{i:07}",f"g{i%127}",str(i)) for i in range(count))
        with large_received.open("w",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(["id","g","v"])
            writer.writerows((f"{i:07}",f"g{i%127}",str(i)) for i in range(count) if i%199!=0)
            writer.writerows((f"{i:07}","duplicate",str(i)) for i in range(1,52))
            writer.writerows((f"{i:07}","g0",str(i)) for i in range(count,count+300))
        created=run(w,"create",large,art,*opts)
        assert created["row_count"]==count and created["partition_count"]==127 and created["partitions_truncated"]
        report=run(w,"verify",art,large_received,expected=1)["report"]
        oracle(large,large_received,report,["id"],["g"])
        assert report["truncated"]["missing"] and len(report["missing"])<=100
        assert report["truncated"]["added"] and len(report["added"])<=100
        assert report["counts"]["missing_ranges"]==len(range(0,count,199))
    print(json.dumps({"oracle":"Python csv/hashlib keyed reconciliation","passed":True,"large_rows":count}))


if __name__=="__main__":
    test()
