import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import sync_version as sync
else:
    import sync_version as sync


class VersionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.target = self.root / "跨境"
        self.base = sync.snapshot("refs/tags/V1.0")
        self.entry = sync.SKILL / "SKILL.md"
        self.extra = sync.SKILL / "references/local.md"
        self.link = sync.SKILL / "scripts/video_skills.json"
        self.new = dict(self.base)
        self.new[self.entry] = b"new version"
        self.new[self.extra] = b"local code"
        self.routes = sync.SKILL / "references/routes.md"
        self.latest = {**self.new, self.entry: b"five choices", self.routes: b"routes"}
        self.tags = {"V1.0": self.base, "v1.1": self.new, "v1.2": self.latest}
        self.head = self.latest
        for path, body in self.base.items():
            dst = self.target / path
            dst.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(body, str):
                dst.symlink_to(body)
            else:
                dst.write_bytes(body)
        self.personal = self.target / sync.SKILL / "personal.mp4"
        self.personal.write_bytes(b"keep")

    def run_sync(self, version="v1.1", apply=True, backups=None):
        refs = {"refs/tags/" + name: files for name, files in self.tags.items()}
        refs["HEAD"] = self.head
        with patch.object(sync, "git", return_value="\n".join(self.tags).encode()), \
                patch.object(sync, "snapshot", side_effect=refs.__getitem__), contextlib.redirect_stdout(io.StringIO()):
            sync.sync(self.target, version, apply, backups or self.root / "backups")

    def test_released_tags_are_exact_and_repeatable(self):
        self.head = {**self.latest, self.entry: b"later experiment"}
        for version in ("v1.2", "v1.1", "V1.0", "v1.1", "v1.2", "V1.0"):
            self.run_sync(version)
            before = set((self.root / "backups").iterdir())
            self.run_sync(version)
            self.assertEqual(before, set((self.root / "backups").iterdir()))
            for name in self.latest:
                self.assertEqual(sync.current(self.target / name), self.tags[version].get(name))
            self.assertEqual(self.personal.read_bytes(), b"keep")

    def test_explicit_candidate_before_tag_and_rollback(self):
        del self.tags["v1.2"]
        with self.assertRaises(ValueError):
            self.run_sync("v1.2")
        self.assertFalse((self.root / "backups").exists())
        self.run_sync("HEAD")
        self.assertEqual((self.target / self.routes).read_bytes(), b"routes")
        self.run_sync("v1.1")
        self.assertFalse((self.target / self.routes).exists())
        self.assertEqual((self.target / self.entry).read_bytes(), b"new version")

    def test_changed_v12_file_blocks_both_rollbacks(self):
        self.run_sync("v1.2")
        (self.target / self.routes).write_bytes(b"my notes")
        for version in ("V1.0", "v1.1"):
            with self.assertRaises(ValueError):
                self.run_sync(version)
            self.assertEqual((self.target / self.routes).read_bytes(), b"my notes")
            self.assertEqual((self.target / self.entry).read_bytes(), b"five choices")

    def test_roundtrip(self):
        self.run_sync(apply=False)
        self.assertEqual((self.target / self.entry).read_bytes(), self.base[self.entry])
        self.assertFalse((self.root / "backups").exists())
        self.run_sync()
        self.run_sync()
        backup, = (self.root / "backups").iterdir()
        self.assertEqual((backup / self.entry).read_bytes(), self.base[self.entry])
        self.assertEqual((self.target / self.extra).read_bytes(), b"local code")
        self.assertEqual((self.target / self.entry).read_bytes(), b"new version")
        self.run_sync("V1.0")
        self.run_sync("V1.0")
        self.assertTrue((self.target / self.link).is_symlink())
        self.assertFalse((self.target / self.extra).exists())
        self.assertEqual((self.target / self.entry).read_bytes(), self.base[self.entry])
        self.assertEqual(self.personal.read_bytes(), b"keep")

    def test_drift_blocks_before_writing(self):
        (self.target / self.extra.parent).mkdir(exist_ok=True)
        (self.target / self.extra).write_bytes(b"user code")
        with self.assertRaises(ValueError):
            self.run_sync()
        self.assertEqual((self.target / self.entry).read_bytes(), self.base[self.entry])
        self.assertEqual((self.target / self.extra).read_bytes(), b"user code")

    def test_reject_changed_link(self):
        link = self.target / self.link
        link.unlink()
        link.symlink_to(self.personal)
        with self.assertRaises(ValueError):
            self.run_sync()

    def test_reject_link_parent_and_escape(self):
        outside = self.root / "outside"
        outside.mkdir()
        (self.target / self.extra.parent).symlink_to(outside)
        with self.assertRaises(ValueError):
            self.run_sync()
        self.assertFalse((outside / self.extra.name).exists())

    def test_reject_backup_under_target(self):
        with self.assertRaises(ValueError):
            self.run_sync(backups=self.target / "backup")
        self.assertFalse((self.target / "backup").exists())

    def test_interrupted_write_restores_and_can_retry(self):
        rename = Path.replace

        def disk_failure(src, dst):
            if dst == self.target / self.extra:
                raise OSError("simulated storage failure")
            rename(src, dst)

        with patch.object(Path, "replace", disk_failure), self.assertRaises(OSError):
            self.run_sync()
        self.assertEqual((self.target / self.entry).read_bytes(), self.base[self.entry])
        self.assertFalse((self.target / self.extra).exists())
        self.run_sync()
        self.assertEqual((self.target / self.extra).read_bytes(), self.new[self.extra])

    def test_rollback_does_not_delete_changed_files(self):
        self.run_sync()
        (self.target / self.extra).write_bytes(b"not the release")
        with self.assertRaises(ValueError):
            self.run_sync("V1.0")
        self.assertEqual((self.target / self.entry).read_bytes(), self.new[self.entry])
        self.assertEqual((self.target / self.extra).read_bytes(), b"not the release")

    def test_resume(self):
        (self.target / self.entry).write_bytes(self.new[self.entry])
        self.run_sync()
        self.assertEqual((self.target / self.extra).read_bytes(), self.new[self.extra])
        self.run_sync("V1.0")
        self.assertEqual((self.target / self.entry).read_bytes(), self.base[self.entry])


if __name__ == "__main__":
    unittest.main()
