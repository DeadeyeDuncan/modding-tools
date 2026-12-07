import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ledger


class LedgerTestCase(unittest.TestCase):
    """Base: builds a synthetic game dir with ledger.json, manifests/, Data/, Plugins.txt."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.data_dir = self.root / "Data"
        self.data_dir.mkdir()
        self.manifests = self.root / "manifests"
        self.manifests.mkdir()
        self.plugins_txt = self.root / "Plugins.txt"
        self.ledger_path = self.root / "ledger.json"

    def write_ledger(self, mods, header=None):
        data = {
            "game": "Skyrim Special Edition",
            "dataDir": str(self.data_dir),
            "pluginsTxt": str(self.plugins_txt),
            "mods": mods,
        }
        if header:
            data.update(header)
        text = json.dumps(data, indent=4).replace("\n", "\r\n")
        self.ledger_path.write_bytes(text.encode("utf-8"))
        return data

    def run_cli(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = ledger.main(["--ledger", str(self.ledger_path), *argv])
        return code, buf.getvalue()


class ValidateTests(LedgerTestCase):
    def ok_entry(self, **over):
        e = {"name": "Mod A", "installed": "2026-07-01", "nexusId": 123,
             "plugin": "ModA.esp", "note": "fine"}
        e.update(over)
        return e

    def test_clean_ledger_passes(self):
        data = {"game": "x", "mods": [self.ok_entry()]}
        self.assertEqual(ledger.validate_data(data), [])

    def test_root_must_have_mods_list(self):
        self.assertTrue(ledger.validate_data({"game": "x"}))
        self.assertTrue(ledger.validate_data([]))

    def test_missing_name_and_installed(self):
        v = ledger.validate_data({"mods": [{"note": "no name"}]})
        self.assertTrue(any("name" in x for x in v))
        self.assertTrue(any("installed" in x for x in v))

    def test_duplicate_name_case_insensitive(self):
        v = ledger.validate_data({"mods": [self.ok_entry(), self.ok_entry(name="mod a")]})
        self.assertTrue(any("duplicate" in x for x in v))

    def test_removed_requires_reason(self):
        v = ledger.validate_data({"mods": [self.ok_entry(removed="2026-07-02")]})
        self.assertTrue(any("removedReason" in x for x in v))
        v2 = ledger.validate_data({"mods": [self.ok_entry(
            removed="2026-07-02", removedReason="broke saves")]})
        self.assertEqual(v2, [])

    def test_bad_date_format(self):
        v = ledger.validate_data({"mods": [self.ok_entry(installed="July 1")]})
        self.assertTrue(any("YYYY-MM-DD" in x for x in v))

    def test_known_field_types(self):
        v = ledger.validate_data({"mods": [self.ok_entry(fileCount="12")]})
        self.assertTrue(any("fileCount" in x for x in v))
        v = ledger.validate_data({"mods": [self.ok_entry(fileCount=True)]})
        self.assertTrue(any("fileCount" in x for x in v))
        v = ledger.validate_data({"mods": [self.ok_entry(plugin=["A.esp", "B.esl"])]})
        self.assertEqual(v, [])
        v = ledger.validate_data({"mods": [self.ok_entry(plugin=7)]})
        self.assertTrue(any("plugin" in x for x in v))

    def test_unknown_fields_ignored(self):
        v = ledger.validate_data({"mods": [self.ok_entry(
            facegenSkipped=True, tool=True, mods=["sub1"], aka="alias")]})
        self.assertEqual(v, [])

    def test_masters_esl_requires_role_types(self):
        v = ledger.validate_data({"mods": [self.ok_entry(masters="not-a-list")]})
        self.assertTrue(any("masters" in x for x in v))
        v = ledger.validate_data({"mods": [self.ok_entry(esl="yes")]})
        self.assertTrue(any("esl" in x for x in v))
        v = ledger.validate_data({"mods": [self.ok_entry(requires=5)]})
        self.assertTrue(any("requires" in x for x in v))
        v = ledger.validate_data({"mods": [self.ok_entry(role=5)]})
        self.assertTrue(any("role" in x for x in v))
        v = ledger.validate_data({"mods": [self.ok_entry(
            masters=["Skyrim.esm"], esl=True, requires=["SKSE"], role="body mod")]})
        self.assertEqual(v, [])


class IoTests(LedgerTestCase):
    def entry(self):
        return {"name": "Mod A", "installed": "2026-07-01"}

    def test_load_roundtrip_and_bom(self):
        self.write_ledger([self.entry()])
        # also tolerate a BOM on read
        self.ledger_path.write_bytes(b"\xef\xbb\xbf" + self.ledger_path.read_bytes())
        data = ledger.load_ledger(self.ledger_path)
        self.assertEqual(data["mods"][0]["name"], "Mod A")

    def test_save_writes_crlf_no_bom_indent4(self):
        self.write_ledger([self.entry()])
        data = ledger.load_ledger(self.ledger_path)
        ledger.save_ledger(self.ledger_path, data)
        raw = self.ledger_path.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b'\r\n    "game"', raw)

    def test_save_creates_backup_and_prunes(self):
        self.write_ledger([self.entry()])
        data = ledger.load_ledger(self.ledger_path)
        for _ in range(25):
            ledger.save_ledger(self.ledger_path, data)
        baks = list((self.root / "backups").glob("ledger.json.bak-*"))
        self.assertTrue(0 < len(baks) <= ledger.BACKUP_KEEP)

    def test_save_rejects_invalid_and_leaves_original(self):
        self.write_ledger([self.entry()])
        before = self.ledger_path.read_bytes()
        bad = ledger.load_ledger(self.ledger_path)
        bad["mods"].append({"note": "nameless"})
        with self.assertRaises(ledger.LedgerError):
            ledger.save_ledger(self.ledger_path, bad)
        self.assertEqual(self.ledger_path.read_bytes(), before)

    def test_load_missing_file_raises(self):
        with self.assertRaises(ledger.LedgerError):
            ledger.load_ledger(self.root / "nope.json")

    def test_failed_replace_leaves_original_and_no_tmp_litter(self):
        self.write_ledger([self.entry()])
        data = ledger.load_ledger(self.ledger_path)
        before = self.ledger_path.read_bytes()
        from unittest import mock
        with mock.patch.object(ledger.os, "replace", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                ledger.save_ledger(self.ledger_path, data)
        self.assertEqual(self.ledger_path.read_bytes(), before)
        self.assertEqual(list(self.root.glob("ledger.json.tmp-*")), [])
        baks = list((self.root / "backups").glob("ledger.json.bak-*"))
        self.assertTrue(len(baks) >= 1)


class CliReadTests(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.write_ledger([
            {"name": "Mod A", "installed": "2026-06-20", "version": "1.0", "plugin": "A.esp"},
            {"name": "Mod B", "installed": "2026-07-01", "removed": "2026-07-02",
             "removedReason": "broke saves"},
        ])

    def test_get_prints_entry_json(self):
        code, out = self.run_cli("get", "--name", "mod a")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["name"], "Mod A")

    def test_get_unknown_exits_2(self):
        code, out = self.run_cli("get", "--name", "Nope")
        self.assertEqual(code, 2)

    def test_list_filters(self):
        code, out = self.run_cli("list", "--active")
        self.assertEqual(code, 0)
        self.assertIn("Mod A", out)
        self.assertNotIn("Mod B", out)
        code, out = self.run_cli("list", "--removed")
        self.assertIn("Mod B", out)
        code, out = self.run_cli("list", "--since", "2026-07-01")
        self.assertNotIn("Mod A", out)
        code, out = self.run_cli("list", "--count")
        self.assertIn("2 total", out)

    def test_validate_clean_and_dirty(self):
        code, _ = self.run_cli("validate")
        self.assertEqual(code, 0)
        raw = json.loads(self.ledger_path.read_bytes().decode("utf-8-sig"))
        raw["mods"].append({"name": "Mod A", "installed": "2026-07-03"})
        self.ledger_path.write_bytes(json.dumps(raw).encode("utf-8"))
        code, out = self.run_cli("validate")
        self.assertEqual(code, 1)
        self.assertIn("duplicate", out)

    def test_game_preset_resolution(self):
        # --game must map to the baked-in path; unknown game exits 2
        code = ledger.main(["get", "--game", "nogame", "--name", "x"])
        self.assertEqual(code, 2)

    def test_flag_after_subcommand_and_repeated_last_wins(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = ledger.main(["list", "--ledger", str(self.ledger_path), "--count"])
        self.assertEqual(code, 0)
        self.assertIn("2 total", buf.getvalue())
        other = self.root / "other.json"
        other.write_bytes(json.dumps({"game": "x", "mods": []}).encode("utf-8"))
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = ledger.main(["--ledger", str(other), "list",
                                "--ledger", str(self.ledger_path), "--count"])
        self.assertEqual(code, 0)
        self.assertIn("2 total", buf.getvalue())


class AddTests(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.write_ledger([{"name": "Mod A", "installed": "2026-06-20"}])

    def reload(self):
        return json.loads(self.ledger_path.read_bytes().decode("utf-8-sig"))

    def test_add_basic_auto_date(self):
        code, _ = self.run_cli("add", "--name", "Mod B", "--nexus-id", "42",
                               "--version", "2.1", "--plugin", "B.esp",
                               "--note", "combat overhaul")
        self.assertEqual(code, 0)
        e = [x for x in self.reload()["mods"] if x["name"] == "Mod B"][0]
        self.assertEqual(e["nexusId"], 42)
        self.assertEqual(e["plugin"], "B.esp")
        self.assertRegex(e["installed"], r"^\d{4}-\d{2}-\d{2}$")

    def test_add_multi_plugin_becomes_list(self):
        self.run_cli("add", "--name", "Mod C", "--plugin", "C1.esp", "--plugin", "C2.esl")
        e = [x for x in self.reload()["mods"] if x["name"] == "Mod C"][0]
        self.assertEqual(e["plugin"], ["C1.esp", "C2.esl"])

    def test_add_duplicate_refused(self):
        code, out = self.run_cli("add", "--name", "mod a")
        self.assertEqual(code, 2)
        self.assertIn("update", out)

    def test_add_files_from_writes_manifest_bom_crlf(self):
        staged = self.root / "staged.txt"
        staged.write_text("meshes\\a.nif\ntextures\\b.dds\n", encoding="utf-8")
        code, _ = self.run_cli("add", "--name", "Mod D", "--files-from", str(staged))
        self.assertEqual(code, 0)
        e = [x for x in self.reload()["mods"] if x["name"] == "Mod D"][0]
        self.assertEqual(e["fileCount"], 2)
        self.assertEqual(e["manifest"], "manifests\\Mod-D.txt")
        raw = (self.manifests / "Mod-D.txt").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"meshes\\a.nif\r\n", raw)

    def test_add_manifest_collision_refused(self):
        (self.manifests / "Mod-E.txt").write_bytes(b"\xef\xbb\xbfother\r\n")
        staged = self.root / "staged.txt"
        staged.write_text("meshes\\e.nif\n", encoding="utf-8")
        code, out = self.run_cli("add", "--name", "Mod E", "--files-from", str(staged))
        self.assertEqual(code, 2)
        self.assertIn("exists", out)

    def test_add_files_from_bad_date_writes_no_manifest(self):
        # regression: manifest write must be gated behind entry validation
        staged = self.root / "staged.txt"
        staged.write_text("meshes\\f.nif\n", encoding="utf-8")
        code, _ = self.run_cli("add", "--name", "Mod F", "--files-from", str(staged),
                               "--installed", "not-a-date")
        self.assertEqual(code, 2)
        self.assertFalse((self.manifests / "Mod-F.txt").exists())


class UpdateTests(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.write_ledger([{"name": "Mod A", "installed": "2026-06-20",
                            "version": "1.0", "note": "first"}])

    def reload_a(self):
        data = json.loads(self.ledger_path.read_bytes().decode("utf-8-sig"))
        return data["mods"][0]

    def test_update_fields(self):
        code, _ = self.run_cli("update", "--name", "Mod A", "--version", "1.1",
                               "--plugin", "A.esp", "--installed", "2026-06-21")
        self.assertEqual(code, 0)
        e = self.reload_a()
        self.assertEqual((e["version"], e["plugin"], e["installed"]),
                         ("1.1", "A.esp", "2026-06-21"))

    def test_append_note_dated(self):
        self.run_cli("update", "--name", "Mod A", "--append-note", "re-tested fine")
        note = self.reload_a()["note"]
        self.assertTrue(note.startswith("first\n["))
        self.assertIn("] re-tested fine", note)

    def test_unknown_name_suggests_close(self):
        code, out = self.run_cli("update", "--name", "Mod Aa", "--version", "2")
        self.assertEqual(code, 2)
        self.assertIn("Mod A", out)

    def test_note_empty_string_clears(self):
        code, _ = self.run_cli("update", "--name", "Mod A", "--note", "")
        self.assertEqual(code, 0)
        self.assertEqual(self.reload_a()["note"], "")

    def test_note_replace_then_append_combined(self):
        code, _ = self.run_cli("update", "--name", "Mod A",
                               "--note", "replaced", "--append-note", "checked")
        self.assertEqual(code, 0)
        note = self.reload_a()["note"]
        self.assertTrue(note.startswith("replaced\n["))
        self.assertIn("] checked", note)

    def test_scoped_allowance_incremental_fixes(self):
        # an imperfect ledger must remain incrementally fixable: unrelated
        # entries' pre-existing violations don't block an edit; the edited
        # entry's own violations still gate
        self.write_ledger([
            {"name": "Mod A"},  # pre-existing violation: missing installed
            {"name": "Mod B", "installed": "2026-06-20"},
        ])
        code, _ = self.run_cli("update", "--name", "Mod B", "--version", "2.0")
        self.assertEqual(code, 0)
        code, _ = self.run_cli("add", "--name", "Mod C")
        self.assertEqual(code, 0)
        code, _ = self.run_cli("update", "--name", "Mod A", "--installed", "2026-06-21")
        self.assertEqual(code, 0)
        code, _ = self.run_cli("validate")
        self.assertEqual(code, 0)


class RemoveTests(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.write_ledger([{"name": "Mod A", "installed": "2026-06-20"}])

    def test_remove_sets_fields_keeps_entry(self):
        code, _ = self.run_cli("remove", "--name", "Mod A",
                               "--reason", "caused CTD",
                               "--to", "backups\\moda-20260704")
        self.assertEqual(code, 0)
        data = json.loads(self.ledger_path.read_bytes().decode("utf-8-sig"))
        e = data["mods"][0]
        self.assertEqual(len(data["mods"]), 1)
        self.assertRegex(e["removed"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(e["removedReason"], "caused CTD")
        self.assertEqual(e["removedTo"], "backups\\moda-20260704")

    def test_remove_requires_reason(self):
        code, _ = self.run_cli("remove", "--name", "Mod A", "--reason", "  ")
        self.assertEqual(code, 2)

    def test_remove_twice_errors(self):
        self.run_cli("remove", "--name", "Mod A", "--reason", "x")
        code, out = self.run_cli("remove", "--name", "Mod A", "--reason", "y")
        self.assertEqual(code, 2)
        self.assertIn("already removed", out)


class MigrateTests(LedgerTestCase):
    def drift_mods(self):
        return [
            {"name": "Old Nexus", "installed": "2026-06-20", "nexus": 111},
            {"name": "Old Notes", "installed": "2026-06-20", "notes": "legacy text"},
            {"name": "Old Esp", "installed": "2026-06-20", "esp": "old.esp"},
            {"name": "Inline Files", "installed": "2026-06-20",
             "files": ["meshes\\x.nif", "textures\\y.dds"], "fileCount": 2},
            {"name": "No Date", "nexus": 222, "note": "missing installed"},
            {"name": "Clean", "installed": "2026-06-21", "nexusId": 333},
        ]

    def reload(self):
        return json.loads(self.ledger_path.read_bytes().decode("utf-8-sig"))

    def test_dry_run_reports_but_does_not_write(self):
        self.write_ledger(self.drift_mods())
        before = self.ledger_path.read_bytes()
        code, out = self.run_cli("migrate")
        self.assertEqual(code, 1)
        self.assertIn("nexus -> nexusId", out)
        self.assertIn("MANUAL", out)  # the No Date entry
        self.assertEqual(self.ledger_path.read_bytes(), before)
        self.assertFalse((self.manifests / "Inline-Files.txt").exists())

    def test_apply_normalizes(self):
        self.write_ledger(self.drift_mods())
        code, out = self.run_cli("migrate", "--apply")
        # exit 1: the No Date entry still needs manual backfill
        self.assertEqual(code, 1)
        mods = {e["name"]: e for e in self.reload()["mods"]}
        self.assertEqual(mods["Old Nexus"]["nexusId"], 111)
        self.assertNotIn("nexus", mods["Old Nexus"])
        self.assertEqual(mods["Old Notes"]["note"], "legacy text")
        self.assertNotIn("notes", mods["Old Notes"])
        self.assertEqual(mods["Old Esp"]["plugin"], "old.esp")
        self.assertNotIn("esp", mods["Old Esp"])
        self.assertEqual(mods["Inline Files"]["manifest"], "manifests\\Inline-Files.txt")
        self.assertNotIn("files", mods["Inline Files"])
        raw = (self.manifests / "Inline-Files.txt").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"meshes\\x.nif\r\n", raw)
        # No Date: aliases normalized but installed still absent
        self.assertEqual(mods["No Date"]["nexusId"], 222)
        self.assertNotIn("installed", mods["No Date"])

    def test_apply_idempotent(self):
        self.write_ledger(self.drift_mods())
        self.run_cli("migrate", "--apply")
        code, out = self.run_cli("migrate")
        self.assertNotIn("->", out)

    def test_manifest_collision_skips_entry(self):
        (self.manifests / "Inline-Files.txt").write_bytes(b"\xef\xbb\xbfdifferent\r\n")
        self.write_ledger(self.drift_mods())
        code, out = self.run_cli("migrate", "--apply")
        self.assertIn("SKIP", out)
        mods = {e["name"]: e for e in self.reload()["mods"]}
        self.assertIn("files", mods["Inline Files"])  # untouched

    def test_files_plus_manifest_co_presence_skipped(self):
        mods = [
            {"name": "Both List", "installed": "2026-06-20",
             "manifest": "manifests\\Hand-Named.txt", "files": ["meshes\\a.nif"]},
            {"name": "Both String", "installed": "2026-06-20",
             "manifest": "manifests\\Other.txt", "files": "Data\\SKSE\\Plugins\\thing.dll"},
            {"name": "Both Empty", "installed": "2026-06-20",
             "manifest": "manifests\\Third.txt", "files": []},
        ]
        self.write_ledger(mods)
        before = self.ledger_path.read_bytes()
        code, out = self.run_cli("migrate", "--apply")
        self.assertEqual(code, 1)
        self.assertEqual(out.count("SKIP"), 3)
        for name in ("Both List", "Both String", "Both Empty"):
            self.assertIn(name, out)
        self.assertEqual(self.ledger_path.read_bytes(), before)
        self.assertFalse((self.manifests / "Both-List.txt").exists())

    def test_files_prose_string_without_manifest_flagged(self):
        self.write_ledger([{"name": "Prose Files", "installed": "2026-06-20",
                            "files": "Data\\SKSE\\Plugins\\thing.dll"}])
        code, out = self.run_cli("migrate")
        self.assertEqual(code, 1)
        self.assertIn("MANUAL Prose Files", out)
        self.assertIn("prose text", out)

    def test_empty_files_without_manifest_dropped_with_report(self):
        self.write_ledger([{"name": "Empty Files", "installed": "2026-06-20",
                            "files": [], "fileCount": 4754}])
        code, out = self.run_cli("migrate", "--apply")
        self.assertEqual(code, 0)
        self.assertIn("empty 'files' dropped", out)
        mods = json.loads(self.ledger_path.read_bytes().decode("utf-8-sig"))["mods"]
        self.assertNotIn("files", mods[0])
        self.assertEqual(mods[0]["fileCount"], 4754)

    def test_esp_false_dropped_no_plugin(self):
        # real ledger: "esp": false means "this mod has no plugin"
        self.write_ledger([{"name": "No Plugin", "installed": "2026-06-20", "esp": False}])
        code, out = self.run_cli("migrate", "--apply")
        self.assertEqual(code, 0)
        self.assertIn("esp=False dropped (no plugin)", out)
        mods = self.reload()["mods"]
        self.assertNotIn("esp", mods[0])
        self.assertNotIn("plugin", mods[0])

    def test_esm_true_manual_key_kept(self):
        # real ledger: Obsidian carries "esm": true - not a filename, needs a human
        self.write_ledger([
            {"name": "Obsidian", "installed": "2026-06-20", "esm": True},
            {"name": "Old Nexus", "installed": "2026-06-20", "nexus": 111},
        ])
        code, out = self.run_cli("migrate", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("MANUAL Obsidian: esm=True is not a filename", out)
        mods = {e["name"]: e for e in self.reload()["mods"]}
        self.assertEqual(mods["Obsidian"]["esm"], True)
        self.assertNotIn("plugin", mods["Obsidian"])
        self.assertEqual(mods["Old Nexus"]["nexusId"], 111)  # save still happened

    def test_nexus_string_typed(self):
        self.write_ledger([
            {"name": "Str Digit", "installed": "2026-06-20", "nexus": "19250"},
            {"name": "Str Word", "installed": "2026-06-20", "nexus": "VectorPlexus"},
        ])
        code, out = self.run_cli("migrate", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("nexus '19250' -> nexusId 19250", out)
        self.assertIn("MANUAL Str Word: nexus='VectorPlexus' not an integer", out)
        mods = {e["name"]: e for e in self.reload()["mods"]}
        self.assertEqual(mods["Str Digit"]["nexusId"], 19250)
        self.assertNotIn("nexus", mods["Str Digit"])
        self.assertEqual(mods["Str Word"]["nexus"], "VectorPlexus")
        self.assertNotIn("nexusId", mods["Str Word"])

    def _inject_on_second_validate(self):
        real = ledger.validate_data
        state = {"n": 0}

        def fake(data):
            state["n"] += 1
            out = real(data)
            if state["n"] == 2:
                return out + ["Injected: synthetic new violation"]
            return out
        return fake

    def test_dry_run_blocked_simulation(self):
        self.write_ledger(self.drift_mods())
        before = self.ledger_path.read_bytes()
        from unittest import mock
        with mock.patch.object(ledger, "validate_data",
                               side_effect=self._inject_on_second_validate()):
            code, out = self.run_cli("migrate")
        self.assertEqual(code, 1)
        self.assertIn("BLOCKED: would create violation: Injected: synthetic new violation", out)
        self.assertEqual(self.ledger_path.read_bytes(), before)

    def test_blocked_apply_writes_nothing(self):
        self.write_ledger(self.drift_mods())
        before = self.ledger_path.read_bytes()
        manifests_before = {p.name for p in self.manifests.iterdir()}
        from unittest import mock
        with mock.patch.object(ledger, "validate_data",
                               side_effect=self._inject_on_second_validate()):
            code, out = self.run_cli("migrate", "--apply")
        self.assertEqual(code, 2)
        self.assertIn("BLOCKED", out)
        self.assertEqual(self.ledger_path.read_bytes(), before)
        # regression: no orphan manifest may spill before the save gate
        self.assertEqual({p.name for p in self.manifests.iterdir()}, manifests_before)

    def test_malformed_dates_flagged_manual_nonzero_exit(self):
        # a present-but-malformed date is a pre-existing violation migrate
        # tolerates on save; it must still be reported and exit nonzero
        cases = [
            ({"name": "Bad Installed", "installed": "2026/06/20", "nexus": 5},
             "MANUAL Bad Installed: 'installed' '2026/06/20' is not YYYY-MM-DD"),
            ({"name": "Bad Removed", "installed": "2026-06-20", "nexus": 5,
              "removed": "yesterday", "removedReason": "x"},
             "MANUAL Bad Removed: 'removed' 'yesterday' is not YYYY-MM-DD"),
        ]
        for entry, expected in cases:
            for argv in ((), ("--apply",)):
                with self.subTest(name=entry["name"], argv=argv):
                    self.write_ledger([dict(entry)])
                    code, out = self.run_cli("migrate", *argv)
                    self.assertEqual(code, 1)
                    self.assertIn(expected, out)
        # apply still saved the unrelated normalization
        self.assertEqual(self.reload()["mods"][0]["nexusId"], 5)

    def test_sanitized_name_collision_leaves_no_orphan_manifest(self):
        # "Mod A" and "Mod-A" are distinct names but share manifests\Mod-A.txt;
        # the second extraction must be a SKIP, not a mid-write abort that
        # leaves the first manifest on disk with no ledger entry pointing at it
        self.write_ledger([
            {"name": "Mod A", "installed": "2026-06-20", "files": ["meshes\\a.nif"]},
            {"name": "Mod-A", "installed": "2026-06-20", "files": ["meshes\\b.nif"]},
        ])
        code, out = self.run_cli("migrate", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("SKIP Mod-A (manifest collision)", out)
        mods = {e["name"]: e for e in self.reload()["mods"]}
        self.assertEqual(mods["Mod A"]["manifest"], "manifests\\Mod-A.txt")
        self.assertNotIn("files", mods["Mod A"])
        self.assertEqual(mods["Mod-A"]["files"], ["meshes\\b.nif"])  # untouched
        self.assertNotIn("manifest", mods["Mod-A"])
        raw = (self.manifests / "Mod-A.txt").read_bytes()
        self.assertIn(b"meshes\\a.nif", raw)
        self.assertNotIn(b"meshes\\b.nif", raw)

    def test_space_variant_names_do_not_share_manifest(self):
        # names differing only in spacing (or spacing + case, which collide on
        # Windows' case-insensitive filesystem) map to one manifest file
        for other in ("Mod  A", "MOD-a"):
            with self.subTest(other=other):
                for p in self.manifests.iterdir():
                    p.unlink()
                self.write_ledger([
                    {"name": "Mod A", "installed": "2026-06-20", "files": ["meshes\\a.nif"]},
                    {"name": other, "installed": "2026-06-20", "files": ["meshes\\b.nif"]},
                ])
                code, out = self.run_cli("migrate", "--apply")
                self.assertEqual(code, 1)
                self.assertIn(f"SKIP {other} (manifest collision)", out)
                mods = {e["name"]: e for e in self.reload()["mods"]}
                self.assertEqual(mods["Mod A"]["manifest"], "manifests\\Mod-A.txt")
                self.assertEqual(mods[other]["files"], ["meshes\\b.nif"])
                self.assertEqual([p.name for p in self.manifests.iterdir()], ["Mod-A.txt"])

    def test_sanitized_name_collision_same_content_shares_manifest(self):
        # identical content is not a collision (same rule as an existing file)
        self.write_ledger([
            {"name": "Mod A", "installed": "2026-06-20", "files": ["meshes\\a.nif"]},
            {"name": "Mod-A", "installed": "2026-06-20", "files": ["meshes\\a.nif"]},
        ])
        code, out = self.run_cli("migrate", "--apply")
        self.assertEqual(code, 0)
        mods = {e["name"]: e for e in self.reload()["mods"]}
        self.assertEqual(mods["Mod A"]["manifest"], "manifests\\Mod-A.txt")
        self.assertEqual(mods["Mod-A"]["manifest"], "manifests\\Mod-A.txt")


class CheckTests(LedgerTestCase):
    def make_manifest(self, name, paths, create_files=True):
        body = "\r\n".join(paths) + "\r\n"
        (self.manifests / name).write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))
        if create_files:
            for p in paths:
                f = self.data_dir / p.replace("\\", "/")
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("x")

    def test_clean_setup_passes(self):
        self.make_manifest("Mod-A.txt", ["meshes\\a.nif"])
        self.plugins_txt.write_text("*A.esp\n", encoding="utf-8")
        self.write_ledger([{"name": "Mod A", "installed": "2026-06-20",
                            "plugin": "A.esp", "manifest": "manifests\\Mod-A.txt"}])
        code, out = self.run_cli("check")
        self.assertEqual(code, 0)
        self.assertIn("0 error(s)", out)

    def test_plugin_missing_from_plugins_txt_is_error(self):
        self.plugins_txt.write_text("", encoding="utf-8")
        self.write_ledger([{"name": "Mod A", "installed": "2026-06-20", "plugin": "A.esp"}])
        code, out = self.run_cli("check")
        self.assertEqual(code, 1)
        self.assertIn("ERROR", out)
        self.assertIn("A.esp", out)

    def test_unowned_plugin_is_warn_vanilla_ignored(self):
        self.plugins_txt.write_text("*Skyrim.esm\n*Mystery.esp\n*ccBGSSSE001-Fish.esm\n",
                                    encoding="utf-8")
        self.write_ledger([{"name": "Mod A", "installed": "2026-06-20"}])
        code, out = self.run_cli("check")
        self.assertEqual(code, 1)
        self.assertIn("WARN", out)
        self.assertIn("Mystery.esp", out)
        self.assertNotIn("Skyrim.esm", out)
        self.assertNotIn("ccBGSSSE001", out)

    def test_removed_plugin_not_required(self):
        self.plugins_txt.write_text("", encoding="utf-8")
        self.write_ledger([{"name": "Mod A", "installed": "2026-06-20", "plugin": "A.esp",
                            "removed": "2026-07-01", "removedReason": "gone"}])
        code, out = self.run_cli("check")
        self.assertEqual(code, 0)

    def test_missing_manifest_pointer_is_error(self):
        self.plugins_txt.write_text("", encoding="utf-8")
        self.write_ledger([{"name": "Mod A", "installed": "2026-06-20",
                            "manifest": "manifests\\Nope.txt"}])
        code, out = self.run_cli("check")
        self.assertEqual(code, 1)
        self.assertIn("ERROR", out)
        self.assertIn("Nope.txt", out)

    def test_active_missing_files_warn_removed_present_info(self):
        self.make_manifest("Mod-A.txt", ["meshes\\gone.nif"], create_files=False)
        self.make_manifest("Mod-B.txt", ["meshes\\still.nif"], create_files=True)
        self.plugins_txt.write_text("", encoding="utf-8")
        self.write_ledger([
            {"name": "Mod A", "installed": "2026-06-20", "manifest": "manifests\\Mod-A.txt"},
            {"name": "Mod B", "installed": "2026-06-20", "manifest": "manifests\\Mod-B.txt",
             "removed": "2026-07-01", "removedReason": "swapped out"},
        ])
        code, out = self.run_cli("check")
        self.assertIn("WARN", out)
        self.assertIn("gone.nif", out)
        self.assertIn("INFO", out)
        self.assertIn("Mod B", out)
        self.assertEqual(code, 1)  # WARN fails; INFO alone would not

    def test_duplicate_plugin_claim_is_error(self):
        self.plugins_txt.write_text("*A.esp\n", encoding="utf-8")
        self.write_ledger([
            {"name": "Mod A", "installed": "2026-06-20", "plugin": "A.esp"},
            {"name": "Mod B", "installed": "2026-06-21", "plugin": ["A.esp", "B.esp"]},
        ])
        code, out = self.run_cli("check")
        self.assertIn("ERROR", out)
        self.assertIn("claimed by", out)

    def test_manifest_comment_lines_and_data_prefix_ignored(self):
        # comment lines are not paths; legacy "Data\" prefix resolves against dataDir
        (self.data_dir / "SKSE" / "Plugins").mkdir(parents=True)
        (self.data_dir / "SKSE" / "Plugins" / "thing.dll").write_text("x")
        body = "# CBPC (Nexus 21224) - 2026-06-21\r\nData\\SKSE\\Plugins\\thing.dll\r\n"
        (self.manifests / "Mod-A.txt").write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))
        self.plugins_txt.write_text("", encoding="utf-8")
        self.write_ledger([{"name": "Mod A", "installed": "2026-06-20",
                            "manifest": "manifests\\Mod-A.txt"}])
        code, out = self.run_cli("check")
        self.assertEqual(code, 0)
        self.assertNotIn("missing", out)

    def test_prose_and_joined_plugin_values(self):
        self.plugins_txt.write_text("*RaceMenu.esp\n*RaceMenuPlugin.esp\n", encoding="utf-8")
        self.write_ledger([
            {"name": "Crash Logger", "installed": "2026-06-20", "plugin": "(DLL)"},
            {"name": "SRD", "installed": "2026-06-20", "plugin": "(DLL)"},
            {"name": "RaceMenu", "installed": "2026-06-20",
             "plugin": "RaceMenu.esp + RaceMenuPlugin.esp"},
        ])
        code, out = self.run_cli("check")
        # no duplicate-claim ERROR for the "(DLL)" placeholders; joined string
        # resolves to both real plugins, both enabled -> clean
        self.assertEqual(code, 0)
        self.assertNotIn("claimed by", out)
        self.assertNotIn("(DLL)", out)

    def test_cp77_style_no_plugins_txt(self):
        # header without pluginsTxt: plugin checks skipped, manifest checks run
        self.make_manifest("Mod-A.txt", ["archive\\pc\\mod\\a.archive"])
        data = {"game": "Cyberpunk 2077", "installDir": str(self.data_dir),
                "mods": [{"name": "Mod A", "installed": "2026-07-02",
                          "manifest": "manifests\\Mod-A.txt"}]}
        text = json.dumps(data, indent=4).replace("\n", "\r\n")
        self.ledger_path.write_bytes(text.encode("utf-8"))
        code, out = self.run_cli("check")
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
