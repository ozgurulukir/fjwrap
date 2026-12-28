# AGENTS.md — fjwrap

AppImage'ları ve kaynak klasörlerdeki genel uygulama dosyalarını firejail sandbox içinde
çalıştıran küçük bir Python araç seti. `src` layout ve uv kullanır; runtime ve üretilen
sarmalayıcılar da Python'dur. `TECH_DEBT_AUDIT.md` inceleme çıktısıdır. Arayüz metinleri
ve yorumlar Türkçe, tanımlayıcılar İngilizce.

## Dosyalar

- `pyproject.toml`, `uv.lock` — uv proje tanımı; çalışma zamanında bağımlılık yok,
  geliştirme bağımlılığı `ruff`.
- `fjwrap`, `fjwrap-gui` — kaynak klasörü başlatıcıları; paket entry point'leri
  `fjwrap.cli:entrypoint` ve `fjwrap.gui:main`.
- `src/fjwrap/cli.py` — `~/Applications` ve ek klasörlerdeki AppImage ile
  çalıştırılabilir/ELF/shebang uygulama dosyalarını tarar, `~/.local/bin/<slug>`
  Python sarmalayıcı stub'larını üretir, GNOME `.desktop` kısayollarını
  günceller/oluşturur. `--no-net`, `--remove`, `--import`, `--add-folder`,
  `--remove-folder`, `-h` seçenekleri ve isteğe bağlı uygulama seçimleri
  (yol, dosya adı veya slug).
- `src/fjwrap/runtime.py` — paylaşılan Python runtime; `.conf` okuma, yol
  kuralları, firejail argümanları, sandbox home hazırlığı ve `exec`.
- `src/fjwrap/config.py` — paylaşılan `.conf` biçimi, uygulama listesi/taraması,
  `slugify`, AppImage/genel dosya/sarmalayıcı tespiti ve ek klasör yapılandırması.
  Hem GUI hem CLI ile ortak sözleşme.
- `src/fjwrap/gui.py`, `src/fjwrap/settings_dialog.py`,
  `src/fjwrap/import_dialog.py` — GTK4 arayüzü, uygulama başına firejail ayarları
  ve içe aktarma/ek klasör diyalogları.
- `tests/` — stdlib `unittest` uçtan uca CLI/runtime eşdeğerliği ve GTK mantık
  testleri; tüm dizinleri geçici bir yere yönlendirir.
- `README.md`, `TECH_DEBT_AUDIT.md` — kullanım notları ve açık inceleme bulguları.

## Komutlar

```bash
uv sync
uv run fjwrap               # sarmalayıcıları kur/güncelle
uv run fjwrap --no-net      # varsayılan ağ kapalı
uv run fjwrap --remove      # sarmalayıcıları sil, kısayolları kaynak dosyaya geri çevir
uv run fjwrap --import /yol/Uygulama
uv run fjwrap --add-folder /yol/EkKlasor
uv run fjwrap-gui           # GTK4 arayüzü
uv run python -m unittest discover -v
uv run ruff check --isolated .
uv run ruff format --check .
```

Kaynak klasörde `./fjwrap` ve `./fjwrap-gui` de çalıştırılabilir. GUI için taze
ortamda sistem PyGObject paketini ekle:

```bash
uv venv --python /usr/bin/python3 --system-site-packages
uv sync
```

Gereksinimler: Python ≥ 3.10; çalıştırmak için `firejail` zorunlu; AppImage ikon
çıkarma için `unsquashfs` + `readelf`; kısayol veritabanı için
`update-desktop-database`. Normal binary'lerde ikon çıkarılmaz. GUI için GTK4 +
PyGObject (`gi`). uv yalnızca geliştirme/CI ortamı için gerekir; üretilen
sarmalayıcılar sistemi Python 3 kullanır.

## Değiştirmeden önce bilinmesi gereken ortak kurallar

- **Ayar biçimi iki Python tarafında ayrıştırılır**: `src/fjwrap/config.py` ve
  `src/fjwrap/runtime.py`; Bash runtime yoktur. Satır biçimi `key=value`; bayraklar
  `net|sound|gpu|devices|caps_drop|seccomp` = `on|off`; `path=` yazılabilir,
  `ropath=` salt okunur yol. Bir tarafı değiştirirsen diğerini de güncelle;
  `tests.test_fjwrap.ConfigParityTest` iki tarafın aynı firejail argümanlarını
  ürettiğini doğrular.
- **Genel varsayılanlar**: `CONFIG_DIR/defaults.conf` aynı satır biçimini kullanır
  (GUI'de header'daki dişli butonla düzenlenir). Runtime, uygulamanın `<slug>.conf`'u
  yoksa `defaults.conf`'u okur; GUI'de kaydetme uygulamanın kendi conf'unu oluşturur
  ve o andan sonra genel varsayılanlar bu uygulama için kullanılmaz. Var ama
  okunamayan conf'da runtime başlatmayı reddeder (fail-closed); firejail yoksa da
  aynı şekilde reddeder.
