# AGENTS.md — appimag

AppImage'ları firejail sandbox içinde çalıştıran küçük bir araç seti. Dört dosya,
bağımlılık yöneticisi/README/test yok. Arayüz metinleri ve yorumlar Türkçe, tanımlayıcılar İngilizce.

## Dosyalar

- `appimage` — bash CLI (uzantısız, **çalıştırılabilir değil**: `bash appimage` ile çalıştır). `~/Applications` altındaki AppImage'ları tarar, `~/.local/bin/<slug>` sarmalayıcıları üretir, GNOME `.desktop` kısayollarını günceller/oluşturur. `--no-net`, `--remove`, `-h` seçenekleri.
- `appimage-gui` — GTK4 arayüz (Python, çalıştırılabilir shebang). `appimage` scriptini çağırır, uygulamaları listeler, ayar penceresini açar.
- `sandbox_config.py` — paylaşılan `.conf` biçimi, uygulama listesi, slugify. Hem GUI hem bash scripti ile ortak sözleşme.
- `settings_dialog.py` — uygulama başına firejail ayarları penceresi (GTK4).

## Komutlar

```bash
bash appimage            # sarmalayıcıları kur/güncelle
bash appimage --no-net   # varsayılan ağ kapalı
bash appimage --remove   # sarmalayıcıları sil, kısayolları AppImage'e geri çevir
./appimage-gui           # GTK4 arayüz (python3 appimage-gui de olur)
ruff check . && ruff format --check .   # lint/format (config yok, varsayılan ayarlar)
```

Gereksinimler: çalıştırmak için `firejail` zorunlu; ikon çıkarma için `unsquashfs` + `readelf`; kısayol veritabanı için `update-desktop-database` (üçü de bu makinede var). GUI için GTK4 + PyGObject (`gi`).

## Değiştirmeden önce bilinmesi gereken ortak kurallar

- **`.conf` biçimi iki yerde ayrıştırılır**: `appimage` (gömülü sarmalayıcı bash bloğu) ve `sandbox_config.py`. Satır biçimi `key=value`; bayraklar `net|sound|gpu|devices|caps_drop|seccomp` = `on|off`; `path=` yazılabilir, `ropath=` salt okunur yol. Bir tarafı değiştirirsen diğerini de güncelle.
- **`slugify` iki kez yazılı**: bash `slugify()` ve Python `slugify()`. Çıktıları birebir aynı olmalı.
- **Sarmalayıcı imzası `TARGET_APP=`**: sarmalayıcılar bu satırla tanınır (`is_own_wrapper`, `is_wrapper`). İmzayı değiştirme; iki tarafı da güncellemeden.
- **AppImage tespiti**: dosyanın 8. baytından itibaren 2 bayt `AI` (her iki dilde de aynı).
- **Dizinler ortam değişkeniyle ezilebilir**: `APPS_DIR`, `SANDBOX_ROOT`, `BIN_DIR`, `DESKTOP_DIR`, `ICON_ROOT`, `CONFIG_DIR` (Python yalnızca ilk üçünü okur). Varsayılanlar sırasıyla `~/Applications`, `~/.sandboxes`, `~/.local/bin`, `~/.local/share/applications`, `~/.local/share/icons/hicolor`, `~/.config/appimage-sandbox`.

## Doğrulama / test

Test paketi yok. Scripti çalıştırmak kullanıcının **gerçek** sistem dizinlerine (`~/.local/bin`, `~/.local/share/applications` vb.) yazar. Denemek için tüm dizinleri geçici bir yere yönlendir:

```bash
mkdir -p /tmp/appimag-test/{apps,bin,desktop,conf}
cp /yol/Bir.AppImage /tmp/appimag-test/apps/
APPS_DIR=/tmp/appimag-test/apps BIN_DIR=/tmp/appimag-test/bin \
DESKTOP_DIR=/tmp/appimag-test/desktop CONFIG_DIR=/tmp/appimag-test/conf \
SANDBOX_ROOT=/tmp/appimag-test/sandbox bash appimage
```

## Notlar

- `__pycache__/` ve `.ruff_cache/` üretilen dosyalar; commit etme.
