"""fjwrap CLI'ı için uçtan uca testler (geçici dizinlerde çalışır)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import fjwrap.config as sandbox_config  # noqa: E402
from fjwrap.config import HOME, is_valid_path, slugify  # noqa: E402

SCRIPT = ROOT / "fjwrap"


class CliFixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        for name in ("apps", "bin", "desktop", "icons", "conf", "sandbox", "home"):
            (self.base / name).mkdir()

        self.fakebin = self.base / "fakebin"
        self.fakebin.mkdir()
        firejail = self.fakebin / "firejail"
        firejail.write_text(
            """#!/usr/bin/env python3
import os
import sys

with open(os.environ["FIREJAIL_LOG"], "w", encoding="utf-8", errors="surrogateescape") as log:
    log.write("\\n".join(sys.argv[1:]) + "\\n")
    log.write("HOME=" + os.environ.get("HOME", "") + "\\n")
"""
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

    def make_binary(self, name: str, subdir: str = "") -> Path:
        path = self.base / "apps" / subdir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        path.chmod(0o755)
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
            [str(self.base / "bin" / slug), *args],
            capture_output=True,
            text=True,
            env=self.env,
        )
        argv = (
            log.read_bytes().decode("utf-8", "surrogateescape").splitlines()
            if log.exists()
            else []
        )
        return argv, proc


class FjwrapCliTest(CliFixture):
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

    def test_install_executable_binary_without_appimage_flag(self):
        app = self.make_binary("Tool")
        self.assertEqual(self.run_cli().returncode, 0)

        wrapper = self.base / "bin/tool"
        self.assertTrue(wrapper.is_file())
        self.assertIn("APP_TYPE='binary'", wrapper.read_text())
        (self.base / "conf/tool.conf").write_text("net=off\n")

        argv, run = self.run_wrapper("tool")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("--appimage", argv)
        self.assertIn("--net=none", argv)
        self.assertIn(str(app), argv)
        self.assertIn(f"--private={self.base}/sandbox/tool", argv)
        self.assertIn(
            f'Exec="{wrapper}" %U',
            (self.base / "desktop/tool.desktop").read_text(),
        )

    def test_install_non_executable_elf_binary(self):
        app = self.base / "apps/DownloadedTool"
        app.write_bytes(b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 32)

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(app.stat().st_mode & 0o111)
        wrapper = self.base / "bin/downloadedtool"
        self.assertTrue(wrapper.is_file())
        argv, run = self.run_wrapper("downloadedtool")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("--appimage", argv)

    def test_sync_updates_only_related_desktop_entries(self):
        self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")
        desktop_dir = self.base / "desktop"
        handler = desktop_dir / "alpha-handler.desktop"
        handler.write_text("[Desktop Entry]\nName=Alpha Handler\nExec=/old/alpha %U\n")
        editor = desktop_dir / "editor.desktop"
        editor_text = "[Desktop Entry]\nName=Alpha\nExec=/usr/bin/alpha-editor %U\n"
        editor.write_text(editor_text)
        not_alpha = desktop_dir / "not-alpha.desktop"
        not_alpha_text = (
            "[Desktop Entry]\nName=NotAlpha\nExec=/x/NotAlpha.AppImage %U\n"
        )
        not_alpha.write_text(not_alpha_text)
        other = desktop_dir / "other.desktop"
        other_text = "[Desktop Entry]\nName=Other\nExec=/other/Alpha.AppImage %U\n"
        other.write_text(other_text)

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        wrapper = self.base / "bin/alpha"
        self.assertIn(f'Exec="{wrapper}" %U', handler.read_text())
        self.assertEqual(editor.read_text(), editor_text)
        self.assertEqual(not_alpha.read_text(), not_alpha_text)
        self.assertEqual(other.read_text(), other_text)

    def test_sync_fixes_broken_icon_on_existing_desktop_entry(self):
        app = self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")
        desktop_dir = self.base / "desktop"

        # AppImageKit'in oluşturduğu tarz: Exec AppImage'e işaret ediyor,
        # Icon= hicolor'da karşılığı olmayan bir ad gösteriyor.
        broken = desktop_dir / "alpha.desktop"
        broken.write_text(
            f"[Desktop Entry]\nName=Alpha\nExec={app} %U\nIcon=nonexistent-icon\n"
        )
        # Icon= satırı hiç olmayan kısayol.
        no_icon = desktop_dir / "alpha-handler.desktop"
        no_icon.write_text(f"[Desktop Entry]\nName=Alpha Handler\nExec={app} %U\n")
        # Icon= zaten çözümlenebilen kısayol — ikon satırına dokunulmamalı.
        working = desktop_dir / "alpha-working.desktop"
        working.write_text(
            f"[Desktop Entry]\nName=Alpha Working\nExec={app} %U\nIcon=alpha\n"
        )

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)

        broken_text = broken.read_text()
        self.assertIn("Icon=alpha\n", broken_text)
        self.assertNotIn("nonexistent-icon", broken_text)
        self.assertIn("Icon=alpha\n", no_icon.read_text())
        # Çözümbilen Icon= değeri korunmalı (Exec güncellenebilir).
        self.assertIn("Icon=alpha\n", working.read_text())
        self.assertNotIn("nonexistent", working.read_text())

    def test_unrelated_desktop_entry_with_same_name_is_not_hijacked(self):
        self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")
        desktop_dir = self.base / "desktop"
        system_entry = desktop_dir / "system-alpha.desktop"
        original = (
            "[Desktop Entry]\nType=Application\nName=Alpha\nExec=/usr/bin/alpha %U\n"
        )
        system_entry.write_text(original)
        handler_entry = desktop_dir / "org.example.Handler.desktop"
        handler_original = (
            "[Desktop Entry]\nType=Application\nName=Alpha Handler\n"
            "Exec=/usr/bin/alpha-handler %U\n"
        )
        handler_entry.write_text(handler_original)

        self.assertEqual(self.run_cli().returncode, 0)
        self.assertEqual(system_entry.read_text(), original)
        self.assertEqual(handler_entry.read_text(), handler_original)

        self.assertEqual(self.run_cli("--remove").returncode, 0)
        self.assertEqual(system_entry.read_text(), original)
        self.assertEqual(handler_entry.read_text(), handler_original)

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
        self.assertIn(f"--whitelist={self.base}/shared", argv)
        self.assertIn(f"--read-write={self.base}/shared", argv)
        self.assertFalse(any(arg.startswith("--private=") for arg in argv))
        self.assertIn(f"HOME={self.base}/sandbox/alpha", argv)
        self.assertIn("Geçersiz yol atlandı: relative/path", run.stderr)
        self.assertIn("Yol yok, atlandı: /nonexistent", run.stderr)
        self.assertNotIn("relative/path", argv)

    def test_home_aliases_are_not_shared(self):
        self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")
        self.assertEqual(self.run_cli().returncode, 0)

        home = self.base / "home"
        (home / "shared").mkdir()
        home_link = self.base / "home-link"
        home_link.symlink_to(home, target_is_directory=True)
        conf = self.base / "conf/alpha.conf"
        conf.write_text(
            "\n".join(
                [
                    f"path={home}/",
                    f"path={home}/.",
                    f"path={home_link}",
                    f"path={home / 'shared'}",
                    f"path={self.base}",
                    "",
                ]
            )
        )

        argv, run = self.run_wrapper("alpha")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr.count("Ev dizininin tamamı paylaşılamaz"), 4)
        self.assertIn(f"--whitelist={home / 'shared'}", argv)
        self.assertNotIn(f"--whitelist={home}/", argv)
        self.assertNotIn(f"--whitelist={home}/.", argv)
        self.assertNotIn(f"--whitelist={home_link}", argv)
        self.assertNotIn(f"--whitelist={self.base}", argv)

    def test_wrapper_rejects_config_control_characters(self):
        self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")
        self.assertEqual(self.run_cli().returncode, 0)
        shared = self.base / "shared"
        shared.mkdir()
        conf = self.base / "conf/alpha.conf"

        self.env["LC_ALL"] = "C"
        for separator in ("\x00", "\r", "\v", "\u2028", "\u0080", "\u0085"):
            conf.write_bytes(
                ("net=on\n" + f"path={shared}{separator}net=off\n").encode()
            )
            argv, run = self.run_wrapper("alpha")
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("Geçersiz yol atlandı", run.stderr)
            self.assertNotIn("--net=none", argv)

    def test_nul_in_flag_is_not_accepted(self):
        self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")
        self.assertEqual(self.run_cli().returncode, 0)
        conf = self.base / "conf/alpha.conf"
        conf.write_bytes(b"net=off\x00\n")

        argv, run = self.run_wrapper("alpha")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("--net=none", argv)

    def test_crlf_config_is_supported(self):
        self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")
        self.assertEqual(self.run_cli().returncode, 0)
        shared = self.base / "shared"
        shared.mkdir()
        conf = self.base / "conf/alpha.conf"
        conf.write_bytes(b"net=off\r\n" + f"path={shared}\r\n".encode())

        argv, run = self.run_wrapper("alpha")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--net=none", argv)
        self.assertIn(f"--whitelist={shared}", argv)
        self.assertIn(f"--read-write={shared}", argv)

        conf.write_bytes(b"net=off\r")
        argv, run = self.run_wrapper("alpha")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--net=none", argv)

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

    def test_selected_foreign_wrapper_install_fails(self):
        self.make_app("Foreign.AppImage")
        foreign = self.base / "bin/foreign"
        foreign.write_text("#!/bin/sh\nexit 0\n")

        proc = self.run_cli("foreign")
        self.assertEqual(proc.returncode, 1)
        self.assertTrue(foreign.is_file())
        self.assertIn("atlanan: 1", proc.stdout)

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
        bin_dir = self.base / 'bin "quoted" %dir %U'
        self.env["BIN_DIR"] = str(bin_dir)
        app = self.make_app("Weird.AppImage")
        self.seed_icon("weird")

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((bin_dir / "weird").is_file())
        desktop = (self.base / "desktop/weird.desktop").read_text()
        exec_line = next(
            line for line in desktop.splitlines() if line.startswith("Exec=")
        )
        self.assertIn('\\\\"quoted\\\\"', exec_line)
        self.assertIn("%%dir", exec_line)
        self.assertIn("%%U", exec_line)

        first_exec = exec_line
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        desktop = (self.base / "desktop/weird.desktop").read_text()
        exec_line = next(
            line for line in desktop.splitlines() if line.startswith("Exec=")
        )
        self.assertEqual(exec_line, first_exec)

        proc = self.run_cli("--remove")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        desktop = (self.base / "desktop/weird.desktop").read_text()
        self.assertIn(f'Exec="{app}" %U', desktop)

    def test_desktop_exec_escapes_gnome_special_characters(self):
        bin_dir = self.base / 'bin \\slash $dollar `backtick` "quoted"'
        self.env["BIN_DIR"] = str(bin_dir)
        self.make_app("Weird.AppImage")
        self.seed_icon("weird")

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        desktop = self.base / "desktop/weird.desktop"
        exec_line = next(
            line
            for line in desktop.read_text().splitlines()
            if line.startswith("Exec=")
        )
        bs = chr(92)
        self.assertIn(bs * 2 + '"quoted' + bs * 2 + '"', exec_line)
        self.assertIn(bs * 4 + "slash", exec_line)
        self.assertIn(bs * 2 + "$dollar", exec_line)
        self.assertIn(bs * 2 + "`backtick", exec_line)

        first_exec = exec_line
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        exec_line = next(
            line
            for line in desktop.read_text().splitlines()
            if line.startswith("Exec=")
        )
        self.assertEqual(exec_line, first_exec)

    def test_import_copies_appimage_without_creating_wrapper(self):
        source = self.base / "incoming/External.AppImage"
        source.parent.mkdir()
        payload = b"\x7fELF\x02\x01\x01\x00AI" + b"\x00" * 64
        source.write_bytes(payload)

        proc = self.run_cli("--import", str(source))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        destination = self.base / "apps/External.AppImage"
        self.assertEqual(destination.read_bytes(), payload)
        self.assertTrue(source.is_file())
        self.assertFalse((self.base / "bin/external").exists())
        self.assertFalse((self.base / "desktop/external.desktop").exists())

    def test_import_copies_executable_binary(self):
        source = self.base / "incoming/Tool"
        source.parent.mkdir()
        source.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        source.chmod(0o755)

        proc = self.run_cli("--import", str(source))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        destination = self.base / "apps/Tool"
        self.assertEqual(destination.read_bytes(), source.read_bytes())
        self.assertTrue(destination.stat().st_mode & 0o111)
        self.assertFalse((self.base / "bin/tool").exists())

    def test_import_creates_missing_apps_dir(self):
        shutil.rmtree(self.base / "apps")
        source = self.base / "incoming/New.AppImage"
        source.parent.mkdir()
        source.write_bytes(b"\x7fELF\x02\x01\x01\x00AI" + b"\x00" * 64)

        proc = self.run_cli("--import", str(source))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((self.base / "apps/New.AppImage").is_file())

    def test_import_rejects_invalid_file_and_preserves_existing_file(self):
        existing = self.make_app("Same.AppImage")
        existing.write_bytes(b"keep")
        source = self.base / "incoming/Same.AppImage"
        source.parent.mkdir()
        source.write_bytes(b"\x7fELF\x02\x01\x01\x00AI" + b"\x00" * 64)
        invalid = self.base / "incoming/NotAnApp.AppImage"
        invalid.write_text("not an AppImage")

        proc = self.run_cli("--import", str(source), "--import", str(invalid))
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(existing.read_bytes(), b"keep")
        self.assertFalse((self.base / "apps/NotAnApp.AppImage").exists())
        self.assertTrue(source.is_file())

    def test_import_existing_apps_dir_file_is_noop(self):
        app = self.make_app("Alpha.AppImage")
        proc = self.run_cli("--import", str(app))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Zaten içe aktarıldı", proc.stdout)

    def test_extra_folder_is_scanned_and_can_be_removed(self):
        extra = self.base / "extra"
        extra.mkdir()
        (extra / "Extra.AppImage").write_bytes(
            b"\x7fELF\x02\x01\x01\x00AI" + b"\x00" * 64
        )

        proc = self.run_cli("--add-folder", str(extra))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        config = self.base / "conf/extra_folders.conf"
        self.assertIn(f"folder={extra}", config.read_text())

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((self.base / "bin/extra").is_file())

        proc = self.run_cli("--remove-folder", str(extra))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(config.read_text(), "")

    def test_import_options_require_a_path(self):
        for option in ("--import", "--add-folder", "--remove-folder"):
            proc = self.run_cli(option)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("yol gerekli", proc.stderr)
        proc = self.run_cli("--import", "--no-net")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("yol gerekli", proc.stderr)

    def test_import_action_cannot_be_combined_with_install(self):
        proc = self.run_cli("--import", "/tmp/Example.AppImage", "alpha")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("birlikte kullanılamaz", proc.stderr)

    def test_import_supports_non_utf8_filename(self):
        incoming = os.fsencode(self.base / "incoming")
        os.mkdir(incoming)
        raw_source = incoming + b"/NonUtf8-" + bytes([255]) + b".AppImage"
        payload = bytes([127, 69, 76, 70, 2, 1, 1, 0]) + b"AI" + bytes(64)
        with open(raw_source, "wb") as handle:
            handle.write(payload)

        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--import", os.fsdecode(raw_source)],
            env=self.env,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        raw_destination = (
            os.fsencode(self.base / "apps") + b"/NonUtf8-" + bytes([255]) + b".AppImage"
        )
        self.assertTrue(os.path.isfile(raw_destination))

    def test_install_supports_non_utf8_filename(self):
        raw_app = os.fsencode(self.base / "apps") + b"/Bad-\xff.AppImage"
        with open(raw_app, "wb") as handle:
            handle.write(b"\x7fELF\x02\x01\x01\x00AI" + b"\0" * 64)

        proc = subprocess.run(
            [sys.executable, str(SCRIPT)], env=self.env, capture_output=True
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn(b"Traceback", proc.stderr)
        self.assertTrue((self.base / "bin/bad").is_file())
        self.assertTrue((self.base / "desktop/bad.desktop").is_file())
        self.assertIn(b"\\udcff", proc.stdout)

        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--remove"], env=self.env, capture_output=True
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn(b"Traceback", proc.stderr)
        self.assertFalse((self.base / "bin/bad").exists())

    def test_missing_apps_dir_fails(self):
        shutil.rmtree(self.base / "apps")
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("Uygulama klasörü yok", proc.stderr)

    def test_unknown_option_fails(self):
        proc = self.run_cli("--bogus")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Bilinmeyen seçenek", proc.stderr)


class WrapperRuntimeTest(CliFixture):
    def install_alpha(self):
        self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_defaults_used_until_app_conf_exists(self):
        self.install_alpha()
        (self.base / "conf/defaults.conf").write_text("net=off\n")
        argv, run = self.run_wrapper("alpha")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--net=none", argv)

        # Uygulamanın kendi conf'u kaydedilince genel varsayılanlar kullanılmaz.
        (self.base / "conf/alpha.conf").write_text("net=on\n")
        argv, run = self.run_wrapper("alpha")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("--net=none", argv)

    def test_unreadable_conf_refuses_launch(self):
        self.install_alpha()
        conf = self.base / "conf/alpha.conf"
        conf.write_text("net=off\n")
        conf.chmod(0)
        try:
            argv, run = self.run_wrapper("alpha")
        finally:
            conf.chmod(0o644)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("okunamıyor", run.stderr)
        self.assertEqual(argv, [])

    def test_own_state_paths_are_skipped(self):
        self.install_alpha()
        (self.base / "conf/inner").mkdir()
        (self.base / "sandbox/other").mkdir()
        shared = self.base / "shared"
        shared.mkdir()
        (self.base / "conf/alpha.conf").write_text(
            f"path={self.base}/conf/inner\n"
            f"path={self.base}/sandbox/other\n"
            f"path={shared}\n"
        )
        argv, run = self.run_wrapper("alpha")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr.count("Sandbox kendi verisi paylaşılamaz"), 2)
        self.assertNotIn(f"--read-write={self.base}/conf/inner", argv)
        self.assertNotIn(f"--read-write={self.base}/sandbox/other", argv)
        self.assertIn(f"--read-write={shared}", argv)

    def test_seed_copies_host_settings_without_overwrite(self):
        self.install_alpha()
        gtk = Path(self.env["HOME"]) / ".config/gtk-3.0"
        gtk.mkdir(parents=True)
        (gtk / "settings.ini").write_text("host\n")
        _argv, run = self.run_wrapper("alpha")
        self.assertEqual(run.returncode, 0, run.stderr)
        seeded = self.base / "sandbox/alpha/.config/gtk-3.0/settings.ini"
        self.assertEqual(seeded.read_text(), "host\n")

        (gtk / "settings.ini").write_text("changed\n")
        self.run_wrapper("alpha")
        self.assertEqual(seeded.read_text(), "host\n")


class SlugifyTest(unittest.TestCase):
    def test_matches_legacy_bash_rules(self):
        self.assertEqual(slugify("İndir.AppImage"), "ndir")
        self.assertEqual(slugify("Çağrı Aracı.AppImage"), "a-r-arac")
        self.assertEqual(slugify("Foo.AppImage.desktop"), "foo")
        self.assertEqual(slugify("Foo.DESKTOP"), "foo.desktop")
        self.assertEqual(slugify("Uygulama.APPIMAGE"), "uygulama")


class ListAppsTest(unittest.TestCase):
    def test_duplicate_order_matches_cli_byte_sort(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apps = root / "apps"
            (apps / "sub").mkdir(parents=True)
            (apps / "video.AppImage").write_bytes(b"\0" * 8 + b"AI")
            (apps / "sub/video.appimage").write_bytes(b"\0" * 8 + b"AI")
            with (
                patch.object(sandbox_config, "APPS_DIR", apps),
                patch.object(sandbox_config, "BIN_DIR", root / "bin"),
                patch.object(sandbox_config, "CONFIG_DIR", root / "conf"),
            ):
                listed = sandbox_config.list_apps()
            self.assertEqual(
                [name for name, _slug, _wrapped in listed], ["video.appimage"]
            )

    def test_executable_binary_is_included_and_plain_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apps = root / "apps"
            apps.mkdir()
            binary = apps / "Tool"
            binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            binary.chmod(0o755)
            plain = apps / "README"
            plain.write_text("not an application\n", encoding="utf-8")
            with (
                patch.object(sandbox_config, "APPS_DIR", apps),
                patch.object(sandbox_config, "BIN_DIR", root / "bin"),
                patch.object(sandbox_config, "CONFIG_DIR", root / "conf"),
            ):
                self.assertTrue(sandbox_config.is_wrappable(binary))
                self.assertFalse(sandbox_config.is_wrappable(plain))
                listed = sandbox_config.list_apps()
            self.assertEqual([name for name, _slug, _wrapped in listed], ["Tool"])

    def test_extra_folders_are_included(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apps = root / "apps"
            extra = root / "extra"
            apps.mkdir()
            extra.mkdir()
            (apps / "Local.AppImage").write_bytes(b"\0" * 8 + b"AI")
            (extra / "Remote.AppImage").write_bytes(b"\0" * 8 + b"AI")
            with (
                patch.object(sandbox_config, "APPS_DIR", apps),
                patch.object(sandbox_config, "BIN_DIR", root / "bin"),
                patch.object(sandbox_config, "CONFIG_DIR", root / "conf"),
            ):
                sandbox_config.save_extra_dirs([extra])
                listed = sandbox_config.list_apps()
            self.assertEqual(
                [name for name, _slug, _wrapped in listed],
                ["Local.AppImage", "Remote.AppImage"],
            )


class ConfigFileTest(unittest.TestCase):
    def test_line_breaks_cannot_inject_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            with (
                patch.object(sandbox_config, "CONFIG_DIR", root),
                patch.object(sandbox_config, "HOME", home),
            ):
                for separator in ("\x00", "\r", "\v", "\u2028", "\u0080", "\u0085"):
                    (root / "alpha.conf").write_bytes(
                        ("net=on\n" + f"path=/tmp/ok{separator}net=off\n").encode()
                    )
                    cfg = sandbox_config.load_config("alpha")
                    self.assertTrue(cfg.flags["net"], repr(separator))
                    self.assertEqual(cfg.rw_paths, [], repr(separator))

    def test_invalid_bytes_follow_wrapper_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            with (
                patch.object(sandbox_config, "CONFIG_DIR", root),
                patch.object(sandbox_config, "HOME", home),
            ):
                (root / "alpha.conf").write_bytes(b"net=off\n\xff\n")
                cfg = sandbox_config.load_config("alpha")
                self.assertFalse(cfg.flags["net"])

                (root / "alpha.conf").write_bytes(b"net=off\x00\n")
                cfg = sandbox_config.load_config("alpha")
                self.assertTrue(cfg.flags["net"])

    def test_non_utf8_path_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            conf = root / "conf"
            home.mkdir()
            conf.mkdir()
            raw_path = os.fsencode(root / "shared") + b"\xff"
            os.mkdir(raw_path)
            path = os.fsdecode(raw_path)
            with (
                patch.object(sandbox_config, "CONFIG_DIR", conf),
                patch.object(sandbox_config, "HOME", home),
            ):
                cfg = sandbox_config.AppConfig()
                cfg.rw_paths = [path]
                sandbox_config.save_config("alpha", cfg)
                loaded = sandbox_config.load_config("alpha")
            self.assertEqual(loaded.rw_paths, [path])
            self.assertIn(b"\xff", (conf / "alpha.conf").read_bytes())

    def test_crlf_config_is_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            conf = root / "conf"
            shared = root / "shared"
            home.mkdir()
            conf.mkdir()
            shared.mkdir()
            with (
                patch.object(sandbox_config, "CONFIG_DIR", conf),
                patch.object(sandbox_config, "HOME", home),
            ):
                (conf / "alpha.conf").write_bytes(
                    b"net=off\r\n" + f"path={shared}\r\n".encode()
                )
                cfg = sandbox_config.load_config("alpha")
                self.assertFalse(cfg.flags["net"])
                self.assertEqual(cfg.rw_paths, [str(shared)])

                (conf / "alpha.conf").write_bytes(b"net=off\r")
                cfg = sandbox_config.load_config("alpha")
                self.assertFalse(cfg.flags["net"])

    def test_extra_dirs_round_trip_and_reject_injection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_path = os.fsencode(root / "extra") + bytes([255])
            os.mkdir(raw_path)
            path = Path(os.fsdecode(raw_path))
            with patch.object(sandbox_config, "CONFIG_DIR", root):
                sandbox_config.save_extra_dirs([path])
                self.assertEqual(sandbox_config.load_extra_dirs(), [path])
                with self.assertRaises(ValueError):
                    sandbox_config.save_extra_dirs([Path("/tmp/bad\nfolder=/etc")])
                self.assertEqual(sandbox_config.load_extra_dirs(), [path])


class DefaultsAndProfileTest(unittest.TestCase):
    def test_detect_profile_presets(self):
        self.assertEqual(
            sandbox_config.detect_profile(sandbox_config.default_flags()),
            sandbox_config.PROFILE_STANDARD,
        )
        self.assertEqual(
            sandbox_config.detect_profile(
                sandbox_config.flags_for_profile(sandbox_config.PROFILE_STRICT)
            ),
            sandbox_config.PROFILE_STRICT,
        )
        flags = sandbox_config.default_flags()
        flags["net"] = False
        self.assertEqual(
            sandbox_config.detect_profile(flags), sandbox_config.PROFILE_CUSTOM
        )

    def test_defaults_round_trip_and_config_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            conf = root / "conf"
            home.mkdir()
            conf.mkdir()
            with (
                patch.object(sandbox_config, "CONFIG_DIR", conf),
                patch.object(sandbox_config, "HOME", home),
                patch.object(sandbox_config, "SANDBOX_ROOT", root / "sandbox"),
            ):
                # Hiçbir dosya yokken yerleşik varsayılanlar.
                cfg = sandbox_config.load_config("alpha")
                self.assertEqual(cfg.flags, sandbox_config.default_flags())

                defaults = sandbox_config.AppConfig()
                defaults.flags["net"] = False
                sandbox_config.save_defaults(defaults)
                self.assertFalse(sandbox_config.load_defaults().flags["net"])
                # Uygulamaya özel conf yokken genel varsayılanlar kullanılır.
                self.assertFalse(sandbox_config.load_config("alpha").flags["net"])

                # Kendi conf'u kaydedilince genel varsayılanlara düşmez.
                app = sandbox_config.AppConfig()
                sandbox_config.save_config("alpha", app)
                self.assertTrue(sandbox_config.load_config("alpha").flags["net"])


class ConfigParityTest(CliFixture):
    """Paylaşılan model ve üretilen Python runtime'ın .conf yorumlamasını karşılaştırır."""

    def setUp(self):
        super().setUp()
        self.make_app("Alpha.AppImage")
        self.seed_icon("alpha")
        self.assertEqual(self.run_cli().returncode, 0)
        self.home = Path(self.env["HOME"])
        self.shared = self.base / "shared"
        self.shared.mkdir()
        self.conf = self.base / "conf/alpha.conf"

    def _python_firejail_args(self, cfg) -> list[str]:
        """load_config sonucunu runtime kurallarıyla firejail argümanına çevirir."""
        home_real = self.home.resolve()
        path_args = [(path, False) for path in cfg.rw_paths] + [
            (path, True) for path in cfg.ro_paths
        ]
        path_args = [
            (path, read_only)
            for path, read_only in path_args
            if os.path.exists(path)
            and not (
                Path(path).resolve() == home_real
                or home_real.is_relative_to(Path(path).resolve())
            )
        ]

        args: list[str] = []
        flag_map = {
            "net": "--net=none",
            "sound": "--nosound",
            "gpu": "--no3d",
            "devices": "--private-dev",
            "caps_drop": "--caps.drop=all",
            "seccomp": "--seccomp",
        }
        for key, flag in flag_map.items():
            enabled = (
                not cfg.flags[key]
                if key in ("net", "sound", "gpu", "devices")
                else cfg.flags[key]
            )
            if enabled:
                args.append(flag)

        home_prefix = f"{self.home}/"
        home_paths = [p for p, _ro in path_args if p.startswith(home_prefix)]
        tmp_paths = [
            p
            for p, _ro in path_args
            if not p.startswith(home_prefix) and (p == "/tmp" or p.startswith("/tmp/"))
        ]
        args += [f"--whitelist={p}" for p in home_paths]
        args += [f"--whitelist={p}" for p in tmp_paths]
        args += [
            f"--read-write={p}"
            for p, ro in path_args
            if not ro and not p.startswith(home_prefix)
        ]
        args += [f"--read-only={p}" for p, ro in path_args if ro]
        return args

    def assert_parity(self, payload: bytes) -> None:
        self.conf.write_bytes(payload)
        with (
            patch.object(sandbox_config, "HOME", self.home),
            patch.object(sandbox_config, "CONFIG_DIR", self.base / "conf"),
            patch.object(sandbox_config, "SANDBOX_ROOT", self.base / "sandbox"),
        ):
            cfg = sandbox_config.load_config("alpha")
        expected = self._python_firejail_args(cfg)
        argv, run = self.run_wrapper("alpha")
        self.assertEqual(run.returncode, 0, run.stderr)
        base_args = {
            "--appimage",
            "--noprofile",
            "--private-tmp",
            f"--private={self.base}/sandbox/alpha",
            f"--whitelist={self.base}/sandbox/alpha",
        }
        actual = [
            arg
            for arg in argv
            if arg != str(self.base / "apps/Alpha.AppImage")
            and not arg.startswith("HOME=")
            and arg not in base_args
        ]
        self.assertEqual(actual, expected)

    def test_flag_and_line_parity(self):
        cases = {
            "normal_crlf": b"net=off\r\nsound=off\r\n"
            + f"path={self.shared}\r\n".encode(),
            "no_final_newline": b"net=off",
            "invalid_values": b"net=yes\nsound=ON\ncaps_drop=1\n",
            "nul_in_flag": b"net=off\x00\n",
            "stray_invalid_utf8_line": b"net=off\n\xff\nsound=off\n",
            "nonexistent_path": b"path=/tmp/fjwrap-parity-missing-dir\n",
            "traversal_and_relative": b"path=relative/path\nropath=/tmp/../etc\n",
            "home_aliases": (
                f"path={self.home}/\npath={self.home}/.\npath={self.home}\n"
                f"path={self.home.parent}\npath=/\n"
            ).encode(),
            "duplicates_and_mixed": (
                f"path={self.shared}\nropath={self.shared}\npath={self.base}\n"
            ).encode(),
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                self.assert_parity(payload)

    def test_control_character_parity(self):
        for sep in (
            b"\x00",
            b"\r",
            b"\v",
            b"\x01",
            b"\x7f",
            b"\xc2\x85",
            "\u2028".encode(),
            "\u2029".encode(),
        ):
            with self.subTest(sep=sep):
                self.assert_parity(
                    b"net=on\n" + f"path={self.shared}".encode() + sep + b"net=off\n"
                )

    def test_symlink_to_home_parity(self):
        link = self.base / "home-link"
        link.symlink_to(self.home, target_is_directory=True)
        self.assert_parity(f"path={link}\n".encode())

    def test_non_utf8_path_parity(self):
        raw_dir = os.fsencode(self.base) + b"/shared-\xff"
        os.mkdir(raw_dir)
        self.assert_parity(b"path=" + raw_dir + b"\n")


class PathRulesTest(unittest.TestCase):
    def test_rejects_relative_traversal_and_home(self):
        self.assertFalse(is_valid_path("relative/path"))
        self.assertFalse(is_valid_path("/tmp/../etc"))
        self.assertFalse(is_valid_path(str(HOME)))
        self.assertTrue(is_valid_path(str(HOME / "shared")))

    def test_rejects_home_aliases_and_config_controls(self):
        values = (
            str(HOME) + "/",
            str(HOME) + "/.",
            str(HOME.parent),
            "/",
            "/tmp/bad\rnet=off",
            "/tmp/bad\x00net=off",
            "/tmp/bad\u2028net=off",
            "/tmp/bad\u0080net=off",
        )
        for value in values:
            self.assertFalse(is_valid_path(value), repr(value))

    def test_rejects_own_state_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            conf = root / "conf"
            sand = root / "sandbox"
            for directory in (home, conf, sand):
                directory.mkdir()
            (conf / "inner").mkdir()
            (sand / "other").mkdir()
            with (
                patch.object(sandbox_config, "CONFIG_DIR", conf),
                patch.object(sandbox_config, "SANDBOX_ROOT", sand),
                patch.object(sandbox_config, "HOME", home),
            ):
                self.assertFalse(is_valid_path(str(conf)))
                self.assertFalse(is_valid_path(str(conf / "inner")))
                self.assertFalse(is_valid_path(str(sand / "other")))
                self.assertTrue(is_valid_path(str(root / "shared")))

    def test_rejects_symlink_to_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            link = root / "home-link"
            link.symlink_to(home, target_is_directory=True)
            with patch.object(sandbox_config, "HOME", home):
                self.assertFalse(is_valid_path(str(link)))


if __name__ == "__main__":
    unittest.main()
