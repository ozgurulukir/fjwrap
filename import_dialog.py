"""Uygulama dosyası içe aktarma ve ek tarama klasörü penceresi."""

from collections.abc import Callable
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from sandbox_config import (  # noqa: E402
    APPS_DIR,
    canonical_path,
    is_valid_folder_path,
    load_extra_dirs,
    save_extra_dirs,
)


def _add_folder_error(path: Path, folders: list[Path], apps_dir: Path) -> str | None:
    """Yeni ek klasör için hata mesajı; geçerliyse None döndürür."""
    if not is_valid_folder_path(str(path)):
        return "Geçersiz klasör yolu seçildi."
    if canonical_path(path) == canonical_path(apps_dir) or path in folders:
        return "Bu klasör zaten listede."
    if not path.is_dir():
        return "Seçilen yol bir klasör değil."
    return None


class ImportDialog(Gtk.Window):
    def __init__(
        self,
        parent: Gtk.Window,
        on_import: Callable[[list[str]], None],
        on_folders_changed: Callable[[], None],
    ):
        super().__init__(
            title="İçe aktarma ve klasörler",
            transient_for=parent,
            modal=True,
        )
        self.set_default_size(600, 560)
        self.set_size_request(440, 400)
        self.on_import = on_import
        self.on_folders_changed = on_folders_changed
        self._files: list[Path] = []
        self._folders = load_extra_dirs()
        self._build_headerbar()

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(14)
        root.set_margin_bottom(14)
        root.set_margin_start(16)
        root.set_margin_end(16)
        self.set_child(root)
        self._build_file_section(root)
        self._build_folder_section(root)
        self._build_footer(root)
        self._install_keyboard_shortcuts()

    def _build_headerbar(self) -> None:
        header = Gtk.HeaderBar()
        title_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            valign=Gtk.Align.CENTER,
            spacing=2,
        )
        title = Gtk.Label(label="İçe aktarma ve klasörler")
        title.add_css_class("title")
        subtitle = Gtk.Label(label="Uygulama dosyaları ve ek tarama klasörleri")
        subtitle.add_css_class("subtitle")
        title_box.append(title)
        title_box.append(subtitle)
        header.set_title_widget(title_box)
        self.set_titlebar(header)

    def _build_file_section(self, root: Gtk.Box) -> None:
        heading = Gtk.Label(label="AppImage ve çalıştırılabilir dosyalar", xalign=0)
        heading.add_css_class("section-title")
        root.append(heading)
        hint = Gtk.Label(
            label=(
                f"Seçilen AppImage veya çalıştırılabilir dosyalar {APPS_DIR} "
                "altına kopyalanır; mevcut dosyalar üzerine yazılmaz."
            ),
            xalign=0,
            wrap=True,
        )
        hint.add_css_class("subtitle")
        root.append(hint)

        row = Gtk.Box(spacing=8)
        choose = Gtk.Button(label="Uygulama seç…")
        choose.set_tooltip_text(
            "Bir veya birden fazla AppImage veya çalıştırılabilir dosya seçin"
        )
        choose.connect("clicked", self.on_choose_files)
        row.append(choose)
        self.file_label = Gtk.Label(
            label="Dosya seçilmedi",
            xalign=0,
            hexpand=True,
            ellipsize=Pango.EllipsizeMode.MIDDLE,
        )
        row.append(self.file_label)
        root.append(row)

        self.import_btn = Gtk.Button(label="İçe aktar", halign=Gtk.Align.END)
        self.import_btn.add_css_class("suggested-action")
        self.import_btn.set_sensitive(False)
        self.import_btn.set_tooltip_text(
            "Seçilen dosyaları uygulama klasörüne kopyalar"
        )
        self.import_btn.connect("clicked", self.on_import_clicked)
        root.append(self.import_btn)

    def _build_folder_section(self, root: Gtk.Box) -> None:
        heading = Gtk.Label(label="Ek tarama klasörleri", xalign=0)
        heading.add_css_class("section-title")
        root.append(heading)
        hint = Gtk.Label(
            label=(
                f"Varsayılan klasör {APPS_DIR} olarak taranır. "
                "Ek klasörler de onunla birlikte taranır."
            ),
            xalign=0,
            wrap=True,
        )
        hint.add_css_class("subtitle")
        root.append(hint)

        self.folder_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.folder_list.add_css_class("list-card")
        self.folder_list.set_placeholder(
            Gtk.Label(label="Ek tarama klasörü yok", margin_top=12, margin_bottom=12)
        )
        scroll = Gtk.ScrolledWindow(
            child=self.folder_list,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
        )
        scroll.set_min_content_height(120)
        root.append(scroll)

        add = Gtk.Button(label="Ek klasör ekle…", halign=Gtk.Align.END)
        add.connect("clicked", self.on_add_folder)
        root.append(add)
        self._rebuild_folder_rows()

    def _build_footer(self, root: Gtk.Box) -> None:
        self.status = Gtk.Label(xalign=0, wrap=True, visible=False)
        self.status.add_css_class("error-banner")
        root.append(self.status)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, halign=Gtk.Align.END)
        close = Gtk.Button(label="Kapat")
        close.connect("clicked", lambda _button: self.close())
        actions.append(close)
        root.append(actions)
        self.set_default_widget(close)

    def _install_keyboard_shortcuts(self) -> None:
        controller = Gtk.EventControllerKey()

        def on_key_pressed(_controller, keyval, _keycode, _state):
            if keyval == Gdk.KEY_Escape:
                self.close()
                return True
            return False

        controller.connect("key-pressed", on_key_pressed)
        self.add_controller(controller)

    def on_choose_files(self, _button: Gtk.Button) -> None:
        dialog = Gtk.FileDialog(title="Uygulama dosyası seçin")

        def done(dlg: Gtk.FileDialog, result) -> None:
            try:
                files = dlg.open_multiple_finish(result)
            except GLib.Error:
                return
            selected: list[Path] = []
            for index in range(files.get_n_items()):
                path = files.get_item(index).get_path()
                if path:
                    selected.append(Path(path))
            self._files = selected
            self._update_file_selection()

        dialog.open_multiple(self, None, done)

    def _update_file_selection(self) -> None:
        count = len(self._files)
        if count == 0:
            text = "Dosya seçilmedi"
            tooltip = ""
        elif count == 1:
            text = self._files[0].name
            tooltip = str(self._files[0])
        else:
            text = f"{count} dosya seçildi"
            tooltip = "\n".join(str(path) for path in self._files)
        self.file_label.set_text(text)
        self.file_label.set_tooltip_text(tooltip)
        self.import_btn.set_sensitive(count > 0)

    def on_import_clicked(self, _button: Gtk.Button) -> None:
        if not self._files:
            return
        self.on_import([str(path) for path in self._files])
        self.close()

    def _rebuild_folder_rows(self) -> None:
        self.folder_list.remove_all()
        for path in self._folders:
            self.folder_list.append(self._make_folder_row(path))

    def _make_folder_row(self, path: Path) -> Gtk.Box:
        row = Gtk.Box(spacing=10)
        try:
            exists = path.is_dir()
        except OSError:
            exists = False
        icon = Gtk.Image.new_from_icon_name(
            "folder-symbolic" if exists else "dialog-warning-symbolic"
        )
        icon.set_pixel_size(16)
        row.append(icon)
        label = Gtk.Label(
            label=str(path),
            xalign=0,
            hexpand=True,
            ellipsize=Pango.EllipsizeMode.MIDDLE,
            tooltip_text=str(path),
        )
        row.append(label)
        if not exists:
            missing = Gtk.Label(label="mevcut değil")
            missing.add_css_class("subtitle")
            row.append(missing)
        remove = Gtk.Button(
            icon_name="user-trash-symbolic",
            tooltip_text=f"{path} klasörünü kaldır",
        )
        remove.add_css_class("flat")
        remove.update_property(
            [Gtk.AccessibleProperty.LABEL], [f"{path} klasörünü kaldır"]
        )
        remove.connect("clicked", self.on_remove_folder, path)
        row.append(remove)
        return row

    def on_add_folder(self, _button: Gtk.Button) -> None:
        dialog = Gtk.FileDialog(title="Ek tarama klasörü seçin")

        def done(dlg: Gtk.FileDialog, result) -> None:
            try:
                file = dlg.select_folder_finish(result)
                value = file.get_path() if file is not None else None
                if not value:
                    return
                path = Path(value).expanduser().resolve(strict=False)
            except (GLib.Error, OSError, RuntimeError, ValueError) as err:
                if not isinstance(err, GLib.Error):
                    self._show_error(f"Klasör seçilemedi: {err}")
                return
            error = _add_folder_error(path, self._folders, APPS_DIR)
            if error:
                self._show_error(error)
                return
            self._commit_folders([*self._folders, path])

        dialog.select_folder(self, None, done)

    def on_remove_folder(self, _button: Gtk.Button, path: Path) -> None:
        self._commit_folders([folder for folder in self._folders if folder != path])

    def _commit_folders(self, folders: list[Path]) -> bool:
        try:
            save_extra_dirs(folders)
        except (OSError, ValueError) as err:
            self._show_error(f"Klasör listesi kaydedilemedi: {err}")
            return False
        self._folders = folders
        self._rebuild_folder_rows()
        self._show_error("")
        self.on_folders_changed()
        return True

    def _show_error(self, text: str) -> None:
        self.status.set_text(text)
        self.status.set_visible(bool(text))
