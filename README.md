# TA 2028 ICMS — Local Laptop Server + Google Sheets Sync

## Cara Menjalankan
1. Ekstrak folder ini ke laptop Anda.
2. Salin file kunci JSON dari Google Cloud Console ke folder ini dengan nama **`service_account.json`** (sejajar dengan `server.py`).
3. Jalankan `start_windows.bat` (Windows) atau `./start_mac_linux.sh` (macOS/Linux).
4. Buka `http://localhost:8080`.
5. Buka menu **Google Sheets Sync** di sidebar, klik **Test Connection**, masukkan **Spreadsheet ID** Anda, lalu klik **Sync Now**.

Setiap perubahan kontrak melalui halaman **Contract Detail** akan otomatis tersimpan ke SQLite (`data/ta2028_local.db`) dan langsung dikirim (*push*) ke baris yang sesuai pada tab `Monitoring Kontrak jasa TA Rev.` di Google Sheets!
