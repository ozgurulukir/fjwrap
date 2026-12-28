#!/usr/bin/env python3
"""Kaynak klasörlerdeki uygulamalar için GTK4 sandbox yöneticisi."""

import subprocess
import sys
import threading
import unicodedata
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from .import_dialog import ImportDialog  # noqa: E402
from .config import (  # noqa: E402
    APPS_DIR,
    PROFILE_LABELS,
    detect_profile,
    list_apps,
    load_config,
)
from .settings_dialog import SettingsDialog  # noqa: E402

SCRIPT = Path(sys.argv[0]).resolve().with_name("fjwrap")
if not SCRIPT.exists():
    SCRIPT = Path(__file__).resolve().parents[2] / "fjwrap"
INSTALL_BUTTON_LABEL = "Kur / güncelle"
REMOVE_BUTTON_LABEL = "Sarmalayıcıları kaldır"

APP_CSS = """
.section-title {
    font-weight: 700;
    font-size: 1em;
}
.subtitle {
    font-size: 0.85em;
    opacity: 0.72;
}
.status-off {
    opacity: 0.6;
}
.app-name {
    font-weight: 600;
}
.list-card {
    border-radius: 12px;
    background-color: @theme_base_color;
    border: 1px solid alpha(@borders, 0.85);
}
.list-card row {
    padding: 8px 12px;
}
.list-card row:hover {
    background-color: alpha(@theme_fg_color, 0.04);
}
.list-card row:not(:last-child) {
    border-bottom: 1px solid alpha(@borders, 0.45);
}
.log-card {
    border-radius: 12px;
    background-color: @theme_base_color;
    border: 1px solid alpha(@borders, 0.85);
}
.log-view {
    font-size: 0.88em;
    background-color: transparent;
}
.empty-state {
    padding: 28px 20px;
    opacity: 0.75;
}
.error-banner {
    color: @error_color;
    font-weight: 600;
}
.message-banner {
    border-radius: 8px;
    padding: 8px 12px;
    font-weight: 600;
}
.message-success {
    color: @success_color;
    background-color: alpha(@success_color, 0.14);
}
.message-error {
    color: @error_color;
    background-color: alpha(@error_color, 0.12);
}
.invalid-path {
    color: @error_color;
}
.missing-path {
    opacity: 0.75;
}
.pill-badge {
    border-radius: 999px;
    padding: 2px 8px;
    font-size: 0.8em;
    font-weight: 600;
}
.pill-ok {
    background-color: alpha(@success_color, 0.14);
    color: @success_color;
}
.pill-off {
    background-color: alpha(@theme_fg_color, 0.08);
    color: alpha(@theme_fg_color, 0.72);
}
"""


