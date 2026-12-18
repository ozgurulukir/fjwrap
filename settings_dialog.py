"""Uygulama başına firejail ayarları penceresi (GTK4)."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from sandbox_config import FLAGS, AppConfig, is_valid_path, load_config, save_config  # noqa: E402


class SettingsDialog(Gtk.Window):
    def __init__(self, parent: Gtk.Window, app_name: str, slug: str, on_saved):
        super().__init__(
            title=f"Ayarlar — {app_name}", transient_for=parent, modal=True
        )
        self.set_default_size(520, 560)
        self.slug = slug
        self.on_saved = on_saved
        cfg = load_config(slug)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(12)
        self.set_child(box)

        self.switches: dict[str, Gtk.Switch] = {}
        for key, (label, _default) in FLAGS.items():
            row = Gtk.Box(spacing=8)
            row.append(Gtk.Label(label=label, xalign=0, hexpand=True))
            switch = Gtk.Switch(active=cfg.flags[key], valign=Gtk.Align.CENTER)
            self.switches[key] = switch
            row.append(switch)
            box.append(row)

        box.append(Gtk.Separator())
        box.append(
            Gtk.Label(
                label="Ek yollar (sandbox klasörüne ilaveten erişime açılır)",
                xalign=0,
                use_markup=False,
            )
        )
        self.paths = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        box.append(Gtk.ScrolledWindow(child=self.paths, vexpand=True))
        for path in cfg.rw_paths:
            self.add_path_row(path, read_only=False)
        for path in cfg.ro_paths:
            self.add_path_row(path, read_only=True)

        add_row = Gtk.Box(spacing=8)
        for label, pick_folder in (("Klasör ekle…", True), ("Dosya ekle…", False)):
            btn = Gtk.Button(label=label)
            btn.connect("clicked", self.on_add, pick_folder)
            add_row.append(btn)
        box.append(add_row)

        self.status = Gtk.Label(xalign=0, wrap=True)
        box.append(self.status)

        actions = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        cancel = Gtk.Button(label="İptal")
        cancel.connect("clicked", lambda _b: self.close())
        save = Gtk.Button(label="Kaydet")
        save.add_css_class("suggested-action")
        save.connect("clicked", self.on_save)
        actions.append(cancel)
        actions.append(save)
        box.append(actions)

    def add_path_row(self, path: str, read_only: bool):
        row = Gtk.Box(spacing=8)
        row.path = path
        row.append(Gtk.Label(label=path, xalign=0, hexpand=True, ellipsize=3))
        row.ro_check = Gtk.CheckButton(label="salt okunur", active=read_only)
        row.append(row.ro_check)
        remove = Gtk.Button(icon_name="user-trash-symbolic")
        remove.connect("clicked", lambda _b: self.paths.remove(row.get_parent()))
        row.append(remove)
        self.paths.append(row)

    def existing_paths(self) -> list[Gtk.Box]:
        rows, child = [], self.paths.get_first_child()
        while child:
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
            if path and path not in {r.path for r in self.existing_paths()}:
                self.add_path_row(path, read_only=False)

        (dialog.select_folder if pick_folder else dialog.open)(self, None, done)

    def on_save(self, _button):
        cfg = AppConfig()
        cfg.flags = {key: sw.get_active() for key, sw in self.switches.items()}
        for row in self.existing_paths():
            if not is_valid_path(row.path):
                self.status.set_text(
                    f"Geçersiz yol: {row.path}. Mutlak ve '..' içermeyen bir yol seçin."
                )
                return
            (cfg.ro_paths if row.ro_check.get_active() else cfg.rw_paths).append(
                row.path
            )
        try:
            save_config(self.slug, cfg)
        except (OSError, ValueError) as err:
            self.status.set_text(f"Kaydedilemedi: {err}")
            return
        self.on_saved(self.slug)
        self.close()
