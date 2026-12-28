#!/usr/bin/env python3
"""Kaynak klasörlerdeki uygulamalar için firejail sarmalayıcıları üretir."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .config import (
    APPS_DIR,
    BIN_DIR,
    CONFIG_DIR,
    canonical_path,
    defaults_path,
    HOME,
    is_appimage,
    is_valid_folder_path,
    is_wrappable,
    is_wrapper,
    iter_app_files,
    load_extra_dirs,
    save_extra_dirs,
    slugify,
    strip_appimage_suffix,
)

SANDBOX_ROOT = Path(os.environ.get("SANDBOX_ROOT", HOME / ".sandboxes"))
DESKTOP_DIR = Path(os.environ.get("DESKTOP_DIR", HOME / ".local/share/applications"))
ICON_ROOT = Path(os.environ.get("ICON_ROOT", HOME / ".local/share/icons/hicolor"))

NO_NET = 0
REMOVE = 0
ACTION = ""
ACTION_VALUES: list[str] = []


def _configure_streams() -> None:
    """Geçersiz UTF-8 baytlı Linux dosya adlarını yazdırırken çökmeyi önler."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")


def usage(stream=sys.stdout) -> None:
    prog = Path(sys.argv[0]).name
    print(
        f"""Kullanım: {prog} [--no-net | --remove] [UYGULAMA ...]
       {prog} --import DOSYA [...]
       {prog} --add-folder KLASÖR [...]
       {prog} --remove-folder KLASÖR [...]

  --no-net   Üretilen sarmalayıcılar varsayılan olarak ağ erişimini kapatır
  --remove   Sarmalayıcıları siler, kısayolları kaynak dosyaya geri çevirir
             (sandbox verisi ~/.sandboxes altında korunur; UYGULAMA verilirse
             yalnızca seçilenler işlenir)
  --import   AppImage veya çalıştırılabilir dosyayı APPS_DIR altına kopyalar;
             mevcut dosyaları üzerine yazmaz. Birden fazla dosya için seçeneği
             tekrarlayın.
  --add-folder
             APPS_DIR ile birlikte taranacak ek klasör ekler.
  --remove-folder
             Ek tarama klasörünü listeden kaldırır.
  UYGULAMA   Yalnızca bu uygulamaları işle (yol, dosya adı veya slug)
  -h, --help Bu yardımı gösterir

İçe aktarma ve klasör seçenekleri normal kurulum veya kaldırma ile birlikte
kullanılamaz; yalnızca dosyaları/klasör listesini değiştirir.

Ortam değişkenleri: APPS_DIR, SANDBOX_ROOT, BIN_DIR, DESKTOP_DIR, ICON_ROOT, CONFIG_DIR
Uygulama başına firejail ayarları: {CONFIG_DIR}/<slug>.conf (fjwrap-gui ile düzenlenir)
Genel varsayılanlar (özel ayarı olmayanlar): {CONFIG_DIR}/defaults.conf
Ek tarama klasörleri: {CONFIG_DIR}/extra_folders.conf""",
        file=stream,
    )