def _install_css() -> None:
    display = Gdk.Display.get_default()
    if display is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_string(APP_CSS)
    Gtk.StyleContext.add_provider_for_display(
        display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


def _fold(text: str) -> str:
    """Arama için aksanları ve Türkçe i/ı farkını normalize eder."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.replace("ı", "i")


def _import_args(paths: list[str]) -> list[str]:
    return [item for path in paths for item in ("--import", path)]


def _install_args(slugs: list[str], no_net: bool) -> list[str]:
    return (["--no-net"] if no_net else []) + slugs


def _wrapped_slugs(apps: list[tuple[str, str, bool]], selected: set[str]) -> list[str]:
    return [slug for _name, slug, wrapped in apps if wrapped and slug in selected]


def _make_empty_placeholder(icon_name: str, title: str, detail: str) -> Gtk.Widget:
    box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=6,
        halign=Gtk.Align.CENTER,
        valign=Gtk.Align.CENTER,
    )
    box.add_css_class("empty-state")
    icon = Gtk.Image.new_from_icon_name(icon_name)
    icon.set_pixel_size(32)
    box.append(icon)
    heading = Gtk.Label(label=title)
    heading.add_css_class("section-title")
    box.append(heading)
    sub = Gtk.Label(label=detail, wrap=True, justify=Gtk.Justification.CENTER)
    sub.add_css_class("subtitle")
    box.append(sub)
    return box


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Sandbox Yöneticisi")
        self.set_default_size(680, 660)
        self.set_size_request(520, 460)
        self._apps: list[tuple[str, str, bool]] = []
        self._selected: set[str] = set()
        self._visible_slugs: list[str] = []
        self._row_checks: dict[str, Gtk.CheckButton] = {}
        self._syncing_selection = False
        self._busy = False
        self._info_timer = 0
        self._build_headerbar()

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(14)
        root.set_margin_bottom(14)
        root.set_margin_start(16)
        root.set_margin_end(16)
        self.set_child(root)

        self._build_apps_section(root)
        self._build_actions_bar(root)
        self._build_info_banner(root)
        self._build_log_section(root)
        self._install_shortcuts()
        self.refresh()

    def _build_headerbar(self) -> None:
        header = Gtk.HeaderBar()
        title_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            valign=Gtk.Align.CENTER,
            spacing=0,
        )
        title_lbl = Gtk.Label(label="Sandbox Yöneticisi")
        title_lbl.add_css_class("title")
        self.subtitle_lbl = Gtk.Label(label="")
        self.subtitle_lbl.add_css_class("subtitle")
        title_box.append(title_lbl)
        title_box.append(self.subtitle_lbl)
        header.set_title_widget(title_box)

        self.spinner = Gtk.Spinner(visible=False, valign=Gtk.Align.CENTER)
        header.pack_start(self.spinner)

        self.defaults_btn = Gtk.Button(
            icon_name="preferences-other-symbolic",
            tooltip_text="Genel sandbox varsayılanları (özel ayarı olmayanlar)",
        )
        self.defaults_btn.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Genel sandbox varsayılanları"]
        )
        self.defaults_btn.connect("clicked", self.on_defaults_clicked)
        header.pack_end(self.defaults_btn)

        self.import_btn = Gtk.Button(
            icon_name="preferences-system-symbolic",
            tooltip_text="İçe aktar ve ek tarama klasörleri",
        )
        self.import_btn.update_property(
            [Gtk.AccessibleProperty.LABEL], ["İçe aktar ve klasör ayarları"]
        )
        self.import_btn.connect("clicked", self.on_import_clicked)
        header.pack_end(self.import_btn)

        self.refresh_btn = Gtk.Button(
            icon_name="view-refresh-symbolic", tooltip_text="Listeyi yenile (Ctrl+R)"
        )
        self.refresh_btn.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Listeyi yenile"]
        )
        self.refresh_btn.connect("clicked", lambda _b: self.refresh())
        header.pack_end(self.refresh_btn)

        self.set_titlebar(header)

    def _build_apps_section(self, root: Gtk.Box) -> None:
        header = Gtk.Box(spacing=8)
        heading = Gtk.Label(label="Uygulamalar", xalign=0, hexpand=True)
        heading.add_css_class("section-title")
        header.append(heading)
        hint = Gtk.Label(
            label=str(APPS_DIR),
            ellipsize=Pango.EllipsizeMode.MIDDLE,
            tooltip_text=str(APPS_DIR),
        )
        hint.add_css_class("subtitle")
        hint.set_max_width_chars(32)
        header.append(hint)
        root.append(header)

        search_row = Gtk.Box(spacing=8)
        self.search_entry = Gtk.SearchEntry(
            placeholder_text="Uygulama ara…",
            tooltip_text="Uygulama adı veya slug ile filtrele (Ctrl+F)",
            hexpand=True,
        )
        self.search_entry.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Uygulamalarda ara"]
        )
        self.search_entry.connect("search-changed", lambda _e: self._populate_apps())
        search_row.append(self.search_entry)

        self.select_all_btn = Gtk.CheckButton(
            label="Tümünü seç", valign=Gtk.Align.CENTER
        )
        self.select_all_btn.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Görünen tüm uygulamaları seç"]
        )
        self.select_all_btn.connect("toggled", self._on_select_all_toggled)
        search_row.append(self.select_all_btn)
        root.append(search_row)

        self._empty_placeholder = _make_empty_placeholder(
            "folder-symbolic",
            "Uygulama bulunamadı",
            f"Uygulamalarınızı {APPS_DIR} klasörüne ekleyip yenileyin.",
        )
        self._no_match_placeholder = _make_empty_placeholder(
            "system-search-symbolic",
            "Eşleşen uygulama yok",
            "Arama terimini değiştirin ya da temizleyin.",
        )
        self.apps_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.apps_list.add_css_class("list-card")
        self.apps_list.set_placeholder(self._empty_placeholder)
        apps_scroll = Gtk.ScrolledWindow(
            child=self.apps_list,
            vexpand=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
        )
        apps_scroll.set_min_content_height(190)
        root.append(apps_scroll)

    def _build_actions_bar(self, root: Gtk.Box) -> None:
        self.no_net = Gtk.CheckButton(
            label="Kurulumda ağ erişimini kapat",
            tooltip_text=(
                "Yeni ve yeniden üretilen sarmalayıcılara --net=none "
                "varsayılanını yazar; uygulama başına kayıtlı ayarlar bunu "
                "geçersiz kılabilir"
            ),
        )
        root.append(self.no_net)

        buttons = Gtk.Box(spacing=8)
        self.install_btn = Gtk.Button(label=INSTALL_BUTTON_LABEL)
        self.install_btn.add_css_class("suggested-action")
        self.install_btn.connect("clicked", self.on_install)
        buttons.append(self.install_btn)

        spacer = Gtk.Box(hexpand=True)
        buttons.append(spacer)

        self.remove_btn = Gtk.Button(label=REMOVE_BUTTON_LABEL)
        self.remove_btn.add_css_class("destructive-action")
        self.remove_btn.connect("clicked", self.on_remove)
        buttons.append(self.remove_btn)
        root.append(buttons)

    def _build_info_banner(self, root: Gtk.Box) -> None:
        self.info_lbl = Gtk.Label(xalign=0, wrap=True)
        self.info_lbl.add_css_class("message-banner")
        self.info_revealer = Gtk.Revealer(
            child=self.info_lbl,
            transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
            reveal_child=False,
        )
        root.append(self.info_revealer)

    def _build_log_section(self, root: Gtk.Box) -> None:
        header = Gtk.Box(spacing=8)
        log_lbl = Gtk.Label(label="İşlem günlüğü", xalign=0, hexpand=True)
        log_lbl.add_css_class("section-title")
        header.append(log_lbl)
        self.clear_log_btn = Gtk.Button(
            icon_name="edit-clear-symbolic",
            tooltip_text="Günlüğü temizle",
        )
        self.clear_log_btn.add_css_class("flat")
        self.clear_log_btn.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Günlüğü temizle"]
        )
        self.clear_log_btn.set_sensitive(False)
        self.clear_log_btn.connect("clicked", lambda _b: self.clear_log())
        header.append(self.clear_log_btn)
        root.append(header)

        self.log = Gtk.TextView(
            editable=False,
            monospace=True,
            cursor_visible=False,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            left_margin=10,
            right_margin=10,
            top_margin=8,
            bottom_margin=8,
        )
        self.log.add_css_class("log-view")
        buf = self.log.get_buffer()
        self._log_end_mark = buf.create_mark("end", buf.get_end_iter(), False)
        buf.connect(
            "changed",
            lambda b: self.clear_log_btn.set_sensitive(b.get_char_count() > 0),
        )
        log_scroll = Gtk.ScrolledWindow(child=self.log)
        log_scroll.add_css_class("log-card")
        log_scroll.set_min_content_height(130)
        root.append(log_scroll)

    def _build_app_row(self, name: str, slug: str, wrapped: bool) -> Gtk.Box:
        row = Gtk.Box(spacing=12, valign=Gtk.Align.CENTER)

        check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
        check.update_property([Gtk.AccessibleProperty.LABEL], [f"{name} seç"])
        check.connect("toggled", self._on_app_toggled, slug)
        self._row_checks[slug] = check
        row.append(check)

        text_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True
        )
        name_lbl = Gtk.Label(
            label=name,
            xalign=0,
            ellipsize=Pango.EllipsizeMode.MIDDLE,
            tooltip_text=name,
        )
        name_lbl.add_css_class("app-name")
        slug_lbl = Gtk.Label(label=slug, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        slug_lbl.add_css_class("subtitle")
        text_box.append(name_lbl)
        text_box.append(slug_lbl)
        row.append(text_box)

        badge_text = (
            f"Sandbox: {PROFILE_LABELS[detect_profile(load_config(slug).flags)]}"
            if wrapped
            else "Sarmalanmamış"
        )
        badge = Gtk.Label(label=badge_text)
        badge.add_css_class("pill-badge")
        badge.add_css_class("pill-ok" if wrapped else "pill-off")
        badge.set_valign(Gtk.Align.CENTER)
        row.append(badge)

        settings = Gtk.Button(label="Ayarlar…", valign=Gtk.Align.CENTER)
        settings.add_css_class("flat")
        settings.set_tooltip_text(f"{name} için sandbox ayarları")
        settings.update_property([Gtk.AccessibleProperty.LABEL], [f"{name} ayarları"])
        settings.connect("clicked", self.on_settings, name, slug)
        row.append(settings)
        return row

    def refresh(self):
        self._apps = list_apps()
        if not self._apps and self.search_entry.get_text():
            self.search_entry.set_text("")
        self._populate_apps()

    def _populate_apps(self):
        query = _fold(self.search_entry.get_text().strip())
        self._selected.intersection_update(slug for _n, slug, _w in self._apps)
        self._row_checks.clear()
        self.apps_list.remove_all()
        visible = [
            app
            for app in self._apps
            if not query or query in _fold(app[0]) or query in _fold(app[1])
        ]
        self._visible_slugs = [slug for _name, slug, _wrapped in visible]
        placeholder = (
            self._no_match_placeholder
            if self._apps and not visible
            else self._empty_placeholder
        )
        self.apps_list.set_placeholder(placeholder)
        for name, slug, wrapped in visible:
            self.apps_list.append(self._build_app_row(name, slug, wrapped))
        self._sync_row_checks()

        total = len(self._apps)
        done = self._wrapped_count()
        if total == 0:
            summary = "Uygulama bulunamadı"
        else:
            summary = f"{done}/{total} sarmalanmış"
            if query:
                summary += f" · {len(visible)} eşleşme"
        self.subtitle_lbl.set_text(summary)
        self.set_title(f"Sandbox Yöneticisi — {summary}")
        self._update_sensitivity()

    def _wrapped_count(self) -> int:
        return sum(1 for _n, _s, wrapped in self._apps if wrapped)

    def _selected_wrapped_slugs(self) -> list[str]:
        return _wrapped_slugs(self._apps, self._selected)

    def _on_app_toggled(self, button: Gtk.CheckButton, slug: str) -> None:
        if self._syncing_selection:
            return
        if button.get_active():
            self._selected.add(slug)
        else:
            self._selected.discard(slug)
        self._update_sensitivity()

    def _on_select_all_toggled(self, button: Gtk.CheckButton) -> None:
        if self._syncing_selection:
            return
        visible = set(self._visible_slugs)
        if button.get_active():
            self._selected.update(visible)
        else:
            self._selected.difference_update(visible)
        self._sync_row_checks()
        self._update_sensitivity()

    def _sync_row_checks(self) -> None:
        self._syncing_selection = True
        try:
            for slug, check in self._row_checks.items():
                check.set_active(slug in self._selected)
        finally:
            self._syncing_selection = False

    def _update_select_all_state(self) -> None:
        visible = self._visible_slugs
        selected = sum(1 for slug in visible if slug in self._selected)
        self._syncing_selection = True
        try:
            if visible and selected == len(visible):
                self.select_all_btn.set_inconsistent(False)
                self.select_all_btn.set_active(True)
            elif selected:
                self.select_all_btn.set_active(False)
                self.select_all_btn.set_inconsistent(True)
            else:
                self.select_all_btn.set_inconsistent(False)
                self.select_all_btn.set_active(False)
        finally:
            self._syncing_selection = False

    @staticmethod
    def _action_tip(count: int, idle: bool, empty: str, ready: str) -> str:
        if count == 0:
            return empty
        if not idle:
            return "İşlem sürüyor…"
        return ready

    def _update_sensitivity(self):
        idle = not self._busy
        has_apps = bool(self._apps)
        selected = len(self._selected)
        selected_wrapped = len(self._selected_wrapped_slugs())

        self.install_btn.set_label(
            INSTALL_BUTTON_LABEL + (f" ({selected})" if selected else "")
        )
        self.install_btn.set_sensitive(idle and selected > 0)
        self.install_btn.set_tooltip_text(
            self._action_tip(
                selected,
                idle,
                "Önce listeden uygulama seçin",
                "Seçilen uygulamaların sarmalayıcılarını kurar veya günceller",
            )
        )

        self.remove_btn.set_label(
            REMOVE_BUTTON_LABEL + (f" ({selected_wrapped})" if selected_wrapped else "")
        )
        self.remove_btn.set_sensitive(idle and selected_wrapped > 0)
        self.remove_btn.set_tooltip_text(
            self._action_tip(
                selected_wrapped,
                idle,
                "Seçilenler arasında kaldırılacak sarmalayıcı yok",
                "Seçilen uygulamaların sarmalayıcılarını kaldırır",
            )
        )

        self.refresh_btn.set_sensitive(idle)
        self.import_btn.set_sensitive(idle)
        self.defaults_btn.set_sensitive(idle)
        self.no_net.set_sensitive(idle)
        self.search_entry.set_sensitive(idle and has_apps)
        self.select_all_btn.set_sensitive(idle and bool(self._visible_slugs))
        self.select_all_btn.set_tooltip_text(
            self._action_tip(
                len(self._visible_slugs),
                idle,
                "Seçilecek uygulama yok",
                "Aramayla görünen tüm uygulamaları seçer",
            )
        )
        self.apps_list.set_sensitive(idle)
        self._update_select_all_state()

    def _install_shortcuts(self):
        controller = Gtk.ShortcutController()
        controller.set_scope(Gtk.ShortcutScope.GLOBAL)
        for accel, callback in (
            ("<Control>r", self._on_refresh_shortcut),
            ("<Control>f", self._on_search_shortcut),
        ):
            trigger = Gtk.ShortcutTrigger.parse_string(accel)
            action = Gtk.CallbackAction.new(callback)
            controller.add_shortcut(Gtk.Shortcut.new(trigger, action))
        self.add_controller(controller)

    def _on_refresh_shortcut(self, _widget, _args):
        if not self._busy:
            self.refresh()
        return True

    def _on_search_shortcut(self, _widget, _args):
        if self.search_entry.get_sensitive():
            self.search_entry.grab_focus()
        return True

    def show_message(self, text: str, error: bool = False):
        if self._info_timer:
            GLib.source_remove(self._info_timer)
            self._info_timer = 0
        self.info_lbl.set_text(text)
        self.info_lbl.remove_css_class("message-success")
        self.info_lbl.remove_css_class("message-error")
        self.info_lbl.add_css_class("message-error" if error else "message-success")
        self.info_revealer.set_reveal_child(True)
        # Başarı mesajı kendiliğinden kaybolur; hatalar okunana kadar kalır.
        if not error:
            self._info_timer = GLib.timeout_add_seconds(5, self._hide_message)

    def _hide_message(self):
        self.info_revealer.set_reveal_child(False)
        self._info_timer = 0
        return GLib.SOURCE_REMOVE

    def on_import_clicked(self, _button):
        self.import_dialog = ImportDialog(self, self.import_files, self.refresh)
        self.import_dialog.present()

    def on_defaults_clicked(self, _button):
        def saved(_slug):
            self.show_message("Genel sandbox varsayılanları kaydedildi.")
            self.refresh()

        SettingsDialog(self, "Genel", None, saved, defaults=True).present()

    def import_files(self, paths: list[str]) -> None:
        self.run_script(_import_args(paths))

    def on_settings(self, _button, name: str, slug: str):
        def saved(_slug):
            self.append_log(
                f"{name}: ayarlar kaydedildi (sonraki başlatmada geçerli)\n"
            )
            self.show_message(f"{name}: ayarlar kaydedildi.")

        SettingsDialog(self, name, slug, saved).present()

    def append_log(self, text: str):
        buf = self.log.get_buffer()
        end_iter = buf.get_end_iter()
        buf.insert(end_iter, text)
        buf.move_mark(self._log_end_mark, buf.get_end_iter())
        self.log.scroll_to_mark(self._log_end_mark, 0.0, False, 0.0, 0.0)

    def clear_log(self):
        buf = self.log.get_buffer()
        buf.set_text("")
        buf.move_mark(self._log_end_mark, buf.get_end_iter())

    def _clear_selection(self) -> None:
        self._selected.clear()
        self._sync_row_checks()

    def set_busy(self, busy: bool):
        self._busy = busy
        self._update_sensitivity()
        self.spinner.set_visible(busy)
        if busy:
            self.spinner.start()
        else:
            self.spinner.stop()

    def run_script(self, args: list[str]):
        self.set_busy(True)
        self.append_log(f"$ fjwrap {' '.join(args)}\n")

        def worker():
            try:
                proc = subprocess.Popen(
                    [sys.executable, str(SCRIPT), *args],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                )
                for line in proc.stdout or ():
                    GLib.idle_add(self.append_log, line)
                code = proc.wait()
                GLib.idle_add(self.append_log, f"Bitti (çıkış kodu {code})\n\n")
                if code == 0:
                    GLib.idle_add(self._clear_selection)
                    GLib.idle_add(self.show_message, "İşlem tamamlandı.")
                else:
                    GLib.idle_add(
                        self.show_message,
                        f"İşlem başarısız oldu (çıkış kodu {code}). "
                        "Ayrıntılar günlükte.",
                        True,
                    )
            except OSError as err:
                GLib.idle_add(self.append_log, f"Hata: {err}\n\n")
                GLib.idle_add(self.show_message, f"Komut çalıştırılamadı: {err}", True)
            finally:
                GLib.idle_add(self.refresh)
                GLib.idle_add(self.set_busy, False)

        threading.Thread(target=worker, daemon=True).start()

    def on_install(self, _button):
        slugs = sorted(self._selected)
        if not slugs:
            return
        self.run_script(_install_args(slugs, self.no_net.get_active()))

    def on_remove(self, _button):
        slugs = sorted(self._selected_wrapped_slugs())
        if not slugs:
            return
        dialog = Gtk.AlertDialog(
            message=f"Seçilen {len(slugs)} sarmalayıcı kaldırılsın mı?",
            detail="Kısayollar doğrudan kaynak dosyaya döner. Sandbox verisi korunur.",
            buttons=["İptal", "Kaldır"],
            cancel_button=0,
            default_button=0,
        )

        def on_done(dlg, result):
            try:
                choice = dlg.choose_finish(result)
            except GLib.Error:
                return
            if choice == 1:
                self.run_script(["--remove", *slugs])

        dialog.choose(self, None, on_done)


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="local.aristo.fjwrap-gui")

    def do_startup(self):
        Gtk.Application.do_startup(self)
        _install_css()

    def do_activate(self):
        # Aynı pencereyi yeniden kullan; kapanmış pencereler listeden düşer.
        windows = self.get_windows()
        window = windows[0] if windows else Window(self)
        window.present()


def main() -> int:
    return App().run()


if __name__ == "__main__":
    raise SystemExit(main())
