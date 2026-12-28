# AGENTS.md — fjwrap

AppImage'ları ve kaynak klasörlerdeki genel uygulama dosyalarını firejail sandbox içinde
çalıştıran küçük bir araç seti. Yedi kod dosyası ve README.md var; bağımlılık yöneticisi yok;
`TECH_DEBT_AUDIT.md` inceleme çıktısıdır. Arayüz metinleri ve yorumlar Türkçe,
tanımlayıcılar İngilizce.

## Dosyalar

- `fjwrap` — Python CLI (uzantısız, çalıştırılabilir shebang: `./fjwrap` veya `python3 fjwrap`). `~/Applications` ve ek klasörlerdeki AppImage ile çalıştırılabilir/ELF/shebang uygulama dosyalarını tarar, `~/.local/bin/<slug>` sarmalayıcı stub'larını üretir, GNOME `.desktop` kısayollarını günceller/oluşturur. `--no-net`, `--remove`, `--import`, `--add-folder`, `--remove-folder`, `-h` seçenekleri ve isteğe bağlı uygulama seçimleri (yol, dosya adı veya slug). Asıl çalışma anı bash'tir ve `CONFIG_DIR/runtime.sh` olarak tek kopya üretilir; stub'lar yalnızca değişken header'ı + runtime'a `exec`'ten oluşur.
- `fjwrap-gui` — GTK4 arayüz (Python, çalıştırılabilir shebang). `fjwrap` CLI'ını çağırır, uygulamaları listeler, seçilenler için kurulum/kaldırma başlatır, ayar penceresini ve içe aktarma diyalogunu açar.
- `sandbox_config.py` — paylaşılan `.conf` biçimi, uygulama listesi/taraması, slugify, AppImage/genel dosya/sarmalayıcı tespiti ve ek klasör yapılandırması. Hem GUI hem `fjwrap` CLI'ı ile ortak sözleşme.
- `settings_dialog.py` — uygulama başına firejail ayarları penceresi (GTK4).
- `import_dialog.py` — Uygulama dosyası içe aktarma ve ek tarama klasörü diyalogu (GTK4).
- `test_fjwrap.py` — `fjwrap` CLI'ı ve Python↔Bash `.conf` eşdeğerliği için stdlib `unittest` uçtan uca testleri; tüm dizinleri geçici bir yere yönlendirir.
- `test_gui.py` — GTK arayüzü/diyaloglarının ekransız (headless) mantık testleri.
- `README.md` — genel konsept, hızlı başlangıç, komutlar ve test notları.
- `TECH_DEBT_AUDIT.md` — kod incelemesinin bulguları, düzeltmeleri ve açık soruları.

## Komutlar

```bash
./fjwrap               # sarmalayıcıları kur/güncelle
./fjwrap --no-net      # varsayılan ağ kapalı
./fjwrap --remove      # sarmalayıcıları sil, kısayolları kaynak dosyaya geri çevir
./fjwrap --import /yol/Uygulama  # AppImage veya çalıştırılabilir dosyayı kopyala
./fjwrap --add-folder /yol/EkKlasor       # ek tarama klasörü ekle
./fjwrap-gui           # GTK4 arayüz (python3 fjwrap-gui de olur)
ruff check . && ruff format --check .   # lint/format (config yok, varsayılan ayarlar)
```

Gereksinimler: çalıştırmak için `firejail` zorunlu; AppImage ikon çıkarma için `unsquashfs` + `readelf`; kısayol veritabanı için `update-desktop-database` (üçü de bu makinede var). Normal binary'lerde ikon çıkarılmaz. CLI için Python 3; GUI için GTK4 + PyGObject (`gi`).

## Değiştirmeden önce bilinmesi gereken ortak kurallar

