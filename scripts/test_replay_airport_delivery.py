"""Cross-check the small manifest and keep incorrect or incomplete inputs from passing."""
import copy
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import replay_airport_delivery as demo
from public_watch import check


def rejects(action, message):
    try:
        action()
    except ValueError as error:
        check(message in str(error), "unexpected failure: " + str(error))
    else:
        raise RuntimeError("expected rejection: " + message)


def test():
    meta = demo.holdout.locked((demo.SAMPLE / "extracts.json").read_bytes(), demo.EXTRACTS)
    paths = demo.extracts(meta)
    # The SDK example applies the complete update in one revision. The
    # offline bundle only contains the replay, without the MoonBit SDK.
    consumer = demo.ROOT / "examples/delivery-consumer/main.mbt"
    if consumer.is_file():
        import test_embedding
        source = consumer.read_text(encoding="utf-8")
        for revision, files in enumerate(paths, 1):
            hashes = {name: demo.sha(path.read_bytes()) for name, path in files.items()}
            check(all(value in source for value in hashes.values()), "consumer input changed")
            token = demo.receipt(hashes, revision)[1]
            if revision == 1:
                check(token in source, "wrong initial receipt")
            else:
                check(test_embedding.CURRENT_CASES["examples/delivery-consumer"][-1] == token,
                      "consumer disagrees with the independent receipt")
    with TemporaryDirectory() as tmp:
        original = demo.SAMPLE
        try:
            demo.SAMPLE = Path(tmp) / "delivery"
            shutil.copytree(original, demo.SAMPLE)
            csv = demo.SAMPLE / "after-runways.csv"
            data = csv.read_bytes()
            csv.write_bytes(data[:-2] + b"X\n")
            rejects(lambda: demo.extracts(meta), "bad extract after-runways.csv")
            csv.write_bytes(data)
            manifests = demo.extracts(meta)
            projected = copy.deepcopy(meta)
            for table in demo.TABLES:
                projected[table+"_lines"] = list(range(2, 2+len(meta[table+"_lines"])))
            demo.verify_extracts(projected, manifests, paths)
            projected["runways_lines"].pop()
            rejects(lambda: demo.verify_extracts(projected, manifests, paths), "incomplete extraction")
            projected["runways_lines"] = list(range(2, 9))
            csv.write_bytes(data.replace(b"RJTT", b"TEST"))
            rejects(lambda: demo.verify_extracts(projected, manifests, paths), "extract differs")
        finally:
            demo.SAMPLE = original

    example = demo.replay(None, False, None)["windows"][0]
    check([x["full_ok"] for x in example["checks"]] == [False, True], "wrong check sequence")
    check(example["runway_bytes"] == [876, 876] and example["runway_rows"] == [7, 7], "sample shape")
    row = next(r for r in example["records"] if r["key"] == ["308751"])
    check(row["old_lines"] == [2, 2] and row["source_old_lines"] == [32530, 32530], "wrong source")
    check(dict(field="le_heading_degT", before="57", after="43") in row["fields"], "missing field")
    print("Verified source lines, byte-identical samples, simulated omission and corrected delivery.")


if __name__ == "__main__":
    test()
