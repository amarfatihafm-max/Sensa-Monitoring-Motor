# Sensa — Monitoring Getaran dan Suhu Motor DC

Proyek akhir Pervasive / Ubiquitous Computing, Politeknik Negeri Jakarta.
Pengembang dan penguji: Abdul Fatah Amarrochimin. AI digunakan sebagai asisten pengembangan kode, desain dan dokumentasi.

## Isi repositori

- `firmware/Sensa_ESP32_Dua_Sensor/Sensa_ESP32_Dua_Sensor.ino`: sketch Arduino ESP32, GPIO21/22 untuk MPU dan GPIO4 untuk DS18B20.
- `server.py`: backend, PySerial, RMS, alarm, SQLite, HTTP API.
- `web/`: antarmuka HMI HTML/CSS/JavaScript.
- `Mulai_Sensa_Live.bat` dan `Mulai_Sensa.bat`: launcher Windows.
- `test_live.py`: pengujian otomatis dengan masukan uji, bukan bukti pengukuran fisik.
- `requirements.txt`: dependensi Python mode live.

## Hasil dan keterbatasan (12 Desember 2026)

Pada sesi uji fisik MPU, RMS 0,08 m/s² saat diam dan 2,19 m/s² saat digoyangkan; log Critical 2,3073 m/s². Disconnect/reconnect USB dan histori berhasil diuji. Namun, DS18B20 tidak menghasilkan data suhu valid; sambungan solder header MPU kemudian terlepas kembali dan belum tervalidasi ulang. RPM fisik tidak diukur. Ambang alarm bersifat demonstrasi. Sistem read-only; jangan menghubungkan trainer ke peralatan industri aktif.

Data pengukuran asli dan simulasi dipisahkan; tidak ada basis data eksperimen pribadi dalam paket ini. SQLite dibuat saat program dijalankan. Proyek tidak diklaim sebagai sistem predictive maintenance terkalibrasi.

## Dependensi firmware

Arduino IDE, board ESP32 by Espressif Systems, library OneWire dan DallasTemperature. Pilih ESP32 Dev Module dan port yang sesuai. Sketch lengkap berada dalam folder firmware di atas. Jangan mengubah firmware yang telah berhasil jika tidak perlu.

# Sensa — Mode ESP32 USB (data asli)

## Langkah Windows
1. Upload sketch Sensa ESP32 dua sensor yang sudah menerima WHO_AM_I 0x68 dan 0x70.
2. Buka Serial Monitor 115200 baud. Pastikan ada ACC,x,y,z (g) dan/atau TEMP,suhu (°C). Jika hanya DIAG, sensor belum terbaca. Tutup Serial Monitor.
3. Hentikan server simulasi yang masih berjalan (Ctrl+C). Tutup web lain yang menggunakan port COM.
4. Ekstrak ZIP. Jalankan Mulai_Sensa_Live.bat (Python 3 dibutuhkan). Masukkan COM4 atau port yang terlihat di Tools > Port. Launcher menginstal pyserial jika belum tersedia (koneksi internet dibutuhkan sekali).
5. Buka http://127.0.0.1:8765/ di Chrome/Edge. Jangan tutup terminal. Tanda ESP32 USB · DATA ASLI menunjukkan mode live; "Online" baru muncul jika sampel valid diterima.
6. Jika USB terputus, backend mencoba menyambung kembali ke port yang sama setiap 2 detik. Bila nomor COM berubah, hentikan dan jalankan ulang dengan port baru.

Mode live tidak memakai sampel simulasi. Sensor tidak terbaca ditampilkan —; suhu dan akselerasi independen. RPM tidak tersedia karena tidak ada sensor kecepatan. Riwayat baru tersimpan di data/sensa_live.sqlite3 tanpa rekaman awal sintetis; file simulasi tetap data/sensa.sqlite3.
Sumbu akselerasi (termasuk gravitasi) dikonversi g menjadi m/s². Plot menampilkan titik serial aktual selama 10 detik. RMS dinamis dihitung dari deviasi tiap sumbu dari rerata jendela 1 detik; setidaknya 10 sampel dan rentang 0,6 detik. Snapshot dan RMS direkam ~1 Hz; bukan penyimpanan waveform mentah jangka panjang. Timestamp berdasarkan waktu terima laptop. Laju sensor firmware sekitar 25 Hz; tidak cukup untuk diagnosis getaran frekuensi tinggi. Ambang alarm suhu/RMS masih demonstrasi, bukan standar industri atau proteksi motor. Alarm pada sensor yang tidak terbaca tidak dianggap pulih otomatis.
Web hanya di localhost dan membutuhkan laptop menyala. Tidak dipublikasikan ke internet. Penggunaan jarak jauh membutuhkan arsitektur jaringan terpisah dengan autentikasi.