- **Ayar biçimi iki yerde ayrıştırılır**: `CONFIG_DIR/runtime.sh` (ortak bash runtime) ve `sandbox_config.py`. Satır biçimi `key=value`; bayraklar `net|sound|gpu|devices|caps_drop|seccomp` = `on|off`; `path=` yazılabilir, `ropath=` salt okunur yol. Bir tarafı değiştirirsen diğerini de güncelle; `test_fjwrap.ConfigParityTest` iki tarafın aynı firejail argümanlarını ürettiğini doğrular.
- **Genel varsayılanlar**: `CONFIG_DIR/defaults.conf` aynı satır biçimini kullanır (GUI'de header'daki dişli butonla düzenlenir). Runtime, uygulamanın `<slug>.conf`'u yoksa `defaults.conf`'u okur; GUI'de kaydetme uygulamanın kendi conf'unu oluşturur ve o andan sonra genel varsayılanlar bu uygulama için kullanılmaz. Var ama okunamayan conf'da runtime başlatmayı reddeder (fail-closed); firejail yoksa da aynı şekilde reddeder.
- **Paylaşılamayan yollar**: relatif yollar, `..`, ev dizini veya ebeveyni, ayrıca sandbox'ın kendi verisi (`CONFIG_DIR` ve `SANDBOX_ROOT` altları) `path=`/`ropath=` ile paylaşılamaz. Python (`is_valid_path`) ve bash runtime aynı kuralı uygular.
- **Profil preset'leri**: GUI'de Standart/Sıkı/Özel seçimi yalnızca bayrakları türetir; conf formatına profil satırı yazılmaz. `detect_profile` bayrak kümesinden profili geri çıkarır.
- **Ek tarama klasörleri**: `CONFIG_DIR/extra_folders.conf` dosyasında `folder=/mutlak/yol` satırları tutulur. CLI ve GUI aynı `sandbox_config.iter_app_files` taramasını kullanır; içe aktarma mevcut dosyaların üzerine yazmaz.
- **`slugify` tek kaynak**: `sandbox_config.py`. CLI da aynı kuralı kullanır; eski bash sürümüyle uyum için yalnızca ASCII harfler küçültülür ve `.desktop` sonra `.AppImage` soneki silinir.
- **Sarmalayıcı imzası `TARGET_APP=`**: sarmalayıcı stub'ları bu satırla tanınır (`is_wrapper`). İmzayı değiştirme.
- **AppImage ve genel dosya tespiti**: AppImage imzası dosyanın 8. baytından itibaren 2 bayt `AI` (`sandbox_config.is_appimage`; değiştirme). `sandbox_config.is_wrappable`, AppImage'ın yanında yürütme izni olan veya ELF/shebang başlığı taşıyan düzenli dosyaları da tarar; diğer dosyalar atlanır. Stub `APP_TYPE=appimage|binary` taşır; runtime `--appimage` seçeneğini yalnızca AppImage için ekler (eski stub'larda varsayılan `appimage`).
- **Biçim adları korunur**: Proje adı `fjwrap` olsa da gerçek AppImage biçimi referansları (`AppImage`, `.AppImage`, `--appimage`, `is_appimage`, `strip_appimage_suffix`, `APP_TYPE=appimage`) değişmez.
- **Dizinler ortam değişkeniyle ezilebilir**: `APPS_DIR`, `SANDBOX_ROOT`, `BIN_DIR`, `DESKTOP_DIR`, `ICON_ROOT`, `CONFIG_DIR` (`fjwrap` CLI altısını; `sandbox_config`/GUI `APPS_DIR`, `BIN_DIR`, `CONFIG_DIR`, `SANDBOX_ROOT` dörtlüsünü okur). Varsayılanlar sırasıyla `~/Applications`, `~/.sandboxes`, `~/.local/bin`, `~/.local/share/applications`, `~/.local/share/icons/hicolor`, `~/.config/fjwrap-sandbox`. Yeni klasör yoksa ve eski `~/.config/appimage-sandbox` varsa mevcut kurulumlarda eski yol kullanılır; `CONFIG_DIR` bunu açıkça geçersiz kılar.

## Doğrulama / test

`fjwrap` CLI'ını çalıştırmak kullanıcının **gerçek** sistem dizinlerine (`~/.local/bin`, `~/.local/share/applications` vb.) yazar. Testler ve elle denemeler için tüm dizinleri geçici bir yere yönlendir:

```bash
python3 -m unittest discover -v        # CLI + eşdeğerlik + ekransız GUI testleri
python3 -m unittest -v test_fjwrap   # yalnızca CLI / .conf eşdeğerliği
ruff check . && ruff format --check .  # CI ve yerel commit kapısı (.githooks/pre-commit)

mkdir -p /tmp/fjwrap-test/{apps,bin,desktop,conf,icons}
cp /yol/Bir.AppImage /tmp/fjwrap-test/apps/
APPS_DIR=/tmp/fjwrap-test/apps BIN_DIR=/tmp/fjwrap-test/bin \
DESKTOP_DIR=/tmp/fjwrap-test/desktop CONFIG_DIR=/tmp/fjwrap-test/conf \
ICON_ROOT=/tmp/fjwrap-test/icons SANDBOX_ROOT=/tmp/fjwrap-test/sandbox \
./fjwrap
```

Yerel commit kapısını etkinleştirmek için: `git config core.hooksPath .githooks`. `.github/workflows/tests.yml` aynı lint/test kontrollerini push/PR üzerinde çalıştırır.

## Notlar

- `__pycache__/` ve `.ruff_cache/` üretilen dosyalar; commit etme.
