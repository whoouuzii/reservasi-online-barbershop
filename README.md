# Reservasi Online Barbershop

Aplikasi web reservasi online barbershop berbasis **Python (Flask)**, **SQLAlchemy**, dan **Bootstrap 5** dengan pemisahan hak akses (**RBAC**) untuk **Pelanggan**, **Kasir**, dan **Admin**.

---

## Fitur Utama

### 1. Pelanggan
- **Katalog & Informasi**: Melihat layanan aktif, daftar barber, spesialisasi, jadwal kerja, serta ulasan pelanggan yang ditampilkan.
- **Autentikasi**: Registrasi dan login akun pelanggan (password di-hash dengan Werkzeug Security).
- **Reservasi Multi-Layanan**: Estimasi harga & durasi otomatis serta **cek bentrok jadwal** per barber secara real-time.
- **Reschedule & Pembatalan**: Ubah jadwal reservasi melalui halaman `reschedule` atau batalkan reservasi dengan alasan wajib.
- **Pembayaran Fleksibel**:
  - Metode **QRIS**, **Transfer Bank / Virtual Account**, atau **Tunai**.
  - Mendukung kode promo (`BARBER10` dan `HEMAT15K`).
  - Terintegrasi dengan **Midtrans Sandbox** / **Simulasi Payment Gateway Lokal** dan opsi **Upload Bukti Manual** untuk verifikasi kasir.
- **Riwayat & Ulasan**: Filter riwayat reservasi berdasarkan status serta pemberian rating (`1–5`) dan komentar setelah layanan selesai.

### 2. Kasir & Staf
- **Dashboard Antrean**: Ringkasan reservasi hari ini, menunggu verifikasi, sedang diproses, dan selesai.
- **Pencarian & Filter**: Cari berdasarkan kode booking / nama pelanggan, filter status, dan tanggal reservasi.
- **Verifikasi Pembayaran**: Validasi pembayaran manual (`Lunas` / `Tolak Bayar` / `Refund`) dan pencatatan pembayaran tunai langsung di kasir.
- **Manajemen Status Layanan**: Kontrol transisi status (`Menunggu` -> `Terkonfirmasi` -> `Diproses` -> `Selesai` / `Dibatalkan`).
- **Cetak Struk**: Tampilan struk transaksi siap cetak / simpan PDF.
- **Presensi Staf**: Pencatatan absensi **Masuk** dan **Pulang** lengkap dengan unggahan foto.

### 3. Admin
- **Dashboard Statistik**: Ringkasan pendapatan lunas, total reservasi, status verifikasi, dan rata-rata rating.
- **CRUD Data Master**: Kelola **Barber**, **Layanan**, dan **Promo** (mendukung status aktif/nonaktif agar riwayat transaksi tetap utuh).
- **Moderasi Ulasan**: Tampilkan/sembunyikan ulasan di halaman katalog atau hapus ulasan.
- **Manajemen Staf**: CRUD akun staf dengan role **Admin** dan **Kasir**.
- **Laporan & Ekspor**: Laporan transaksi & pendapatan per rentang tanggal, rincian per metode pembayaran, cetak/PDF, dan **ekspor CSV** (aman dari formula injection).

---

## Tech Stack
- **Backend**: Python, Flask (Application Factory & Blueprint), Flask-SQLAlchemy, Werkzeug Security, python-dotenv
- **Database**: MySQL via PyMySQL (mis. Laragon) / SQLite (pengujian lokal)
- **Payment Gateway**: Midtrans Sandbox & Simulasi Pembayaran Lokal
- **Frontend**: HTML5, Jinja2, Bootstrap 5 (CDN), Custom CSS (`theme.css`), JavaScript vanilla

---

## Struktur Proyek