def parse_args() -> list[str]:
    """Seçenekleri işler; kalan konumsal uygulama seçimlerini döndürür."""
    global NO_NET, REMOVE, ACTION, ACTION_VALUES
    NO_NET = 0
    REMOVE = 0
    ACTION = ""
    ACTION_VALUES = []
    selectors: list[str] = []
    args = sys.argv[1:]
    index = 0
    action_options = {
        "--import": "import",
        "--add-folder": "add-folder",
        "--remove-folder": "remove-folder",
    }
    while index < len(args):
        arg = args[index]
        action = action_options.get(arg)
        if action is not None:
            if index + 1 >= len(args) or args[index + 1].startswith("-"):
                print(f"{arg} için bir yol gerekli", file=sys.stderr)
                usage(sys.stderr)
                sys.exit(2)
            if ACTION and ACTION != action:
                print(
                    "İçe aktarma ve klasör seçenekleri birlikte kullanılamaz",
                    file=sys.stderr,
                )
                usage(sys.stderr)
                sys.exit(2)
            ACTION = action
            ACTION_VALUES.append(args[index + 1])
            index += 2
            continue
        if arg == "--no-net":
            NO_NET = 1
        elif arg == "--remove":
            REMOVE = 1
        elif arg in ("-h", "--help"):
            usage()
            sys.exit(0)
        elif arg.startswith("-"):
            print(f"Bilinmeyen seçenek: {arg}", file=sys.stderr)
            usage(sys.stderr)
            sys.exit(2)
        else:
            selectors.append(arg)
        index += 1
    if NO_NET and REMOVE:
        print("--no-net ve --remove birlikte kullanılamaz", file=sys.stderr)
        usage(sys.stderr)
        sys.exit(2)
    if ACTION and (NO_NET or REMOVE or selectors):
        print(
            "İçe aktarma/klasör seçenekleri normal kurulum seçenekleriyle "
            "birlikte kullanılamaz",
            file=sys.stderr,
        )
        usage(sys.stderr)
        sys.exit(2)
    return selectors


def check_environment() -> None:
    if ACTION == "import":
        APPS_DIR.mkdir(parents=True, exist_ok=True)
        return
    if ACTION:
        return
    if not REMOVE and shutil.which("firejail") is None:
        print(
            "firejail bulunamadı. Kurmak için: sudo apt install firejail",
            file=sys.stderr,
        )
        sys.exit(1)
    if not APPS_DIR.is_dir():
        print(f"Uygulama klasörü yok: {APPS_DIR}", file=sys.stderr)
        sys.exit(1)
    if not REMOVE:
        for directory in (SANDBOX_ROOT, BIN_DIR, DESKTOP_DIR, CONFIG_DIR):
            directory.mkdir(parents=True, exist_ok=True)


def iter_apps() -> list[Path]:
    """Varsayılan ve ek klasörlerdeki sarmalanabilir dosyaları sıralı döndürür."""

    def report(path: Path, err: OSError) -> None:
        print(f"Klasör/dosya okunamadı: {path} ({err})", file=sys.stderr)

    # Eski `sort -z` yerine deterministik bayt sırası: aynı slug'lı dosyalarda
    # seçim yerel ayardan bağımsız olsun.
    return iter_app_files(on_error=report)


def matching_selectors(app: Path, slug: str, selectors: list[str]) -> set[str]:
    """Bu uygulamayla eşleşen seçimleri döndürür."""
    matched = {
        selector for selector in selectors if selector in (slug, app.name, str(app))
    }
    unresolved = [selector for selector in selectors if selector not in matched]
    if not unresolved:
        return matched
    try:
        resolved = app.resolve()
    except (OSError, RuntimeError) as err:
        print(f"Uygulama yolu çözümlenemedi: {app} ({err})", file=sys.stderr)
        return matched
    for selector in unresolved:
        try:
            if Path(selector).expanduser().resolve() == resolved:
                matched.add(selector)
        except (OSError, RuntimeError) as err:
            print(f"Seçim çözümlenemedi: {selector} ({err})", file=sys.stderr)
    return matched


