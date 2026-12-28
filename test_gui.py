"""GTK arayüzü ve diyaloglarının ekransız (headless) mantık testleri."""

import importlib.util
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch

try:
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk  # noqa: F401
except (ImportError, ValueError) as err:
    raise unittest.SkipTest(f"GTK4/PyGObject gerekli: {err}") from err

import import_dialog
import sandbox_config
import settings_dialog
from sandbox_config import FLAGS

ROOT = Path(__file__).resolve().parent
_loader = SourceFileLoader("appimage_gui", str(ROOT / "appimage-gui"))
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
gui = importlib.util.module_from_spec(_spec)
_loader.exec_module(gui)


class GuiFixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()

    def tearDown(self):
        self._tmp.cleanup()


class GuiHelpersTest(unittest.TestCase):
    def test_fold_normalizes_turkish_and_accents(self):
        self.assertEqual(gui._fold("Çağrı Aracı"), "cagri araci")
        self.assertEqual(gui._fold("İndir"), "indir")
        self.assertEqual(gui._fold("IŞIK"), "isik")

    def test_action_tip_states(self):
        tip = gui.Window._action_tip
        self.assertEqual(tip(0, True, "boş", "hazır"), "boş")
        self.assertEqual(tip(2, False, "boş", "hazır"), "İşlem sürüyor…")
        self.assertEqual(tip(2, True, "boş", "hazır"), "hazır")

    def test_import_and_install_args(self):
        self.assertEqual(
            gui._import_args(["/a/One.AppImage", "/b/Two.AppImage"]),
            ["--import", "/a/One.AppImage", "--import", "/b/Two.AppImage"],
        )
        self.assertEqual(gui._install_args(["alpha", "beta"], False), ["alpha", "beta"])
        self.assertEqual(gui._install_args(["alpha"], True), ["--no-net", "alpha"])

    def test_wrapped_slugs_excludes_unwrapped(self):
        apps = [
            ("Alpha.AppImage", "alpha", True),
            ("Beta.AppImage", "beta", False),
            ("Gamma.AppImage", "gamma", True),
        ]
        self.assertEqual(
            gui._wrapped_slugs(apps, {"alpha", "beta", "gamma"}),
            ["alpha", "gamma"],
        )

    def test_flag_descriptions_match_shared_flags(self):
        self.assertEqual(set(settings_dialog.FLAG_DESCRIPTIONS), set(FLAGS))


class SettingsDialogLogicTest(GuiFixture):
    def test_defaults_dialog_constructs_profile_dropdown(self):
        with patch.object(
            settings_dialog, "load_defaults", return_value=sandbox_config.AppConfig()
        ):
            dialog = settings_dialog.SettingsDialog(
                None, "Genel", None, None, defaults=True
            )
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.profile_dropdown.get_selected(), 0)
        self.assertEqual(dialog.profile_dropdown.get_model().get_n_items(), 3)

    def test_profile_change_updates_switches_without_callback_errors(self):
        with patch.object(
            settings_dialog, "load_defaults", return_value=sandbox_config.AppConfig()
        ):
            dialog = settings_dialog.SettingsDialog(
                None, "Genel", None, None, defaults=True
            )
        self.addCleanup(dialog.close)
        dialog.on_switch_toggled(dialog.switches["net"], None)
        dialog.profile_dropdown.set_selected(1)
        self.assertEqual(
            dialog.current_flags(),
            sandbox_config.flags_for_profile(sandbox_config.PROFILE_STRICT),
        )

    def test_classify_paths_splits_rw_and_ro(self):
        with patch.object(sandbox_config, "HOME", self.home):
            result = settings_dialog._classify_paths(
                [("/srv/share", False), ("/etc/hosts", True)]
            )
        self.assertIsNone(result.error)
        self.assertEqual(result.rw_paths, ["/srv/share"])
        self.assertEqual(result.ro_paths, ["/etc/hosts"])
        self.assertEqual(result.invalid, [])
        self.assertEqual(result.duplicates, [])

    def test_classify_paths_rejects_home_and_traversal(self):
        with patch.object(sandbox_config, "HOME", self.home):
            result = settings_dialog._classify_paths(
                [(str(self.home), False), ("/tmp/../etc", True), ("/srv/ok", False)]
            )
        self.assertEqual((result.rw_paths, result.ro_paths), ([], []))
        self.assertEqual(result.invalid, [str(self.home), "/tmp/../etc"])
        self.assertEqual(result.duplicates, [])
        self.assertIn("Geçersiz yol", result.error)

    def test_classify_paths_rejects_duplicates(self):
        with patch.object(sandbox_config, "HOME", self.home):
            result = settings_dialog._classify_paths(
                [("/srv/share", False), ("/srv/share", True)]
            )
        self.assertEqual(
            (result.rw_paths, result.ro_paths, result.invalid, result.duplicates),
            ([], [], [], ["/srv/share"]),
        )
        self.assertIn("birden fazla kez", result.error)


class ImportDialogLogicTest(GuiFixture):
    def setUp(self):
        super().setUp()
        self.apps = self.root / "apps"
        self.extra = self.root / "extra"
        self.apps.mkdir()
        self.extra.mkdir()

    def test_add_folder_error(self):
        check = import_dialog._add_folder_error
        self.assertIsNone(check(self.extra, [], self.apps))
        self.assertEqual(check(self.apps, [], self.apps), "Bu klasör zaten listede.")
        self.assertEqual(
            check(self.extra, [self.extra], self.apps), "Bu klasör zaten listede."
        )
        self.assertEqual(
            check(self.extra / "missing", [], self.apps),
            "Seçilen yol bir klasör değil.",
        )
        self.assertEqual(
            check(Path("relative/dir"), [], self.apps),
            "Geçersiz klasör yolu seçildi.",
        )


if __name__ == "__main__":
    unittest.main()
