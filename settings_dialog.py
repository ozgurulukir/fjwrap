"""Uygulama başına firejail ayarları penceresi (GTK4)."""

from dataclasses import dataclass
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from sandbox_config import (  # noqa: E402
    FLAGS,
    PROFILE_CUSTOM,
    PROFILE_LABELS,
    PROFILE_STANDARD,
    PROFILE_STRICT,
    AppConfig,
    detect_profile,
    flags_for_profile,
    is_valid_path,
    load_config,
    load_defaults,
    save_config,
    save_defaults,
)

PROFILE_ORDER = [PROFILE_STANDARD, PROFILE_STRICT, PROFILE_CUSTOM]

FLAG_DESCRIPTIONS: dict[str, str] = {
    "net": "Uygulamanın internete ve yerel ağa erişmesine izin verir.",
    "sound": "Ses aygıtlarına erişmesine izin verir.",
    "gpu": "3B / GPU hızlandırmasını kullanmasına izin verir.",
    "devices": "Aygıt dosyalarına (/dev) erişmesine izin verir.",
    "caps_drop": "Linux yeteneklerini (capabilities) kaldırarak izinleri daraltır.",
    "seccomp": "Sistem çağrılarını süzerek saldırı yüzeyini daraltır.",
}


@dataclass(frozen=True)
class PathClassification:
    rw_paths: list[str]
    ro_paths: list[str]
    invalid: list[str]
    duplicates: list[str]
    error: str | None = None


def _classify_paths(rows: list[tuple[str, bool]]) -> PathClassification:
    """Yol satırlarını okunur/salt okunur, geçersiz ve yineler olarak ayırır."""
    rw_paths: list[str] = []
    ro_paths: list[str] = []
    invalid: list[str] = []
    duplicates: list[str] = []
    seen: set[str] = set()
    for path, read_only in rows:
        if not is_valid_path(path):
            invalid.append(path)
            continue
        if path in seen:
            duplicates.append(path)
            continue
        seen.add(path)
        (ro_paths if read_only else rw_paths).append(path)
    if invalid:
        return PathClassification(
            [],
            [],
            invalid,
            duplicates,
            (
                f"Geçersiz yol: {invalid[0]}. Mutlak, '..' içermeyen ve "
                "ev dizini veya sandbox'ın kendi klasörleri olmayan bir yol "
                "seçin ya da satırı kaldırın."
            ),
        )
    if duplicates:
        return PathClassification(
            [],
            [],
            invalid,
            duplicates,
            (
                f"Aynı yol birden fazla kez listelenmiş: {duplicates[0]}. "
                "Fazla satırı kaldırın."
            ),
        )
    return PathClassification(rw_paths, ro_paths, invalid, duplicates)


def _make_paths_placeholder() -> Gtk.Widget:
    box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=4,
        halign=Gtk.Align.CENTER,
        valign=Gtk.Align.CENTER,
    )
    box.add_css_class("empty-state")
    icon = Gtk.Image.new_from_icon_name("folder-open-symbolic")
    icon.set_pixel_size(28)
    box.append(icon)
    title = Gtk.Label(label="Ek yol eklenmedi")
    title.add_css_class("section-title")
    box.append(title)
    detail = Gtk.Label(
        label="Klasör veya dosya ekleyerek sandbox dışından erişim açabilirsiniz.",
        wrap=True,
        justify=Gtk.Justification.CENTER,
    )
    detail.add_css_class("subtitle")
    box.append(detail)
    return box


