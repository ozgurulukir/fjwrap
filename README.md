# fjwrap

AppImage ve genel uygulama dosyaları için firejail sandbox sarmalayıcı yöneticisi.

## Konsept

- Kaynak klasörler: varsayılan `~/Applications` (`APPS_DIR`) ve
  `CONFIG_DIR/extra_folders.conf` içindeki ek klasörler.
- Taranan dosyalar: AppImage'ler, çalıştırma izni olan düzenli dosyalar ve
  izinsiz olsa bile ELF veya `#!` başlığı taşıyan uygulama dosyaları.
  Diğer dosyalar listelenmez veya sarmalanmaz.
- Her uygulama için `~/.local/bin/<slug>` içinde ince bir sarmalayıcı ve GNOME
  `.desktop` kısayolu üretilir. Ortak çalışma mantığı `CONFIG_DIR/runtime.sh`
  içinde tek kopyada tutulur.
- Ayarlar uygulama başına `<slug>.conf` dosyasında tutulur. Uygulamanın kendi
  ayarı yoksa `defaults.conf` kullanılır. GUI'de **Standart**, **Sıkı** veya
  **Özel** profil seçilebilir; genel varsayılanlar da aynı pencereden düzenlenir.

Normal binary'lerde AppImage ikon çıkarma çalıştırılmaz; önceden yerleştirilmiş
bir ikon varsa kullanılabilir. Proje/CLI adı `fjwrap`; gerçek `AppImage` biçimi
adları ve firejail'in `--appimage` seçeneği aynı kalır.

Varsayılan config dizini `~/.config/fjwrap-sandbox`dır. Yeni dizin yoksa ve eski
`~/.config/appimage-sandbox` varsa mevcut kurulumlarda eski yol kullanılır;
`CONFIG_DIR` ile açıkça başka bir dizin seçilebilir.

## Hızlı başlangıç

```bash
./fjwrap                 # kaynak klasörleri tarar, sarmalayıcıları kurar
./fjwrap-gui             # GTK4 arayüzü
```

`firejail` zorunludur. GUI için GTK4 + PyGObject gerekir. İndirdiğin binary'nin
izni yoksa CLI, ELF/shebang dosyalarını tanıyarak çalıştırma izni ekler; diğer
çıkarılabilir dosyalar için `chmod +x /yol/dosya` yeterlidir.

## Komutlar

| Komut | İşlev |
| --- | --- |
| `./fjwrap` | Sarmalayıcıları kur/güncelle |
| `./fjwrap --no-net` | Varsayılan olarak ağ erişimini kapat |
| `./fjwrap --remove` | Sarmalayıcıları sil; kısayolları kaynak dosyaya döndür |
| `./fjwrap --import /yol/Uygulama` | AppImage veya sarmalanabilir dosyayı `APPS_DIR` altına kopyala |
| `./fjwrap --add-folder /yol/Klasor` | Ek tarama klasörü ekle |
| `./fjwrap --remove-folder /yol/Klasor` | Ek tarama klasörünü kaldır |

İçe aktarma mevcut dosyaların üzerine yazmaz. `--remove`, sandbox verisini
`SANDBOX_ROOT` altında korur.

## Ayarlar ve güvenlik

GUI'de uygulama ayarları veya header'daki dişli butonla genel varsayılanlar
değiştirilebilir. `path=` yazılabilir, `ropath=` salt okunur ek yolları tanımlar.
Ev dizini, sandbox'ın kendi `CONFIG_DIR`/`SANDBOX_ROOT` verisi ve geçersiz
yollar paylaşılmaz. Okunamayan yapılandırma veya eksik `firejail`, başlatmayı
reddeder (fail-closed).

Ortam değişkenleriyle dizinleri değiştirebilirsin: `APPS_DIR`, `SANDBOX_ROOT`,
`BIN_DIR`, `DESKTOP_DIR`, `ICON_ROOT`, `CONFIG_DIR`.

## Test

```bash
python3 -m unittest discover -v
ruff check . && ruff format --check .
```

CLI'ı gerçek dizinlerde deneme; tüm writable dizinleri geçici bir yere yönlendir.
Agent çalışma kuralları için [AGENTS.md](AGENTS.md) dosyasına bak.