```text
reservasi-online-barbershop/
├── app/
│   ├── __init__.py
│   ├── models.py
│   ├── routes/
│   │   ├── admin.py
│   │   ├── auth.py
│   │   ├── kasir.py
│   │   ├── payment.py
│   │   ├── pelanggan.py
│   │   └── presensi.py
│   ├── static/
│   │   ├── css/
│   │   │   └── theme.css
│   │   ├── img/
│   │   │   ├── hero-barbershop.jpg
│   │   │   ├── service-beard.jpg
│   │   │   ├── service-creambath.jpg
│   │   │   ├── service-haircut.jpg
│   │   │   ├── service-wash.jpg
│   │   │   └── studio-barbershop.jpg
│   │   ├── js/
│   │   └── uploads/              # diabaikan oleh Git (bukti bayar, presensi, dll)
│   ├── templates/
│   │   ├── base.html
│   │   ├── index.html
│   │   ├── admin/
│   │   │   ├── barber.html
│   │   │   ├── dashboard.html
│   │   │   ├── laporan.html
│   │   │   ├── layanan.html
│   │   │   ├── promo.html
│   │   │   ├── staf.html
│   │   │   └── ulasan.html
│   │   ├── auth/
│   │   │   ├── login.html
│   │   │   └── register.html
│   │   ├── kasir/
│   │   │   ├── dashboard.html
│   │   │   └── struk.html
│   │   ├── pelanggan/
│   │   │   ├── gateway_simulasi.html
│   │   │   ├── katalog.html
│   │   │   ├── pembayaran.html
│   │   │   ├── pembayaran_gateway.html
│   │   │   ├── reschedule.html
│   │   │   ├── reservasi_form.html
│   │   │   ├── riwayat.html
│   │   │   └── ulasan.html
│   │   └── presensi/
│   │       └── index.html
│   └── utils/
│       ├── auth.py
│       └── helpers.py
├── database/
│   ├── migration_v2_theme_media_presensi.sql
│   ├── migration_v3_all_features.sql
│   └── seed.py
├── config.py
├── run.py
├── requirements.txt
├── .env.example
└── .gitignore
```

---

## Skema Database Utama
1. `pelanggan` — data akun pelanggan.
2. `admin` — data akun staf dengan enum role `admin` dan `kasir`.
3. `barber` — data barber, spesialisasi, jadwal kerja, dan status aktif.
4. `layanan` — katalog layanan, durasi menit, harga, dan status aktif.
5. `reservasi` — transaksi pemesanan utama (kode booking, jadwal, total harga, status).
6. `detail_reservasi` — relasi *many-to-many* antara `reservasi` dan `layanan` (menyimpan snapshot harga saat pesan).
7. `pembayaran` — metode bayar, kode promo, diskon, jumlah bayar, bukti/referensi gateway, status verifikasi, dan verifikator.
8. `ulasan` — rating (`1–5`), komentar, dan flag `status_tampil`.

*(File migrasi SQL di folder `database/` digunakan untuk menambahkan dukungan fitur tema, media, promo, dan presensi.)*

---

## Cara Menjalankan di Lokal (Windows / PowerShell)

1. **Clone repository**
   ```powershell
   git clone [https://github.com/whoouuzii/reservasi-online-barbershop.git](https://github.com/whoouuzii/reservasi-online-barbershop.git)
   cd reservasi-online-barbershop
   ```

2. **Buat dan aktifkan virtual environment**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. **Install dependencies**
   ```powershell
   pip install -r requirements.txt
   ```

4. **Konfigurasi environment**
   Salin `.env.example` menjadi `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
   Sesuaikan nilainya di file `.env`:
   ```env
   FLASK_ENV=development
   SECRET_KEY=ganti_dengan_secret_key_acak
   DATABASE_URL=mysql+pymysql://root:@localhost:3306/db_barbershop
   MIDTRANS_SERVER_KEY=SB-Mid-server-your_server_key_here
   MIDTRANS_CLIENT_KEY=SB-Mid-client-your_client_key_here
   MIDTRANS_IS_PRODUCTION=false
   ```
   - **MySQL (Laragon)**: buat database `db_barbershop` lalu import file migrasi SQL dari folder `database/`.
   - **SQLite (opsional)**: arahkan `DATABASE_URL` ke path SQLite lokal jika tidak memakai MySQL.

5. **Isi data awal (seed)**
   Skrip `seed.py` bersifat *idempotent* (aman dijalankan ulang tanpa membuat data duplikat):
   ```powershell
   python database/seed.py
   ```

6. **Jalankan aplikasi**
   ```powershell
   python run.py
   ```
   Akses melalui browser di `http://127.0.0.1:5000`.

---

## Akun Demo (Pengujian Lokal)

| Role | Email / Username | Password |
| --- | --- | --- |
| Admin | `admin` | `admin123` |
| Kasir | `kasir` | `kasir123` |
| Pelanggan | `pelanggan@demo.com` | `pelanggan123` |

> Segera ganti password akun demo dan `SECRET_KEY` sebelum deploy ke server produksi.

---

## Kode Promo Demo
- `BARBER10` — Diskon 10% (min. transaksi Rp35.000)
- `HEMAT15K` — Potongan Rp15.000 (min. transaksi Rp60.000)

---

## Catatan Keamanan & Pengujian
- QRIS dan Virtual Account pada mode simulasi / Midtrans Sandbox bersifat **pengujian** (tidak memotong saldo nyata).
- File `.env`, database lokal (`instance/*.db`), `midtrans_sessions.json`, serta seluruh file hasil unggahan di `app/static/uploads/` diabaikan oleh Git melalui `.gitignore`.