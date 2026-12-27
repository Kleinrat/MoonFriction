"""Offline negative controls for the distribution verifier. No installed packages are edited."""
import hashlib
from pathlib import Path
import tempfile
import unittest
import warnings
from zipfile import ZipFile

from verify_distribution import compare_files, names, registry_record


class DistributionTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.installed = root / "installed"
        self.installed.mkdir()
        self.source = root / "source.zip"
        self.registry = root / "registry.zip"
        self.files = {"moon.mod": b'version = "0.0.1"\n', "sample": b"original"}
        self.tracked = {}
        for name, data in self.files.items():
            (self.installed / name).write_bytes(data)
            blob = b"blob " + str(len(data)).encode() + b"\0" + data
            self.tracked[name] = (0o644, hashlib.sha1(blob).hexdigest())
        self.archive(self.source)
        self.archive(self.registry)

    def archive(self, path, **changes):
        with ZipFile(path, "w") as archive:
            for name, data in (self.files | changes).items():
                archive.writestr(name, data)

    def compare(self):
        return compare_files(self.source, self.registry, self.installed, self.tracked, "0.0.1")

    def test_installed_content(self):
        self.assertEqual(self.compare()["source_file_count"], 2)
        (self.installed / "sample").write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "Installed file differs from tag: sample"):
            self.compare()

    def test_extra_installed_file(self):
        (self.installed / "extra").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "installed: .*extra"):
            self.compare()

    def test_registry_content(self):
        self.archive(self.registry, sample=b"modified")
        with self.assertRaisesRegex(ValueError, "Registry ZIP differs from tag: sample"):
            self.compare()

    def test_all_channels_drift_from_git_together(self):
        self.archive(self.source, sample=b"modified")
        self.archive(self.registry, sample=b"modified")
        (self.installed / "sample").write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "Source ZIP differs from tag: sample"):
            self.compare()

    def test_duplicate_or_unsafe_member(self):
        for name in ("sample", "../sample", "/absolute", "a\\b", "a/./b", "C:/sample"):
            with self.subTest(name=name), warnings.catch_warnings():
                warnings.filterwarnings("ignore", message="Duplicate name")
                self.archive(self.source)
                with ZipFile(self.source, "a") as archive:
                    archive.writestr(name, b"duplicate or unsafe")
                with ZipFile(self.source) as archive, self.assertRaisesRegex(ValueError, "ZIP member"):
                    names(archive)

    def test_reject_yanked_and_ambiguous_index(self):
        entry = '{"name":"Kleinrat/frictionless","version":"0.0.1","license":"MIT","yanked":false}\n'
        path = self.installed.parent / "test.index"
        for text in (entry.replace("false", "true"), entry * 2):
            path.write_text(text, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Expected one active"):
                registry_record(path, "0.0.1")


if __name__ == "__main__":
    unittest.main()
