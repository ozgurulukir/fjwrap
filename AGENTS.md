# AGENTS.md — appimag

AppImage'ları firejail sandbox içinde çalıştıran küçük bir araç seti. Yedi kod dosyası,
bağımlılık yöneticisi/README yok; `TECH_DEBT_AUDIT.md` inceleme çıktısıdır.
Arayüz metinleri ve yorumlar Türkçe, tanımlayıcılar İngilizce.

## Dosyalar

- `appimage` — Python CLI (uzantısız, çalıştırılabilir shebang: `./appimage` veya `python3 appimage`). `~/Applications` ve ek klasörlerdeki AppImage'ları tarar, `~/.local/bin/<slug>` sarmalayıcıları üretir, GNOME `.desktop` kısayollarını günceller/oluşturur. `--no-net`, `--remove`, `--import`, `--add-folder`, `--remove-folder`, `-h` seçenekleri ve isteğe bağlı uygulama seçimleri (yol, dosya adı veya slug). Ürettiği çalışma anı sarmalayıcısı bash'tir.
- `appimage-gui` — GTK4 arayüz (Python, çalıştırılabilir shebang). `appimage` CLI'ını çağırır, uygulamaları listeler, seçilenler için kurulum/kaldırma başlatır, ayar penceresini ve içe aktarma diyalogunu açar.
- `sandbox_config.py` — paylaşılan `.conf` biçimi, uygulama listesi/taraması, slugify, AppImage/sarmalayıcı tespiti ve ek klasör yapılandırması. Hem GUI hem `appimage` CLI'ı ile ortak sözleşme.
- `settings_dialog.py` — uygulama başına firejail ayarları penceresi (GTK4).
- `import_dialog.py` — AppImage dosyası içe aktarma ve ek tarama klasörü diyalogu (GTK4).
- `test_appimage.py` — `appimage` CLI'ı ve Python↔Bash `.conf` eşdeğerliği için stdlib `unittest` uçtan uca testleri; tüm dizinleri geçici bir yere yönlendirir.
- `test_gui.py` — GTK arayüzü/diyaloglarının ekransız (headless) mantık testleri.
- `TECH_DEBT_AUDIT.md` — kod incelemesinin bulguları, düzeltmeleri ve açık soruları.

## Komutlar

```bash
./appimage               # sarmalayıcıları kur/güncelle
./appimage --no-net      # varsayılan ağ kapalı
./appimage --remove      # sarmalayıcıları sil, kısayolları AppImage'e geri çevir
./appimage --import /yol/Uygulama.AppImage  # APPS_DIR altına kopyala
./appimage --add-folder /yol/EkKlasor       # ek tarama klasörü ekle
./appimage-gui           # GTK4 arayüz (python3 appimage-gui de olur)
ruff check . && ruff format --check .   # lint/format (config yok, varsayılan ayarlar)
```

Gereksinimler: çalıştırmak için `firejail` zorunlu; ikon çıkarma için `unsquashfs` + `readelf`; kısayol veritabanı için `update-desktop-database` (üçü de bu makinede var). CLI için Python 3; GUI için GTK4 + PyGObject (`gi`).

## Değiştirmeden önce bilinmesi gereken ortak kurallar

- **Uygulama başına `.conf` biçimi iki yerde ayrıştırılır**: `appimage` (gömülü sarmalayıcı bash bloğu) ve `sandbox_config.py`. Satır biçimi `key=value`; bayraklar `net|sound|gpu|devices|caps_drop|seccomp` = `on|off`; `path=` yazılabilir, `ropath=` salt okunur yol. Bir tarafı değiştirirsen diğerini de güncelle; `test_appimage.ConfigParityTest` iki tarafın aynı firejail argümanlarını ürettiğini doğrular.
- **Ek tarama klasörleri**: `CONFIG_DIR/extra_folders.conf` dosyasında `folder=/mutlak/yol` satırları tutulur. CLI ve GUI aynı `sandbox_config.iter_app_files` taramasını kullanır; içe aktarma mevcut dosyaların üzerine yazmaz.
- **`slugify` tek kaynak**: `sandbox_config.py`. CLI da aynı kuralı kullanır; eski bash sürümüyle uyum için yalnızca ASCII harfler küçültülür ve `.desktop` sonra `.AppImage` soneki silinir.
- **Sarmalayıcı imzası `TARGET_APP=`**: sarmalayıcılar bu satırla tanınır (`is_wrapper`). İmzayı değiştirme.
- **AppImage tespiti**: dosyanın 8. baytından itibaren 2 bayt `AI` (`sandbox_config.is_appimage`, CLI ve GUI ortak).
- **Dizinler ortam değişkeniyle ezilebilir**: `APPS_DIR`, `SANDBOX_ROOT`, `BIN_DIR`, `DESKTOP_DIR`, `ICON_ROOT`, `CONFIG_DIR` (`appimage` CLI altısını; `sandbox_config`/GUI yalnızca `APPS_DIR`, `BIN_DIR`, `CONFIG_DIR` üçlüsünü okur). Varsayılanlar sırasıyla `~/Applications`, `~/.sandboxes`, `~/.local/bin`, `~/.local/share/applications`, `~/.local/share/icons/hicolor`, `~/.config/appimage-sandbox`.

## Doğrulama / test

`appimage` CLI'ını çalıştırmak kullanıcının **gerçek** sistem dizinlerine (`~/.local/bin`, `~/.local/share/applications` vb.) yazar. Testler ve elle denemeler için tüm dizinleri geçici bir yere yönlendir:

```bash
python3 -m unittest discover -v        # CLI + eşdeğerlik + ekransız GUI testleri
python3 -m unittest -v test_appimage   # yalnızca CLI / .conf eşdeğerliği
ruff check . && ruff format --check .  # CI ve yerel commit kapısı (.githooks/pre-commit)

mkdir -p /tmp/appimag-test/{apps,bin,desktop,conf,icons}
cp /yol/Bir.AppImage /tmp/appimag-test/apps/
APPS_DIR=/tmp/appimag-test/apps BIN_DIR=/tmp/appimag-test/bin \
DESKTOP_DIR=/tmp/appimag-test/desktop CONFIG_DIR=/tmp/appimag-test/conf \
ICON_ROOT=/tmp/appimag-test/icons SANDBOX_ROOT=/tmp/appimag-test/sandbox \
./appimage
```

Yerel commit kapısını etkinleştirmek için: `git config core.hooksPath .githooks`. `.github/workflows/tests.yml` aynı lint/test kontrollerini push/PR üzerinde çalıştırır.

## Notlar

- `__pycache__/` ve `.ruff_cache/` üretilen dosyalar; commit etme.
