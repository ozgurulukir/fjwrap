"""appimage CLI'ı için uçtan uca testler (geçici dizinlerde çalışır)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from sandbox_config import HOME, is_valid_path, slugify

SCRIPT = Path(__file__).resolve().parent / "appimage"


class AppImageCliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        for name in ("apps", "bin", "desktop", "icons", "conf", "sandbox", "home"):
            (self.base / name).mkdir()

        self.fakebin = self.base / "fakebin"
        self.fakebin.mkdir()
        firejail = self.fakebin / "firejail"
        firejail.write_text(
            "#!/usr/bin/env bash\n"
            'printf "%s\\n" "$@" > "$FIREJAIL_LOG"\n'
            'printf "HOME=%s\\n" "$HOME" >> "$FIREJAIL_LOG"\n'
        )
        firejail.chmod(0o755)

        self.env = os.environ.copy()
        self.env.update(
            APPS_DIR=str(self.base / "apps"),
            SANDBOX_ROOT=str(self.base / "sandbox"),
            BIN_DIR=str(self.base / "bin"),
            DESKTOP_DIR=str(self.base / "desktop"),
            ICON_ROOT=str(self.base / "icons"),
            CONFIG_DIR=str(self.base / "conf"),
            HOME=str(self.base / "home"),
            FIREJAIL_LOG=str(self.base / "firejail.log"),
            PATH=f"{self.fakebin}:{self.env['PATH']}",
        )

    def tearDown(self):
        self._tmp.cleanup()

    def make_app(self, name: str, subdir: str = "") -> Path:
        path = self.base / "apps" / subdir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x7fELF\x02\x01\x01\x00AI" + b"\x00" * 64)
        return path

    def seed_icon(self, slug: str) -> None:
        icon = self.base / "icons/256x256/apps" / f"{slug}.png"
        icon.parent.mkdir(parents=True, exist_ok=True)
        icon.write_bytes(b"\x89PNG\r\n\x1a\nfake")

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True,
            text=True,
            env=self.env,
        )

    def run_wrapper(self, slug: str, *args: str):
        log = self.base / "firejail.log"
        log.unlink(missing_ok=True)
        proc = subprocess.run(
            ["bash", str(self.base / "bin" / slug), *args],
            capture_output=True,
            text=True,
            env=self.env,
        )
        argv = log.read_text().splitlines() if log.exists() else []
        return argv, proc

    def test_install_creates_wrapper_and_updates_desktop(self):
        app = self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")
        desktop = self.base / "desktop/alpha.desktop"
        desktop.write_text("[Desktop Entry]\nName=Alpha\nExec=/old/alpha %U\n")

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)

        wrapper = self.base / "bin/alpha"
        self.assertTrue(wrapper.is_file())
        self.assertIn("TARGET_APP=", wrapper.read_text())
        self.assertIn(f'Exec="{wrapper}" %U', desktop.read_text())

        argv, run = self.run_wrapper("alpha")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--appimage", argv)
        self.assertIn(str(app), argv)
        self.assertIn(f"--private={self.base}/sandbox/alpha", argv)

    def test_no_net_sets_wrapper_default(self):
        self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")

        proc = self.run_cli("--no-net")
        self.assertEqual(proc.returncode, 0, proc.stderr)

        argv, run = self.run_wrapper("alpha")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--net=none", argv)
        desktop = (self.base / "desktop/alpha.desktop").read_text()
        self.assertIn(f'Exec="{self.base}/bin/alpha" %U', desktop)

    def test_config_controls_firejail_arguments(self):
        self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")
        for path in ("shared", "home/shared", "home/ro"):
            (self.base / path).mkdir(exist_ok=True)
        self.assertEqual(self.run_cli().returncode, 0)

        conf = self.base / "conf/alpha.conf"
        conf.write_text(
            "\n".join(
                [
                    "net=off",
                    "sound=off",
                    "gpu=off",
                    "devices=off",
                    "caps_drop=on",
                    "seccomp=on",
                    f"path={self.base}/shared",
                    f"ropath={self.base}/home/ro",
                    f"path={self.base}/home/shared",
                    "path=relative/path",
                    "ropath=/nonexistent",
                    "",
                ]
            )
        )

        argv, run = self.run_wrapper("alpha")
        self.assertEqual(run.returncode, 0, run.stderr)
        for flag in (
            "--net=none",
            "--nosound",
            "--no3d",
            "--private-dev",
            "--caps.drop=all",
            "--seccomp",
        ):
            self.assertIn(flag, argv)
        self.assertIn(f"--whitelist={self.base}/sandbox/alpha", argv)
        self.assertIn(f"--whitelist={self.base}/home/shared", argv)
        self.assertIn(f"--read-only={self.base}/home/ro", argv)
        self.assertFalse(any(arg.startswith("--private=") for arg in argv))
        self.assertIn(f"HOME={self.base}/sandbox/alpha", argv)
        self.assertIn("Geçersiz yol atlandı: relative/path", run.stderr)
        self.assertIn("Yol yok, atlandı: /nonexistent", run.stderr)
        self.assertNotIn("relative/path", argv)

    def test_remove_deletes_wrapper_and_restores_desktop(self):
        app = self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")
        self.assertEqual(self.run_cli().returncode, 0)

        proc = self.run_cli("--remove")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse((self.base / "bin/alpha").exists())
        desktop = (self.base / "desktop/alpha.desktop").read_text()
        self.assertIn(f'Exec="{app}" %U', desktop)
        self.assertIn("Sandbox verisi korundu", proc.stdout)

    def test_duplicate_slug_processed_once(self):
        self.make_app("Dup.AppImage")
        self.make_app("dup.appimage", subdir="sub")
        (self.base / "apps/NotAnApp.AppImage").write_text("not an appimage")
        self.seed_icon("dup")

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr.count("Atlandı (aynı ad: dup)"), 1)
        self.assertTrue((self.base / "bin/dup").is_file())
        self.assertFalse((self.base / "bin/not-an-app").exists())

    def test_selectors_limit_install_to_matching_apps(self):
        self.make_app("Alpha.AppImage")
        beta = self.make_app("Beta Tool.AppImage")
        self.seed_icon("alpha")
        self.seed_icon("beta-tool")

        proc = self.run_cli("alpha")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((self.base / "bin/alpha").is_file())
        self.assertFalse((self.base / "bin/beta-tool").exists())
        self.assertTrue((self.base / "desktop/alpha.desktop").is_file())
        self.assertFalse((self.base / "desktop/beta-tool.desktop").exists())

        proc = self.run_cli("--no-net", beta.name)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((self.base / "bin/beta-tool").is_file())
        argv, run = self.run_wrapper("beta-tool")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--net=none", argv)

    def test_selector_can_target_shadowed_duplicate(self):
        self.make_app("Dup.AppImage")
        second = self.make_app("dup.appimage", subdir="sub")
        self.seed_icon("dup")

        proc = self.run_cli(str(second))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        wrapper = self.base / "bin/dup"
        self.assertTrue(wrapper.is_file())
        self.assertIn(str(second), wrapper.read_text())

    def test_selector_limits_remove_to_matching_apps(self):
        app = self.make_app("Alpha.AppImage")
        self.make_app("Beta.AppImage")
        self.seed_icon("alpha")
        self.seed_icon("beta")
        self.assertEqual(self.run_cli().returncode, 0)

        proc = self.run_cli("--remove", "alpha")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse((self.base / "bin/alpha").exists())
        self.assertTrue((self.base / "bin/beta").is_file())
        self.assertIn(
            f'Exec="{app}" %U',
            (self.base / "desktop/alpha.desktop").read_text(),
        )
        self.assertIn(
            f'Exec="{self.base}/bin/beta" %U',
            (self.base / "desktop/beta.desktop").read_text(),
        )

    def test_unknown_selector_fails(self):
        self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")

        for args in (("missing",), ("--remove", "missing")):
            proc = self.run_cli(*args)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("Seçimle eşleşen uygulama bulunamadı", proc.stderr)
        self.assertFalse((self.base / "bin/alpha").exists())

    def test_no_net_and_remove_are_mutually_exclusive(self):
        proc = self.run_cli("--no-net", "--remove")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("birlikte kullanılamaz", proc.stderr)

    def test_selected_foreign_wrapper_remove_fails(self):
        self.make_app("Foreign.AppImage")
        foreign = self.base / "bin/foreign"
        foreign.write_text("#!/bin/sh\nexit 0\n")

        proc = self.run_cli("--remove", "foreign")
        self.assertEqual(proc.returncode, 1)
        self.assertTrue(foreign.is_file())
        self.assertIn("atlanan: 1", proc.stdout)

    def test_foreign_wrapper_is_not_overwritten(self):
        self.make_app("Foreign.AppImage")
        foreign = self.base / "bin/foreign"
        foreign.write_text("#!/bin/sh\nexit 0\n")

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(foreign.read_text(), "#!/bin/sh\nexit 0\n")
        self.assertIn("Atlandı (mevcut dosya", proc.stderr)
        self.assertFalse((self.base / "desktop/foreign.desktop").exists())

        proc = self.run_cli("--remove")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(foreign.is_file())
        self.assertIn("Atlandı (bu scriptin ürettiği", proc.stderr)

    def test_control_characters_do_not_inject_desktop_keys(self):
        self.make_app("Evil\nHidden=true.AppImage")
        self.seed_icon("evil-hidden-true")

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        desktop = self.base / "desktop/evil-hidden-true.desktop"
        for line in desktop.read_text().splitlines():
            self.assertFalse(line.startswith("Hidden="), line)

        proc = self.run_cli("--remove")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for line in desktop.read_text().splitlines():
            self.assertFalse(line.startswith("Hidden="), line)

    def test_symlinked_and_deep_appimages(self):
        real = self.make_app("Real.AppImage")
        (self.base / "apps/Alias.AppImage").symlink_to(real)
        self.make_app("Deep.AppImage", subdir="sub/deep")
        for slug in ("real", "alias"):
            self.seed_icon(slug)

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((self.base / "bin/real").is_file())
        self.assertTrue((self.base / "bin/alias").is_file())
        self.assertFalse((self.base / "bin/deep").exists())

    def test_desktop_exec_escapes_special_paths(self):
        bin_dir = self.base / 'bin "quoted" %dir'
        self.env["BIN_DIR"] = str(bin_dir)
        self.make_app("Weird.AppImage")
        self.seed_icon("weird")

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((bin_dir / "weird").is_file())
        desktop = (self.base / "desktop/weird.desktop").read_text()
        exec_line = next(
            line for line in desktop.splitlines() if line.startswith("Exec=")
        )
        self.assertIn('\\"quoted\\"', exec_line)
        self.assertIn("%%dir", exec_line)

    def test_missing_apps_dir_fails(self):
        shutil.rmtree(self.base / "apps")
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("Uygulama klasörü yok", proc.stderr)

    def test_unknown_option_fails(self):
        proc = self.run_cli("--bogus")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Bilinmeyen seçenek", proc.stderr)


class SlugifyTest(unittest.TestCase):
    def test_matches_legacy_bash_rules(self):
        self.assertEqual(slugify("İndir.AppImage"), "ndir")
        self.assertEqual(slugify("Çağrı Aracı.AppImage"), "a-r-arac")
        self.assertEqual(slugify("Foo.AppImage.desktop"), "foo")
        self.assertEqual(slugify("Foo.DESKTOP"), "foo.desktop")
        self.assertEqual(slugify("Uygulama.APPIMAGE"), "uygulama")


class PathRulesTest(unittest.TestCase):
    def test_rejects_relative_traversal_and_home(self):
        self.assertFalse(is_valid_path("relative/path"))
        self.assertFalse(is_valid_path("/tmp/../etc"))
        self.assertFalse(is_valid_path(str(HOME)))
        self.assertTrue(is_valid_path(str(HOME / "shared")))


if __name__ == "__main__":
    unittest.main()