## Mode simulasi (tetap tersedia)

Prototipe tugas Pervasive Computing untuk aset contoh MTR-01. Dalam mode simulasi, semua angka, alarm, dan data historis berasal dari simulator. Mode ini membantu menguji perangkat lunak sebelum ESP32 dan sensor fisik stabil.

## Menjalankan di Windows

1. Ekstrak ZIP. Pastikan Python 3 tersedia.
2. Jalankan `Mulai_Sensa.bat`, atau jalankan `py -3 server.py` di PowerShell dari folder ini.
3. Buka **http://127.0.0.1:8765/** di browser. Biarkan terminal tetap berjalan.
4. Hentikan dengan Ctrl+C di terminal. Jalankan kembali untuk melanjutkan dengan database yang sama.

Linux/macOS: jalankan `python3 server.py`. Mode simulasi hanya memakai standard library Python. Jika port 8765 sudah dipakai, jalankan `py -3 server.py --port 8766` dan buka alamat yang dicetak terminal.

## Alur demo

1. Buka **Overview** dan lihat status Online · simulasi.
2. Di **Kondisi simulator**, pilih **Suhu tinggi**, **Getaran tinggi**, atau **RPM rendah**. Buka **Alarm / Event**, cek alarm baru, lalu klik **Akui alarm**. Alarm yang diakui tetap aktif sampai kondisi pulih atau tingkat alarm berubah.
3. Pilih **Normal** untuk memulihkan kondisi alarm. Log menyimpan waktu muncul, waktu pulih, dan waktu acknowledgement.
4. Pilih **Putus koneksi**. Pengambilan sampel berhenti, halaman menunjukkan Offline, dan data dianggap stale setelah 3,5 detik. Pilih **Normal** untuk memulihkan koneksi. Kedua perubahan dicatat sebagai event.
5. Buka **Tren historis**. Ubah rentang 5, 15, atau 30 menit. Grafik berasal dari baris SQLite. Sampel awal sintetis setiap 4 detik mengisi 30 menit pertama ketika database masih kosong. Selama demo online, backend mengambil satu sampel per detik.
6. Tutup dan jalankan ulang backend. Rekaman sebelumnya tetap tersedia selama masih berada di rentang waktu yang dipilih. Log alarm tersimpan dan menampilkan 100 peristiwa terakhir dengan alarm aktif di atas.

## Alur data dan penyimpanan

Simulator di proses Python → SQLite → HTTP API lokal → HMI di browser. Python menyimpan database di `data/sensa.sqlite3`, termasuk ID perangkat, label `simulation`, skenario, waktu pembacaan UTC, nilai parameter, dan severity. Browser menampilkan waktu lokal. RMS disediakan sebagai parameter sintetis. Grafik akselerasi menampilkan cuplikan demo 1 Hz yang tidak dipakai untuk menghitung RMS atau mendiagnosis getaran motor fisik.

| API lokal | Kegunaan |
|---|---|
| GET /api/status | Sampel terkini, status koneksi, status stale, data 10 detik dan jumlah alarm aktif |
| GET /api/history?minutes=5 | Rekaman SQLite dalam rentang 5, 15 atau 30 menit |
| GET /api/events | Log peristiwa dan ambang demo |
| POST /api/scenario | Mengubah skenario dari HMI |
| POST /api/acknowledge | Menyimpan acknowledgement alarm aktif |

Skenario RPM rendah mengasumsikan motor diperintahkan berjalan. Batas suhu, RMS, dan RPM hanya dipilih agar skenario uji mudah dibedakan. Ambang tersebut belum dikalibrasi pada trainer. Tampilan alarm menggunakan banner dan log di HMI. Backend ini mendengarkan pada localhost saja. Akses perangkat kedua adalah tahap integrasi berikutnya. Untuk input ESP32 fisik, jalankan mode live di atas. Ketiga parameter simulasi tidak membuktikan syarat pengukuran sensor fisik.
