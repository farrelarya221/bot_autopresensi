# Bot Presensi Otomatis SPADA UPNYK

Bot Playwright untuk melakukan presensi otomatis di `https://spada.upnyk.ac.id` sesuai jadwal pada `jadwal.json`.

## 1. Instalasi

```powershell
cd bot
pip install -r requirements.txt
playwright install chromium
```

## 2. Konfigurasi Akun

Salin `.env.example` menjadi `.env`, lalu isi email dan sandi SPADA Anda:

```env
SPADA_BASE_URL=https://spada.upnyk.ac.id
SPADA_EMAIL=email_anda@student.upnyk.ac.id
SPADA_PASSWORD=sandi_anda
HEADLESS=true
```

> [!TIP]
> Agar lebih akurat, Anda bisa mengisi field `url_presensi` di `jadwal.json` dengan link modul Attendance/Presensi masing-masing mata kuliah (misal `https://spada.upnyk.ac.id/mod/attendance/view.php?id=XXXXX`). Jika dikosongkan, bot akan mencari course berdasarkan `kode` dan `kelas`.

## 3. Cara Menjalankan

- **Uji login** (disarankan pertama kali dengan tampilan browser):
  ```powershell
  python bot.py --test-login --headed
  ```
- **Uji presensi satu mata kuliah secara langsung**:
  ```powershell
  python bot.py --kode 124210393 --headed
  ```
- **Jalankan scheduler otomatis sesuai jadwal**:
  ```powershell
  python scheduler.py
  ```

Log aktivitas dan screenshot bukti presensi tersimpan di folder `logs/`.
