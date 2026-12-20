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
    paths = sorted(APPS_DIR.glob("*")) + sorted(APPS_DIR.glob("*/*"))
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
    """Sarmalayıcının kabul ettiği yol kuralları: mutlak, '..' yok, ev dizini değil."""
    return (
        value.startswith("/")
        and "\n" not in value
        and "/../" not in value
        and not value.endswith("/..")
        and value != str(HOME)
    )


def load_config(slug: str) -> AppConfig:
    cfg = AppConfig()
    try:
        lines = config_path(slug).read_text(encoding="utf-8").splitlines()
    except OSError:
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
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, config_path(slug))
