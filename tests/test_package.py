from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from samples import Fixture, core, manage


class Distribution(Fixture):
    def setUp(self):
        super().setUp()
        self.base = self.root / "test-skill-dir"
        self.target = self.base / manage.NAME
        self.backup = self.root / "backup.zip"

    def test_clean_install_and_repeat(self):
        self.assertEqual(manage.status(self.base)["status"], "not_installed")
        result = manage.install(self.base)
        self.assertEqual(result["status"], "current")
        self.assertEqual(manage.payload(self.target), manage.payload())
        self.assertEqual(result, manage.install(self.base))
        self.assertEqual(manage.status(self.base), result)

    def test_protect_unmanaged_or_modified(self):
        other = self.base / "paper-limit-choose-2"
        other.mkdir(parents=True)
        (other / "SKILL.md").write_bytes(b"untouched")
        self.target.mkdir()
        (self.target / "mine.txt").write_bytes(b"keep")
        self.assertEqual(manage.status(self.base)["status"], "unmanaged")
        for update in (True, False):
            with self.assertRaises(core.ReviewError):
                manage.install(self.base, update=update, backup=self.backup)
        self.assertEqual((other / "SKILL.md").read_bytes(), b"untouched")
        self.assertEqual((self.target / "mine.txt").read_bytes(), b"keep")
        self.assertFalse(self.backup.exists())

    def test_user_side_edits_lock_update(self):
        manage.install(self.base)
        f = self.target / "SKILL.md"
        f.write_bytes(f.read_bytes() + b"\nLocal changes.\n")
        self.assertEqual(manage.status(self.base)["status"], "modified")
        with self.assertRaises(core.ReviewError):
            manage.install(self.base, update=True, backup=self.backup)
        self.assertTrue(f.read_bytes().endswith(b"Local changes.\n"))
        self.assertFalse(self.backup.exists())

    def make_old(self):
        manage.install(self.base)
        p = self.target / "SKILL.md"
        p.write_bytes(p.read_bytes().replace(manage.VERSION.encode(), b"3.9.0"))
        doc = manage.manifest(manage._tree(self.target))
        doc["version"] = "3.9.0"
        (self.target / manage.MARK).write_bytes(core.serial(doc))
        self.assertEqual(manage.status(self.base)["status"], "different")
        return p.read_bytes()

    def test_upgrade_and_backup(self):
        old = self.make_old()
        result = manage.install(self.base, update=True, backup=self.backup)
        self.assertEqual(result["status"], "current")
        with ZipFile(self.backup) as z:
            self.assertEqual(z.read("paper-choose/SKILL.md"), old)
        self.assertNotEqual((self.target / "SKILL.md").read_bytes(), old)
        self.assertEqual(list(self.base.iterdir()), [self.target])

    def test_failed_upgrade_restores_previous(self):
        old = self.make_old()
        rename = Path.rename

        def failure(source, target):
            if source.name == manage.NAME and source.parent.name.startswith(".paper-choose-stage-"):
                raise PermissionError("Simulated busy directory")
            return rename(source, target)

        with patch.object(Path, "rename", failure):
            with self.assertRaises(PermissionError):
                manage.install(self.base, update=True, backup=self.backup)
        self.assertEqual(manage.status(self.base)["installed"], "3.9.0")
        self.assertEqual((self.target / "SKILL.md").read_bytes(), old)
        self.assertTrue(self.backup.is_file())
        self.assertEqual(list(self.base.iterdir()), [self.target])

    def test_release_is_deterministic_with_allowlisted_paths(self):
        data = manage.payload()
        a = manage.archive(data, self.root / "one.zip")
        b = manage.archive(data, self.root / "two.zip")
        self.assertEqual(a["sha256"], b["sha256"])
        with ZipFile(a["path"]) as z:
            self.assertEqual(set(z.namelist()), {"paper-choose/" + r for r in manage.FILES})
            self.assertTrue(all("tests/" not in f and not f.endswith(".pyc") for f in z.namelist()))
        with self.assertRaises(core.ReviewError):
            manage.archive(data, self.root / "one.zip")

    def test_bad_stage_cannot_replace_or_write_backup(self):
        old = self.make_old()
        data = manage.payload()
        del data["SKILL.md"]
        with patch.object(manage, "payload", side_effect=[data, manage.payload()]):
            with self.assertRaises(core.ReviewError):
                manage.install(self.base, update=True, backup=self.backup)
        self.assertEqual((self.target / "SKILL.md").read_bytes(), old)
        self.assertFalse(self.backup.exists())
