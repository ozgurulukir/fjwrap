"""Uygulama başına firejail ayarları ve AppImage listesi (appimage scriptiyle ortak biçim)."""

import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

HOME = Path.home()
APPS_DIR = Path(os.environ.get("APPS_DIR", HOME / "Applications"))
BIN_DIR = Path(os.environ.get("BIN_DIR", HOME / ".local/bin"))
CONFIG_DIR = Path(os.environ.get("CONFIG_DIR", HOME / ".config/appimage-sandbox"))
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _has_forbidden_config_chars(value: str) -> bool:
    return any(
        ord(char) < 32 or 127 <= ord(char) <= 159 or char in "\u2028\u2029"
        for char in value
    )


def _is_home_or_parent_path(value: str) -> bool:
    try:
        path = Path(value).resolve()
        home = HOME.resolve()
        return path == home or home.is_relative_to(path)
    except (OSError, RuntimeError, ValueError):
        path = os.path.normpath(value)
        home = os.path.normpath(str(HOME))
        if path == "/":
            return True
        return path == home or home.startswith(path + "/")


# anahtar -> (arayüz etiketi, varsayılan). "on" = özellik açık/izinli.
FLAGS: dict[str, tuple[str, bool]] = {
    "net": ("Ağ erişimine izin ver", True),
    "sound": ("Sese izin ver", True),
    "gpu": ("3B / GPU hızlandırmaya izin ver", True),
    "devices": ("Cihazlara (/dev) erişime izin ver", True),
    "caps_drop": ("Tüm Linux yeteneklerini düşür (caps.drop=all)", False),
    "seccomp": ("Sistem çağrısı filtresi kullan (seccomp)", False),
}


@dataclass
class AppConfig:
    flags: dict[str, bool] = field(
        default_factory=lambda: {k: d for k, (_l, d) in FLAGS.items()}
    )
    rw_paths: list[str] = field(default_factory=list)
    ro_paths: list[str] = field(default_factory=list)


def strip_appimage_suffix(name: str) -> str:
    if name.lower().endswith(".appimage"):
        return name[: -len(".appimage")]
    return name


def slugify(name: str) -> str:
    """appimage scriptinin eski bash sürümüyle aynı kuralı uygular.

    Yalnızca ASCII harfler küçültülür; Unicode karakterler bash/sed gibi ayırıcıya
    dönüşür. Böylece eski sarmalayıcı adları korunur. `.desktop` soneki eski
    sürümdeki gibi yalnızca küçük harfle yazılmışsa silinir.
    """
    if name.endswith(".desktop"):
        name = name[: -len(".desktop")]
    name = strip_appimage_suffix(name)
    return re.sub(
        r"^-+|-+$", "", re.sub(r"[^a-z0-9._-]+", "-", name.translate(_ASCII_LOWER))
    )


def is_appimage(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        with path.open("rb") as f:
            f.seek(8)
            return f.read(2) == b"AI"
    except OSError:
        return False


def is_wrapper(path: Path) -> bool:
    """appimage scriptinin ürettiği sarmalayıcı mı (ilk 4 KB'da TARGET_APP= imzası)?"""
    if not path.is_file():
        return False
    try:
        with path.open("rb") as f:
            head = f.read(4096).decode("utf-8", "replace")
    except OSError:
        return False
    return any(line.startswith("TARGET_APP=") for line in head.splitlines())


def list_apps() -> list[tuple[str, str, bool]]:
    """(dosya adı, slug, sarmalayıcı var mı) üçlülerini döndürür."""
    paths = list(APPS_DIR.glob("*")) + list(APPS_DIR.glob("*/*"))
    paths.sort(key=lambda path: os.fsencode(str(path)))
    apps: dict[str, tuple[str, str, bool]] = {}
    for p in paths:
        slug = slugify(p.name)
        # "." / ".." yol bileşeni olarak tehlikeli; boş slug kullanılamaz.
        if not slug or slug in (".", "..") or slug in apps or not is_appimage(p):
            continue
        apps[slug] = (p.name, slug, is_wrapper(BIN_DIR / slug))
    return list(apps.values())


def config_path(slug: str) -> Path:
    return CONFIG_DIR / f"{slug}.conf"


def is_valid_path(value: str) -> bool:
    """Kontrol karakteri, '..' ve HOME kapsamasını reddeden mutlak yol kuralı."""
    return (
        value.startswith("/")
        and not _has_forbidden_config_chars(value)
        and "/../" not in value
        and not value.endswith("/..")
        and not _is_home_or_parent_path(value)
    )


def load_config(slug: str) -> AppConfig:
    cfg = AppConfig()
    try:
        with config_path(slug).open("r", encoding="utf-8", newline="") as handle:
            text = handle.read()
        if text.endswith("\r"):
            text = text[:-1]
        lines = text.replace("\r\n", "\n").split("\n")
    except (OSError, UnicodeError):
        return cfg
    for line in lines:
        key, _, val = line.partition("=")
        if key in FLAGS and val in ("on", "off"):
            cfg.flags[key] = val == "on"
        elif key == "path" and is_valid_path(val):
            cfg.rw_paths.append(val)
        elif key == "ropath" and is_valid_path(val):
            cfg.ro_paths.append(val)
    return cfg


def save_config(slug: str, cfg: AppConfig) -> None:
    if not slug:
        raise ValueError("Cannot save settings because the app name is empty.")
    lines = [f"{k}={'on' if cfg.flags[k] else 'off'}" for k in FLAGS]
    lines += [f"path={p}" for p in dict.fromkeys(cfg.rw_paths) if is_valid_path(p)]
    lines += [f"ropath={p}" for p in dict.fromkeys(cfg.ro_paths) if is_valid_path(p)]
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=CONFIG_DIR, prefix=f"{slug}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(lines) + "\n")
        os.replace(tmp, config_path(slug))
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