- **Paylaşılamayan yollar**: relatif yollar, `..`, ev dizini veya ebeveyni, ayrıca
  sandbox'ın kendi verisi (`CONFIG_DIR` ve `SANDBOX_ROOT` altları) `path=`/`ropath=`
  ile paylaşılamaz. `config.is_valid_path` ve runtime aynı kuralı uygular.
- **Profil preset'leri**: GUI'de Standart/Sıkı/Özel seçimi yalnızca bayrakları
  türetir; conf formatına profil satırı yazılmaz. `detect_profile` bayrak kümesinden
  profili geri çıkarır.
- **Ek tarama klasörleri**: `CONFIG_DIR/extra_folders.conf` dosyasında
  `folder=/mutlak/yol` satırları tutulur. CLI ve GUI aynı `config.iter_app_files`
  taramasını kullanır; içe aktarma mevcut dosyaların üzerine yazmaz.
- **`slugify` tek kaynak**: `src/fjwrap/config.py`. Eski Bash sürümüyle uyum için
  yalnızca ASCII harfler küçültülür ve `.desktop` sonra `.AppImage` soneki silinir.
- **Sarmalayıcı imzası `TARGET_APP=`**: Python stub'ları bu satırla tanınır
  (`is_wrapper`). İmzayı değiştirme. Stub'lar `APP_TYPE=appimage|binary` taşır;
  `runtime.sh` ve Bash `exec` yoktur. Eski Bash stub'ları `fjwrap` ile yeniden
  üretilmelidir.
- **AppImage ve genel dosya tespiti**: AppImage imzası dosyanın 8. baytından itibaren
  2 bayt `AI` (`config.is_appimage`; değiştirme). `config.is_wrappable`, AppImage'ın
  yanında yürütme izni olan veya ELF/shebang başlığı taşıyan düzenli dosyaları da
  tarar; diğer dosyalar atlanır. Runtime `--appimage` seçeneğini yalnızca AppImage
  için ekler.
- **Biçim adları korunur**: Proje adı `fjwrap` olsa da gerçek AppImage biçimi
  referansları (`AppImage`, `.AppImage`, `--appimage`, `is_appimage`,
  `strip_appimage_suffix`, `APP_TYPE=appimage`) değişmez.
- **Dizinler ortam değişkeniyle ezilebilir**: `APPS_DIR`, `SANDBOX_ROOT`, `BIN_DIR`,
  `DESKTOP_DIR`, `ICON_ROOT`, `CONFIG_DIR` (`cli` altısını; `config`/GUI `APPS_DIR`,
  `BIN_DIR`, `CONFIG_DIR`, `SANDBOX_ROOT` dörtlüsünü okur). Varsayılanlar sırasıyla
  `~/Applications`, `~/.sandboxes`, `~/.local/bin`, `~/.local/share/applications`,
  `~/.local/share/icons/hicolor`, `~/.config/fjwrap-sandbox`. Yeni klasör yoksa ve
  eski `~/.config/appimage-sandbox` varsa mevcut kurulumlarda eski yol kullanılır;
  `CONFIG_DIR` bunu açıkça geçersiz kılar.

## Doğrulama / test

`fjwrap` CLI'ını çalıştırmak kullanıcının **gerçek** sistem dizinlerine
(`~/.local/bin`, `~/.local/share/applications` vb.) yazar. Testler ve elle denemeler
için tüm dizinleri geçici bir yere yönlendir:

```bash
uv run python -m unittest discover -v       # CLI + runtime + GTK mantık testleri
uv run python -m unittest -v tests.test_fjwrap
uv run ruff check --isolated . && uv run ruff format --check .

mkdir -p /tmp/fjwrap-test/{apps,bin,desktop,conf,icons}
cp /yol/Bir.AppImage /tmp/fjwrap-test/apps/
APPS_DIR=/tmp/fjwrap-test/apps BIN_DIR=/tmp/fjwrap-test/bin \
DESKTOP_DIR=/tmp/fjwrap-test/desktop CONFIG_DIR=/tmp/fjwrap-test/conf \
ICON_ROOT=/tmp/fjwrap-test/icons SANDBOX_ROOT=/tmp/fjwrap-test/sandbox \
uv run fjwrap
```

Yerel commit kapısını etkinleştirmek için: `git config core.hooksPath .githooks`.
Kanca ve `.github/workflows/tests.yml`, uv ile lint/derleme/test çalıştırır; CI GTK
testlerini Xvfb altında çalıştırır.

## Notlar

- `__pycache__/`, `.ruff_cache/`, `.venv/` ve `*.egg-info/` üretilen dosyalardır;
  commit etme.
