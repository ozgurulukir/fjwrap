"""Üretilen fjwrap sarmalayıcıları için Python runtime."""

import os
import shutil
import sys
from pathlib import Path

from . import config

_SEED_PATHS = (
    ".config/gtk-3.0",
    ".config/gtk-4.0",
    ".config/fontconfig",
    ".config/kdeglobals",
    ".config/qt5ct",
    ".config/qt6ct",
    ".config/dconf",
    ".gtkrc-2.0",
)
_FLAG_KEYS = {key.encode() for key in config.FLAGS}


def _configure_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")


def _physical_dir(value: str) -> Path | None:
    path = Path(value)
    try:
        if not path.is_dir():
            return None
        return path.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None


def _is_home_or_parent_path(value: str, home_real: Path) -> bool:
    path = Path(value)
    if not path.is_dir():
        return False
    try:
        real = path.resolve(strict=True)
        home = home_real.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return False
    return real == home or home.is_relative_to(real)


def _valid_path_bytes(value: bytes) -> bool:
    if not value.startswith(b"/") or b"/../" in value or value.endswith(b"/.."):
        return False
    if any(1 <= byte <= 31 or byte == 127 for byte in value):
        return False
    for index, byte in enumerate(value[:-1]):
        if byte == 0xC2 and 0x80 <= value[index + 1] <= 0x9F:
            return False
    return b"\xe2\x80\xa8" not in value and b"\xe2\x80\xa9" not in value


def _read_config(
    source: Path,
    flags: dict[str, bool],
    rw_paths: list[str],
    ro_paths: list[str],
    home_real: Path,
) -> bool:
    try:
        if not os.access(source, os.R_OK):
            raise PermissionError(source)
        data = source.read_bytes()
    except OSError:
        print(
            f"Ayar dosyası okunamıyor, uygulama başlatılamadı: {source}",
            file=sys.stderr,
        )
        return False

    # Bash read NUL baytlarını siler; doğrulamadan önce SOH'a çeviririz.
    data = data.replace(b"\x00", b"\x01")
    lines = data.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()

    for raw_line in lines:
        if raw_line.endswith(b"\r"):
            raw_line = raw_line[:-1]
        key, _separator, value = raw_line.partition(b"=")
        if key in _FLAG_KEYS:
            if value == b"on":
                flags[key.decode()] = True
            elif value == b"off":
                flags[key.decode()] = False
            continue
        if key not in (b"path", b"ropath"):
            continue

        display = os.fsdecode(value)
        if not _valid_path_bytes(value):
            print(f"Geçersiz yol atlandı: {display}", file=sys.stderr)
        elif _is_home_or_parent_path(display, home_real):
            print(
                f"Ev dizininin tamamı paylaşılamaz, atlandı: {display}", file=sys.stderr
            )
        elif not Path(display).exists():
            print(f"Yol yok, atlandı: {display}", file=sys.stderr)
        elif config._is_own_state_path(display):
            print(
                f"Sandbox kendi verisi paylaşılamaz, atlandı: {display}",
                file=sys.stderr,
            )
        elif key == b"path":
            rw_paths.append(display)
        else:
            ro_paths.append(display)
    return True


def _copy_preserving(source: Path, destination: Path) -> None:
    if source.is_symlink():
        os.symlink(os.readlink(source), destination)
    elif source.is_dir():
        shutil.copytree(source, destination, symlinks=True)
    else:
        shutil.copy2(source, destination)


def _seed_sandbox_home(home_real: Path, sandbox_dir: Path) -> None:
    for relative in _SEED_PATHS:
        source = home_real / relative
        destination = sandbox_dir / relative
        if not source.exists() or destination.exists():
            continue
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            _copy_preserving(source, destination)
        except OSError:
            continue


def main() -> int:
    _configure_streams()
    flags = {key: default for key, (_label, default) in config.FLAGS.items()}
    if os.environ.get("DEFAULT_NO_NET") == "1":
        flags["net"] = False
    rw_paths: list[str] = []
    ro_paths: list[str] = []

    home_value = os.environ.get("HOME", str(config.HOME))
    home_real = _physical_dir(home_value) or Path(home_value)
    conf = Path(os.environ["CONF"])
    defaults = Path(os.environ["DEFAULTS"])
    source = conf if conf.exists() else defaults
    if source.exists() and not _read_config(
        source, flags, rw_paths, ro_paths, home_real
    ):
        return 1

    args = list(sys.argv[1:])
    if args and args[0] == "--no-net":
        args = args[1:]
        flags["net"] = False

    sandbox_dir = Path(os.environ["SANDBOX_DIR"])
    sandbox_dir.mkdir(parents=True, exist_ok=True)

    firejail_args = ["--noprofile", "--private-tmp"]
    if os.environ.get("APP_TYPE", "appimage") == "appimage":
        firejail_args.insert(0, "--appimage")
    if not flags["net"]:
        firejail_args.append("--net=none")
    if not flags["sound"]:
        firejail_args.append("--nosound")
    if not flags["gpu"]:
        firejail_args.append("--no3d")
    if not flags["devices"]:
        firejail_args.append("--private-dev")
    if flags["caps_drop"]:
        firejail_args.append("--caps.drop=all")
    if flags["seccomp"]:
        firejail_args.append("--seccomp")

    original_home = home_value
    home_prefix = original_home + "/"
    all_paths = rw_paths + ro_paths
    home_paths = [path for path in all_paths if path.startswith(home_prefix)]
    tmp_paths = [
        path for path in all_paths if path == "/tmp" or path.startswith("/tmp/")
    ]

    if home_paths:
        firejail_args.append(f"--whitelist={sandbox_dir}")
        firejail_args.extend(f"--whitelist={path}" for path in home_paths)
    else:
        firejail_args.append(f"--private={sandbox_dir}")

    for path in tmp_paths:
        if path.startswith(home_prefix) or _is_home_or_parent_path(path, home_real):
            continue
        firejail_args.append(f"--whitelist={path}")
    for path in rw_paths:
        if not path.startswith(home_prefix):
            firejail_args.append(f"--read-write={path}")
    for path in ro_paths:
        firejail_args.append(f"--read-only={path}")

    _seed_sandbox_home(home_real, sandbox_dir)

    if shutil.which("firejail") is None:
        print("firejail bulunamadı, uygulama başlatılamadı.", file=sys.stderr)
        return 1

    env = os.environ.copy()
    if home_paths:
        env["HOME"] = str(sandbox_dir)
    os.execvpe(
        "firejail",
        ["firejail", *firejail_args, os.environ["TARGET_APP"], *args],
        env,
    )
    return 0


def entrypoint() -> int:
    try:
        return main()
    except OSError as err:
        print(f"Hata: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(entrypoint())