def _atomic_write(path: Path, payload: str, mode: int) -> None:
    fd, tmp = tempfile.mkstemp(prefix=f"{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as handle:
            handle.write(payload)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_wrapper(wrapper: Path, app: Path, sbox: Path, conf: Path) -> None:
    app_type = "appimage" if is_appimage(app) else "binary"
    package_root = Path(__file__).resolve().parent.parent
    content = (
        "#!/usr/bin/env python3\n"
        "import os\n"
        "import sys\n\n"
        f"TARGET_APP={str(app)!r}\n"
        f"APP_TYPE={app_type!r}\n"
        f"SANDBOX_DIR={str(sbox)!r}\n"
        f"CONF={str(conf)!r}\n"
        f"DEFAULTS={str(defaults_path())!r}\n"
        f"CONFIG_DIR={str(CONFIG_DIR)!r}\n"
        f"SANDBOX_ROOT={str(SANDBOX_ROOT)!r}\n"
        f"DEFAULT_NO_NET={NO_NET}\n"
        f"PACKAGE_ROOT={str(package_root)!r}\n\n"
        "sys.path.insert(0, PACKAGE_ROOT)\n"
        "os.environ.update({\n"
        "    'TARGET_APP': TARGET_APP,\n"
        "    'APP_TYPE': APP_TYPE,\n"
        "    'SANDBOX_DIR': SANDBOX_DIR,\n"
        "    'CONF': CONF,\n"
        "    'DEFAULTS': DEFAULTS,\n"
        "    'CONFIG_DIR': CONFIG_DIR,\n"
        "    'SANDBOX_ROOT': SANDBOX_ROOT,\n"
        "    'DEFAULT_NO_NET': str(DEFAULT_NO_NET),\n"
        "})\n\n"
        "from fjwrap.runtime import entrypoint  # noqa: E402\n\n"
        "if __name__ == '__main__':\n"
        "    raise SystemExit(entrypoint())\n"
    )
    _atomic_write(wrapper, content, 0o755)


def remove_wrapper(wrapper: Path) -> bool:
    if not wrapper.exists():
        return True
    if not is_wrapper(wrapper):
        print(
            f"Atlandı (bu scriptin ürettiği bir sarmalayıcı değil): {wrapper}",
            file=sys.stderr,
        )
        return False
    try:
        wrapper.unlink()
    except FileNotFoundError:
        return True
    print(f"Sarmalayıcı silindi: {wrapper}")
    return True


def _squashfs_offset(app: Path) -> int | None:
    try:
        header = subprocess.run(
            ["readelf", "-h", str(app)],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            env={**os.environ, "LC_ALL": "C"},
        ).stdout
    except OSError:
        return None

    def number(label: str) -> int | None:
        match = re.search(rf"{re.escape(label)}:\s*(\d+)", header)
        return int(match.group(1)) if match else None

    shoff = number("Start of section headers")
    shentsize = number("Size of section headers")
    shnum = number("Number of section headers")
    if shoff is None or shentsize is None or shnum is None:
        return None
    return shoff + shentsize * shnum


def extract_icon(app: Path, slug: str) -> str:
    """AppImage'ten ikon çıkarır; normal binary'lerde mevcut ikonu kullanır."""
    if shutil.which("unsquashfs") is None or shutil.which("readelf") is None:
        return ""
    png = ICON_ROOT / "256x256/apps" / f"{slug}.png"
    svg = ICON_ROOT / "scalable/apps" / f"{slug}.svg"
    if png.is_file() or svg.is_file():
        return slug
    if not is_appimage(app):
        return ""

    offset = _squashfs_offset(app)
    if offset is None:
        return ""

    tmp = Path(tempfile.mkdtemp())
    try:
        sq = tmp / "sq"
        try:
            subprocess.run(
                [
                    "unsquashfs",
                    "-o",
                    str(offset),
                    "-n",
                    "-f",
                    "-d",
                    str(sq),
                    str(app),
                    ".DirIcon",
                    "*.png",
                    "*.svg",
                    "usr/share/icons/hicolor/*/apps/*",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except OSError as err:
            print(f"İkon çıkarılamadı: {app} ({err})", file=sys.stderr)
            return ""

        candidates = [sq / ".DirIcon"]
        candidates += sorted(sq.glob("*.png"))
        candidates += sorted(sq.glob("*.svg"))
        hicolor = []
        for path in sq.glob("usr/share/icons/hicolor/*/apps/*"):
            try:
                hicolor.append((path.stat().st_size, path))
            except OSError:
                continue
        hicolor.sort(key=lambda item: item[0], reverse=True)
        candidates += [path for _size, path in hicolor]

        sq_resolved = sq.resolve()
        for candidate in candidates:
            try:
                resolved = candidate.resolve(strict=True)
                size = resolved.stat().st_size
            except OSError:
                continue
            try:
                resolved.relative_to(sq_resolved)
            except ValueError:
                continue
            if not resolved.is_file() or size > 5_242_880:
                continue
            try:
                with resolved.open("rb") as handle:
                    head = handle.read(512)
            except OSError:
                continue
            if head[:4] == b"\x89PNG":
                dest = ICON_ROOT / "256x256/apps" / f"{slug}.png"
            elif b"<svg" in head or b"<?xml" in head:
                dest = ICON_ROOT / "scalable/apps" / f"{slug}.svg"
            else:
                continue
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(resolved, dest)
            except OSError:
                print(f"İkon kopyalanamadı: {dest}", file=sys.stderr)
            else:
                return slug
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return ""


def _desktop_clean(value: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", value)


def _desktop_text(value: str) -> str:
    """.desktop değerine satır enjeksiyonu yapamayacak biçimde temizler."""
    return _desktop_clean(value).replace("\\", "\\\\")


def _desktop_exec_value(value: str) -> str:
    """Exec içindeki tırnaklı argüman için Desktop kaçışlarını uygular."""
    escaped: list[str] = []
    for char in _desktop_clean(value):
        if char == "\\":
            escaped.append(r"\\\\")
        elif char in ('"', "$", "`"):
            escaped.append(r"\\" + char)
        elif char == "%":
            escaped.append("%%")
        else:
            escaped.append(char)
    return "".join(escaped)


def desktop_exec_arg(path: Path) -> str:
    """Exec satırı için yolu çift tırnaklar ve alan kodu kaçışlarını uygular."""
    return f'"{_desktop_exec_value(str(path))}"'


def desktop_field_codes(exec_line: str) -> list[str]:
    """Gerçek Exec alan kodlarını döndürür; kaçışlı %% çiftlerini atlar."""
    codes: list[str] = []
    index = 0
    while index < len(exec_line):
        char = exec_line[index]
        if char == "\\":
            index += 2
            continue
        if char == "%" and index + 1 < len(exec_line):
            next_char = exec_line[index + 1]
            if next_char == "%":
                index += 2
                continue
            if next_char in "fFuUdDnNickvm":
                codes.append(exec_line[index : index + 2])
                index += 2
                continue
        index += 1
    return codes


def create_desktop_entry(slug: str, wrapper: Path, app_name: str, app: Path) -> None:
    desktop_file = DESKTOP_DIR / f"{slug}.desktop"
    if desktop_file.exists():
        return
    icon = extract_icon(app, slug)
    icon_line = f"Icon={icon}\n" if icon else ""
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={_desktop_text(app_name)}\n"
        f"Exec={desktop_exec_arg(wrapper)} %U\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        f"{icon_line}"
    )
    _atomic_write(desktop_file, content, 0o644)
    print(f"GNOME kısayolu oluşturuldu: {desktop_file}")


def exec_references_slug(line: str, slug: str) -> bool:
    """Exec satırında slug tam bir yol bileşeni olarak geçiyor mu?"""
    if not slug:
        return False
    pattern = rf"(?<=/){re.escape(slug)}(?=[\"\s]|$)"
    return re.search(pattern, line) is not None


def exec_references_path(line: str, path: Path) -> bool:
    """Exec satırının tam yolunu ham veya Desktop-kaçışlı biçimde denetler."""
    value = str(path)
    for candidate in {value, _desktop_exec_value(value)}:
        pattern = rf"(?<=[=\s\"']){re.escape(candidate)}(?=[\"\s]|$)"
        if re.search(pattern, line):
            return True
    return False


def _replace_exec(desktop_file: Path, lines: list[str], new_exec: str) -> None:
    output, replaced = [], False
    for line in lines:
        if not replaced and line.startswith("Exec="):
            output.append(new_exec)
            replaced = True
        else:
            output.append(line)
    if not replaced:
        output.append(new_exec)

    payload = "\n".join(output)
    if not payload.endswith("\n"):
        payload += "\n"

    _atomic_write(desktop_file, payload, desktop_file.stat().st_mode & 0o7777)


_ICON_THEME_DIRS = (
    ICON_ROOT,
    Path("/usr/share/icons/hicolor"),
    Path("/usr/share/pixmaps"),
)
_ICON_SIZE_DIRS = (
    "256x256/apps",
    "128x128/apps",
    "64x64/apps",
    "48x48/apps",
    "32x32/apps",
    "scalable/apps",
    "",
)


def _icon_resolves(icon_name: str) -> bool:
    """Icon adı hicolor temasında veya pixmaps'te dosya olarak var mı?"""
    if not icon_name or "/" in icon_name:
        return False
    for base in _ICON_THEME_DIRS:
        for size_dir in _ICON_SIZE_DIRS:
            for ext in (".png", ".svg", ".xpm"):
                if (base / size_dir / f"{icon_name}{ext}").is_file():
                    return True
    return False


def _ensure_icon(desktop_file: Path, icon_name: str) -> None:
    """Mevcut kısayolda Icon= satırını çıkarılan ikonla eşleştirir.

    Mevcut Icon= değeri zaten bir ikon dosyasına çözümleniyorsa dokunmaz;
    aksi halde (veya Icon= satırı yoksa) çıkarılan ikon adıyla günceller.
    """
    try:
        text = desktop_file.read_text(encoding="utf-8", errors="surrogateescape")
    except OSError:
        return
    lines = text.split("\n")
    icon_line = next((line for line in lines if line.startswith("Icon=")), "")
    if icon_line == f"Icon={icon_name}":
        return
    current = icon_line[len("Icon=") :] if icon_line else ""
    if current and _icon_resolves(current):
        return

    output, replaced = [], False
    for line in lines:
        if not replaced and line.startswith("Icon="):
            output.append(f"Icon={icon_name}")
            replaced = True
        else:
            output.append(line)
    if not replaced:
        insert_at = next(
            (i + 1 for i, line in enumerate(output) if line.startswith("Exec=")),
            len(output),
        )
        output.insert(insert_at, f"Icon={icon_name}")

    payload = "\n".join(output)
    if not payload.endswith("\n"):
        payload += "\n"
    _atomic_write(desktop_file, payload, desktop_file.stat().st_mode & 0o7777)
    print(f"GNOME kısayolu ikonu güncellendi: {desktop_file} (Icon={icon_name})")


def sync_gnome_desktop(
    slug: str,
    wrapper: Path,
    app_name: str,
    exec_cmd: str,
    app: Path,
) -> None:
    matched = False
    # AppImageKit'in oluşturduğu dosyalarda Icon= genellikle hicolor
    # temasında karşılığı olmayan bir ad gösterir; ikonu yeniden çözümle.
    # Normal binary'lerde yalnızca zaten var olan ikon kullanılır.
    icon_name = "" if REMOVE else extract_icon(app, slug)
    for desktop_file in sorted(DESKTOP_DIR.glob("*.desktop")):
        if not desktop_file.is_file():
            continue
        try:
            text = desktop_file.read_text(encoding="utf-8", errors="surrogateescape")
        except OSError as err:
            print(f"Kısayol okunamadı: {desktop_file} ({err})", file=sys.stderr)
            continue
        lines = text.split("\n")
        exec_line = next((line for line in lines if line.startswith("Exec=")), "")

        # Kısayol sahipliği yalnızca dosya adı veya tam Exec yoluyla belirlenir;
        # aynı Name= değerini paylaşan sistem kısayolları asla değiştirilmez.
        file_matches = desktop_file.stem == slug or desktop_file.stem.startswith(
            f"{slug}-"
        )
        exec_matches = (
            exec_references_path(exec_line, app)
            or exec_references_path(exec_line, wrapper)
            or (file_matches and exec_references_slug(exec_line, slug))
        )
        if exec_matches or (not exec_line and file_matches):
            matched = True
            field_codes = " ".join(desktop_field_codes(exec_line))
            new_exec = f"Exec={exec_cmd}"
            if field_codes:
                new_exec += f" {field_codes}"
            if exec_line != new_exec:
                _replace_exec(desktop_file, lines, new_exec)
                print(f"GNOME kısayolu güncellendi: {desktop_file}")
            if icon_name:
                _ensure_icon(desktop_file, icon_name)

    if not matched and not REMOVE:
        create_desktop_entry(slug, wrapper, app_name, app)


def update_desktop_database() -> None:
    if shutil.which("update-desktop-database"):
        subprocess.run(
            ["update-desktop-database", str(DESKTOP_DIR)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def _action_path(value: str) -> Path:
    expanded = os.path.expanduser(value)
    if not is_valid_folder_path(expanded):
        raise ValueError(f"Geçersiz mutlak yol: {value}")
    try:
        return Path(expanded).resolve(strict=False)
    except (OSError, RuntimeError) as err:
        raise ValueError(f"Yol çözümlenemedi: {value} ({err})") from err


def _same_file(first: Path, second: Path) -> bool:
    try:
        return first.samefile(second)
    except (OSError, ValueError):
        return False


def _copy_app(source: Path, destination: Path) -> None:
    created = False
    try:
        with source.open("rb") as src:
            with destination.open("xb") as dst:
                created = True
                shutil.copyfileobj(src, dst)
        shutil.copystat(source, destination)
        destination.chmod(destination.stat().st_mode | 0o111)
    except BaseException:
        if created:
            try:
                destination.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def import_apps(values: list[str]) -> int:
    imported = 0
    skipped = 0
    failed = False
    for value in values:
        try:
            source = _action_path(value)
        except ValueError as err:
            print(err, file=sys.stderr)
            failed = True
            skipped += 1
            continue
        if not source.is_file() or not is_wrappable(source):
            print(
                f"Geçerli uygulama dosyası değil (AppImage veya çalıştırılabilir dosya): {source}",
                file=sys.stderr,
            )
            failed = True
            skipped += 1
            continue

        destination = APPS_DIR / source.name
        try:
            if destination.exists() or destination.is_symlink():
                if _same_file(source, destination):
                    print(f"Zaten içe aktarıldı: {destination}")
                    continue
                print(
                    f"Hedef dosya zaten var; üzerine yazılmadı: {destination}",
                    file=sys.stderr,
                )
                failed = True
                skipped += 1
                continue
            _copy_app(source, destination)
        except FileExistsError:
            print(
                f"Hedef dosya zaten var; üzerine yazılmadı: {destination}",
                file=sys.stderr,
            )
            failed = True
            skipped += 1
            continue
        except OSError as err:
            print(f"İçe aktarılamadı: {source} ({err})", file=sys.stderr)
            failed = True
            skipped += 1
            continue
        print(f"Uygulama içe aktarıldı: {destination}")
        imported += 1
    print(f"İçe aktarılan uygulama: {imported} (atlanan: {skipped})")
    return 1 if failed else 0


def add_folders(values: list[str]) -> int:
    directories = load_extra_dirs()
    added: list[Path] = []
    failed = False
    for value in values:
        try:
            path = _action_path(value)
        except ValueError as err:
            print(err, file=sys.stderr)
            failed = True
            continue
        if not path.is_dir():
            print(f"Klasör bulunamadı: {path}", file=sys.stderr)
            failed = True
            continue
        if canonical_path(path) == canonical_path(APPS_DIR) or path in directories:
            print(f"Zaten tarama klasörü: {path}")
            continue
        directories.append(path)
        added.append(path)
    if added:
        try:
            save_extra_dirs(directories)
        except (OSError, ValueError) as err:
            print(f"Klasör listesi kaydedilemedi: {err}", file=sys.stderr)
            return 1
        for path in added:
            print(f"Ek tarama klasörü eklendi: {path}")
    print(f"Ek tarama klasörü sayısı: {len(directories)}")
    return 1 if failed else 0


def remove_folders(values: list[str]) -> int:
    directories = load_extra_dirs()
    removed: list[Path] = []
    failed = False
    for value in values:
        try:
            path = _action_path(value)
        except ValueError as err:
            print(err, file=sys.stderr)
            failed = True
            continue
        remaining = [
            directory for directory in directories if canonical_path(directory) != path
        ]
        if len(remaining) == len(directories):
            print(f"Ek klasör listede değil: {path}", file=sys.stderr)
            failed = True
            continue
        directories = remaining
        removed.append(path)
    if removed:
        try:
            save_extra_dirs(directories)
        except (OSError, ValueError) as err:
            print(f"Klasör listesi kaydedilemedi: {err}", file=sys.stderr)
            return 1
        for path in removed:
            print(f"Ek tarama klasörü kaldırıldı: {path}")
    print(f"Ek tarama klasörü sayısı: {len(directories)}")
    return 1 if failed else 0


def main() -> int:
    _configure_streams()
    selectors = parse_args()
    check_environment()
    if ACTION == "import":
        return import_apps(ACTION_VALUES)
    if ACTION == "add-folder":
        return add_folders(ACTION_VALUES)
    if ACTION == "remove-folder":
        return remove_folders(ACTION_VALUES)

    found = 0
    skipped = 0
    matched_selectors: set[str] = set()
    seen: set[str] = set()

    for app in iter_apps():
        if not is_wrappable(app):
            continue
        base = app.name
        slug = slugify(base)
        if not slug:
            continue
        if slug in (".", ".."):
            print(f"Atlandı (geçersiz ad: {slug}): {app}", file=sys.stderr)
            skipped += 1
            continue
        matched = matching_selectors(app, slug, selectors)
        if selectors and not matched:
            continue
        matched_selectors.update(matched)
        if slug in seen:
            print(f"Atlandı (aynı ad: {slug}): {app}", file=sys.stderr)
            skipped += 1
            continue
        seen.add(slug)

        wrapper = BIN_DIR / slug
        sbox = SANDBOX_ROOT / slug

        if REMOVE:
            if remove_wrapper(wrapper):
                sync_gnome_desktop(slug, wrapper, "", desktop_exec_arg(app), app)
                found += 1
            else:
                skipped += 1
            continue

        try:
            app.chmod(app.stat().st_mode | 0o111)
        except OSError as err:
            print(
                f"Uyarı: çalıştırma izni verilemedi: {app} ({err})",
                file=sys.stderr,
            )
        if wrapper.exists() and not is_wrapper(wrapper):
            print(
                f"Atlandı (mevcut dosya bu scriptin sarmalayıcısı değil): {wrapper}",
                file=sys.stderr,
            )
            skipped += 1
            continue
        sbox.mkdir(parents=True, exist_ok=True)
        write_wrapper(wrapper, app, sbox, CONFIG_DIR / f"{slug}.conf")

        print(f"Sarmalayıcı hazır: {wrapper} -> {app}")
        found += 1
        sync_gnome_desktop(
            slug,
            wrapper,
            strip_appimage_suffix(base),
            desktop_exec_arg(wrapper),
            app,
        )

    unmatched = [
        selector for selector in selectors if selector not in matched_selectors
    ]
    if unmatched:
        print(
            "Seçimle eşleşen uygulama bulunamadı: " + " ".join(unmatched),
            file=sys.stderr,
        )
        return 1

    update_desktop_database()
    if REMOVE:
        print(
            f"Kaldırılan uygulama: {found} (atlanan: {skipped}). "
            f"Sandbox verisi korundu: {SANDBOX_ROOT}"
        )
    else:
        print(f"Toplam işlenen uygulama: {found} (atlanan: {skipped})")
    if selectors and found == 0:
        return 1
    return 0


def entrypoint() -> int:
    try:
        return main()
    except OSError as err:
        print(f"Hata: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(entrypoint())
