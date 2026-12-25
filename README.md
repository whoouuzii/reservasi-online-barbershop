# Reservasi Online Barbershop

Aplikasi web reservasi online barbershop berbasis **Python (Flask)**, **SQLAlchemy**, dan **Bootstrap 5** dengan pemisahan hak akses (**RBAC**) untuk **Pelanggan**, **Kasir**, dan **Admin**.

## Fitur Utama

### Pelanggan
- Melihat katalog layanan aktif, daftar barber, jadwal kerja, dan ulasan pelanggan.
- Registrasi dan login akun pelanggan (email & password ter-hash).
- Membuat reservasi multi-layanan dengan **estimasi harga & durasi otomatis** serta **cek bentrok jadwal** per barber.
- Pembayaran dengan metode **QRIS**, **Transfer Bank / Virtual Account**, atau **Tunai** (mendukung kode promo `BARBER10` dan `HEMAT15K`).
- Dua mode pembayaran non-tunai: **Simulasi Payment Gateway (Sandbox Lokal)** dan **Upload Bukti Manual** untuk verifikasi kasir.
- Riwayat reservasi dengan filter status, pembatalan reservasi (dengan alasan wajib), dan pemberian rating/ulasan setelah layanan selesai.

### Kasir
- Ringkasan antrean reservasi hari ini, menunggu verifikasi, sedang diproses, dan selesai.
- Pencarian kode booking / nama pelanggan serta filter status dan tanggal reservasi.
- Verifikasi pembayaran manual (`Lunas` / `Tolak Bayar` / `Refund`) serta pencatatan bayar tunai langsung di kasir.
- Manajemen transisi status layanan (`Menunggu` -> `Terkonfirmasi` -> `Diproses` -> `Selesai` / `Dibatalkan`).
- **Cetak struk transaksi** siap print / simpan PDF.

### Admin
- Dashboard ringkasan pendapatan lunas, total reservasi, status verifikasi, dan rata-rata rating.
- CRUD data master **Barber** dan **Layanan** (termasuk aktif/nonaktif agar riwayat transaksi tetap utuh).
- Moderasi **Ulasan** (tampilkan/sembunyikan di katalog atau hapus).
- CRUD akun staf (**Admin** dan **Kasir**).
- **Laporan Transaksi & Pendapatan** berdasarkan rentang tanggal, rincian per metode pembayaran, cetak/PDF, dan **ekspor CSV** (aman dari formula injection).

## Tech Stack
- **Backend:** Python, Flask (Application Factory & Blueprint), Flask-SQLAlchemy, Werkzeug Security
- **Database:** SQLite (pengujian lokal) / MySQL via PyMySQL (mis. Laragon)
- **Frontend:** HTML5, Jinja2, Bootstrap 5 (CDN), JavaScript vanilla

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
│   │   └── pelanggan.py
│   ├── static/uploads/bukti_pembayaran/
│   ├── templates/
│   │   ├── base.html
│   │   ├── index.html
│   │   ├── admin/
│   │   ├── auth/
│   │   ├── kasir/
│   │   └── pelanggan/
│   └── utils/
│       ├── auth.py
│       └── helpers.py
├── database/
│   ├── schema.sql
│   └── seed.py
├── config.py
├── run.py
├── requirements.txt
├── .env.example
└── .gitignore
```

## Skema Database (8 Tabel)
1. `pelanggan` — data akun pelanggan.
2. `admin` — data akun staf dengan enum role `admin` dan `kasir`.
3. `barber` — data barber, spesialisasi, jadwal kerja, dan status aktif.
4. `layanan` — katalog layanan, durasi menit, harga, dan status aktif.
5. `reservasi` — transaksi pemesanan utama (kode booking, jadwal, total harga, status).
6. `detail_reservasi` — tabel relasi *many-to-many* antara `reservasi` dan `layanan` (menyimpan snapshot harga saat pesan).
7. `pembayaran` — metode bayar, kode promo, diskon, jumlah bayar, bukti/referensi gateway, status verifikasi, dan verifikator.
8. `ulasan` — rating (`1–5`), komentar, dan flag `status_tampil`.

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
   Salin `.env.example` menjadi `.env`, lalu sesuaikan nilai `SECRET_KEY` (dan `DATABASE_URL` jika memakai MySQL):
   ```powershell
   Copy-Item .env.example .env
   ```
   - Secara default aplikasi memakai **SQLite** lokal.
   - Untuk memakai **MySQL (Laragon)**, import `database/schema.sql` ke MySQL lalu aktifkan baris `DATABASE_URL=mysql+pymysql://...` di `.env`.

5. **Isi data awal (seed)**
   Skrip `seed.py` bersifat *idempotent* (aman dijalankan ulang tanpa membuat data duplikat):
   ```powershell
   python database/seed.py
   ```

6. **Jalankan server**
   ```powershell
   python run.py
   ```
   Buka `http://127.0.0.1:5000` di browser.

## Akun Demo (Khusus Pengujian Lokal)

| Role | Email / Username | Password |
| --- | --- | --- |
| Admin | `admin` | `admin123` |
| Kasir | `kasir` | `kasir123` |
| Pelanggan | `pelanggan@demo.com` | `pelanggan123` |

> Segera ganti password akun demo dan `SECRET_KEY` sebelum deploy ke server produksi.

## Kode Promo Demo
- `BARBER10` — Diskon 10% (min. transaksi Rp35.000)
- `HEMAT15K` — Potongan Rp15.000 (min. transaksi Rp60.000)

## Catatan Pembayaran
- QRIS dan Virtual Account yang tampil di mode simulasi bersifat **sandbox lokal** (tidak memotong saldo nyata dan tidak terhubung ke bank/e-wallet asli).
- Bukti pembayaran manual yang diunggah pelanggan disimpan lokal di `app/static/uploads/bukti_pembayaran/` dan diabaikan oleh Git.