class SettingsDialog(Gtk.Window):
    def __init__(
        self,
        parent: Gtk.Window,
        app_name: str,
        slug: str | None,
        on_saved,
        defaults: bool = False,
    ):
        cfg = load_defaults() if defaults else load_config(slug)
        title = "Sandbox Varsayılanları" if defaults else f"Ayarlar — {app_name}"
        super().__init__(title=title, transient_for=parent, modal=True)
        self.set_default_size(580, 700)
        self.set_size_request(440, 460)
        self.defaults = defaults
        self.slug = slug
        self.on_saved = on_saved
        self._applying_profile = False

        self._build_headerbar(app_name)
        self._install_keyboard_shortcuts()

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(14)
        root.set_margin_bottom(14)
        root.set_margin_start(16)
        root.set_margin_end(16)
        self.set_child(root)

        self._build_flags_section(root, cfg)
        self._build_paths_section(root, cfg)
        self._build_footer(root)

    def _build_headerbar(self, app_name: str) -> None:
        header = Gtk.HeaderBar()
        title_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            valign=Gtk.Align.CENTER,
            spacing=0,
        )
        title_lbl = Gtk.Label(label="Ayarlar")
        title_lbl.add_css_class("title")
        subtitle = (
            "Kendi ayarı olmayan uygulamalar için genel ayarlar"
            if self.defaults
            else app_name
        )
        sub_lbl = Gtk.Label(label=subtitle, ellipsize=Pango.EllipsizeMode.MIDDLE)
        sub_lbl.add_css_class("subtitle")
        title_box.append(title_lbl)
        title_box.append(sub_lbl)
        header.set_title_widget(title_box)
        self.set_titlebar(header)

    def _install_keyboard_shortcuts(self) -> None:
        key_ctrl = Gtk.EventControllerKey()

        def on_key_pressed(_ctrl, keyval, _keycode, state):
            if keyval == Gdk.KEY_Escape:
                self.close()
                return True
            if keyval == Gdk.KEY_s and state & Gdk.ModifierType.CONTROL_MASK:
                self.on_save(None)
                return True
            return False

        key_ctrl.connect("key-pressed", on_key_pressed)
        self.add_controller(key_ctrl)

    def _build_flags_section(self, root: Gtk.Box, cfg: AppConfig) -> None:
        heading = Gtk.Label(label="İzinler ve güvenlik", xalign=0)
        heading.add_css_class("section-title")
        root.append(heading)

        flags_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        flags_list.add_css_class("list-card")

        profile_row = Gtk.Box(spacing=12, valign=Gtk.Align.CENTER)
        profile_lbl = Gtk.Label(label="Profil", xalign=0, hexpand=True)
        profile_lbl.set_tooltip_text(
            "Standart/Sıkı preset'i seçer; switch'leri elle değiştirince Özel olur."
        )
        self.profile_dropdown = Gtk.DropDown.new_from_model(
            Gtk.StringList.new([PROFILE_LABELS[p] for p in PROFILE_ORDER])
        )
        self.profile_dropdown.set_selected(
            PROFILE_ORDER.index(detect_profile(cfg.flags))
        )
        self.profile_dropdown.connect("notify::selected", self.on_profile_selected)
        profile_row.append(profile_lbl)
        profile_row.append(self.profile_dropdown)
        flags_list.append(profile_row)

        self.switches: dict[str, Gtk.Switch] = {}
        for key, (label, _default) in FLAGS.items():
            row = Gtk.Box(spacing=12, valign=Gtk.Align.CENTER)
            text_box = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True
            )
            lbl = Gtk.Label(label=label, xalign=0, wrap=True)
            text_box.append(lbl)
            description = FLAG_DESCRIPTIONS.get(key)
            if description:
                detail = Gtk.Label(label=description, xalign=0, wrap=True)
                detail.add_css_class("subtitle")
                text_box.append(detail)
            switch = Gtk.Switch(active=cfg.flags[key], valign=Gtk.Align.CENTER)
            switch.update_property([Gtk.AccessibleProperty.LABEL], [label])
            switch.connect("notify::active", self.on_switch_toggled)
            self.switches[key] = switch
            row.append(text_box)
            row.append(switch)
            flags_list.append(row)
        root.append(flags_list)

    def current_flags(self) -> dict[str, bool]:
        return {key: sw.get_active() for key, sw in self.switches.items()}

    def _set_profile_selection(self, profile: str) -> None:
        self._applying_profile = True
        try:
            self.profile_dropdown.set_selected(PROFILE_ORDER.index(profile))
        finally:
            self._applying_profile = False

    def on_profile_selected(self, _dropdown, _pspec) -> None:
        if self._applying_profile:
            return
        index = self.profile_dropdown.get_selected()
        if index >= len(PROFILE_ORDER):
            return
        profile = PROFILE_ORDER[index]
        if profile == PROFILE_CUSTOM:
            return
        self._applying_profile = True
        try:
            flags = flags_for_profile(profile)
            for key, sw in self.switches.items():
                sw.set_active(flags[key])
        finally:
            self._applying_profile = False

    def on_switch_toggled(self, _switch) -> None:
        if self._applying_profile:
            return
        self._set_profile_selection(detect_profile(self.current_flags()))

    def _build_paths_section(self, root: Gtk.Box, cfg: AppConfig) -> None:
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        title_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True
        )
        heading = Gtk.Label(label="Ek yollar", xalign=0)
        heading.add_css_class("section-title")
        hint = Gtk.Label(
            label="Sandbox klasörüne ilaveten erişime açılır",
            xalign=0,
            use_markup=False,
        )
        hint.add_css_class("subtitle")
        title_box.append(heading)
        title_box.append(hint)
        header.append(title_box)

        path_actions = Gtk.Box(spacing=8)
        for label, pick_folder, tooltip in (
            ("Klasör ekle…", True, "Erişime açılacak klasör seç"),
            ("Dosya ekle…", False, "Erişime açılacak dosya seç"),
        ):
            btn = Gtk.Button(label=label, tooltip_text=tooltip)
            btn.set_hexpand(True)
            btn.connect("clicked", self.on_add, pick_folder)
            path_actions.append(btn)
        header.append(path_actions)
        root.append(header)

        self.paths = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.paths.add_css_class("list-card")
        self.paths.set_placeholder(_make_paths_placeholder())
        paths_scroll = Gtk.ScrolledWindow(
            child=self.paths,
            vexpand=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
        )
        paths_scroll.set_min_content_height(130)
        root.append(paths_scroll)

        for path in cfg.rw_paths:
            self.add_path_row(path, read_only=False)
        for path in cfg.ro_paths:
            self.add_path_row(path, read_only=True)

    def _build_footer(self, root: Gtk.Box) -> None:
        hint_text = (
            "Değişiklikler, kendi ayarı olmayan uygulamaların bir sonraki "
            "açılışında geçerli olur."
            if self.defaults
            else "Değişiklikler uygulamanın bir sonraki açılışında geçerli olur."
        )
        hint = Gtk.Label(
            label=hint_text,
            xalign=0,
            wrap=True,
        )
        hint.add_css_class("subtitle")
        root.append(hint)

        self.status = Gtk.Label(xalign=0, wrap=True, visible=False)
        self.status.add_css_class("error-banner")
        root.append(self.status)

        actions = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        cancel = Gtk.Button(label="İptal")
        cancel.connect("clicked", lambda _b: self.close())
        save = Gtk.Button(label="Kaydet", tooltip_text="Değişiklikleri kaydet (Ctrl+S)")
        save.add_css_class("suggested-action")
        save.connect("clicked", self.on_save)
        actions.append(cancel)
        actions.append(save)
        root.append(actions)
        self.set_default_widget(save)

    def _show_error(self, message: str) -> None:
        self.status.set_text(message)
        self.status.set_visible(bool(message))

    def add_path_row(self, path: str, read_only: bool):
        row = Gtk.Box(spacing=10, valign=Gtk.Align.CENTER)
        row.path = path
        try:
            is_dir = Path(path).is_dir()
            exists = Path(path).exists()
        except OSError:
            is_dir = exists = False
        if not exists:
            icon_name = "dialog-warning-symbolic"
        else:
            icon_name = "folder-symbolic" if is_dir else "text-x-generic-symbolic"
        icon = Gtk.Image.new_from_icon_name(icon_name)
        icon.set_pixel_size(16)
        icon.add_css_class("status-off")
        row.append(icon)

        row.path_lbl = Gtk.Label(
            label=path,
            xalign=0,
            hexpand=True,
            ellipsize=Pango.EllipsizeMode.MIDDLE,
            tooltip_text=path if exists else f"{path} (şu anda mevcut değil)",
        )
        if not exists:
            row.path_lbl.add_css_class("missing-path")
        row.append(row.path_lbl)
        if not exists:
            missing = Gtk.Label(
                label="mevcut değil",
                tooltip_text="Yol şu anda mevcut değil; çalıştırma sırasında atlanır",
            )
            missing.add_css_class("subtitle")
            row.append(missing)
        row.ro_check = Gtk.CheckButton(
            label="Salt okunur",
            active=read_only,
            tooltip_text="Yolu salt okunur olarak bağla",
        )
        row.ro_check.update_property(
            [Gtk.AccessibleProperty.LABEL], [f"{path} salt okunur"]
        )
        row.append(row.ro_check)
        remove = Gtk.Button(
            icon_name="user-trash-symbolic",
            tooltip_text="Yolu kaldır",
            valign=Gtk.Align.CENTER,
        )
        remove.add_css_class("flat")
        remove.update_property(
            [Gtk.AccessibleProperty.LABEL], [f"{path} yolunu kaldır"]
        )
        remove.connect("clicked", lambda _b: self.remove_path(row))
        row.append(remove)
        self.paths.append(row)

    def remove_path(self, row: Gtk.Box):
        self.paths.remove(row.get_parent())
        if self.status.get_visible() and row.path in self.status.get_text():
            self._show_error("")

    def existing_paths(self) -> list[Gtk.Box]:
        rows, child = [], self.paths.get_first_child()
        while child:
            if isinstance(child, Gtk.ListBoxRow):
                rows.append(child.get_child())
            child = child.get_next_sibling()
        return rows

    def on_add(self, _button, pick_folder: bool):
        dialog = Gtk.FileDialog(title="Erişime açılacak yolu seçin")

        def done(dlg, result):
            try:
                gfile = (
                    dlg.select_folder_finish(result)
                    if pick_folder
                    else dlg.open_finish(result)
                )
            except GLib.Error:
                return
            path = gfile.get_path()
            if not path:
                return
            if path in {r.path for r in self.existing_paths()}:
                self._show_error(f"Bu yol zaten listede: {path}")
                return
            self.add_path_row(path, read_only=False)
            self._show_error("")

        (dialog.select_folder if pick_folder else dialog.open)(self, None, done)

    def on_save(self, _button):
        self._show_error("")
        rows = self.existing_paths()
        result = _classify_paths(
            [(row.path, row.ro_check.get_active()) for row in rows]
        )
        bad_paths = set(result.invalid) | set(result.duplicates)
        for row in rows:
            if row.path in bad_paths:
                row.path_lbl.add_css_class("invalid-path")
            else:
                row.path_lbl.remove_css_class("invalid-path")
        if result.error:
            self._show_error(result.error)
            return
        cfg = AppConfig()
        cfg.flags = self.current_flags()
        cfg.rw_paths = result.rw_paths
        cfg.ro_paths = result.ro_paths
        try:
            if self.defaults:
                save_defaults(cfg)
            else:
                save_config(self.slug, cfg)
        except (OSError, ValueError) as err:
            self._show_error(f"Kaydedilemedi: {err}")
            return
        if self.on_saved is not None:
            self.on_saved(self.slug)
        self.close()
