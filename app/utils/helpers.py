from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import math
from pathlib import Path
import re
import secrets
from urllib.parse import quote
from flask import current_app, url_for
from app.models import Reservasi

# Slot jam reservasi per 30 menit (09:00 - 20:00)
JAM_OPERASIONAL = [
    f"{jam:02d}:{menit:02d}"
    for jam in range(9, 21)
    for menit in (0, 30)
    if not (jam == 20 and menit == 30)
]

# Daftar kode promo demo (dipakai di tahap Pembayaran)
PROMO_CODES = {
    "BARBER10": {
        "tipe": "persen",
        "nilai": Decimal("10"),
        "min_transaksi": Decimal("35000"),
        "deskripsi": "Diskon 10% (min. transaksi Rp35.000)",
    },
    "HEMAT15K": {
        "tipe": "nominal",
        "nilai": Decimal("15000"),
        "min_transaksi": Decimal("60000"),
        "deskripsi": "Potongan Rp15.000 (min. transaksi Rp60.000)",
    },
}

STATUS_RESERVASI_BADGE = {
    "menunggu": ("Menunggu", "warning text-dark"),
    "terkonfirmasi": ("Terkonfirmasi", "info text-dark"),
    "diproses": ("Diproses", "primary"),
    "selesai": ("Selesai", "success"),
    "dibatalkan": ("Dibatalkan", "danger"),
}

STATUS_PEMBAYARAN_BADGE = {
    "menunggu_verifikasi": ("Menunggu Pembayaran", "warning text-dark"),
    "lunas": ("Lunas", "success"),
    "ditolak": ("Ditolak", "danger"),
    "refund": ("Refund", "secondary"),
}


def format_rupiah(value) -> str:
    """Format angka Decimal/int/float menjadi string Rupiah, mis. Rp35.000."""
    if value is None:
        return "Rp0"
    nominal = int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return f"Rp{nominal:,}".replace(",", ".")


def generate_kode_booking() -> str:
    """Buat kode booking unik berformat BRB-YYYYMMDD-XXXX."""
    tanggal_str = date.today().strftime("%Y%m%d")
    while True:
        kode = f"BRB-{tanggal_str}-{secrets.token_hex(2).upper()}"
        if not Reservasi.query.filter_by(kode_booking=kode).first():
            return kode


def cek_ketersediaan_jadwal(
    id_barber: int,
    tanggal: date,
    jam: time,
    durasi_menit: int = 30,
    exclude_reservasi_id: int | None = None,
) -> tuple[bool, str]:
    """Cek apakah jadwal barber bentrok dengan reservasi aktif lain."""
    mulai_baru = datetime.combine(tanggal, jam)
    selesai_baru = mulai_baru + timedelta(minutes=durasi_menit)

    query = Reservasi.query.filter(
        Reservasi.id_barber == id_barber,
        Reservasi.tanggal_reservasi == tanggal,
        Reservasi.status_reservasi != "dibatalkan",
    )
    if exclude_reservasi_id is not None:
        query = query.filter(Reservasi.id_reservasi != exclude_reservasi_id)

    for res in query.all():
        durasi_lama = sum(d.layanan.durasi_menit for d in res.details if d.layanan) or 30
        mulai_lama = datetime.combine(res.tanggal_reservasi, res.jam_reservasi)
        selesai_lama = mulai_lama + timedelta(minutes=durasi_lama)

        if mulai_baru < selesai_lama and selesai_baru > mulai_lama:
            return (
                False,
                f"Jadwal bentrok dengan reservasi lain ({mulai_lama.strftime('%H:%M')} - {selesai_lama.strftime('%H:%M')}). Silakan pilih jam atau barber lain.",
            )

    return True, ""


def generate_jam_operasional(pengaturan=None) -> list[str]:
    """Hasilkan slot jam per 30 menit dari jam_mulai hingga jam_selesai (TIME)."""
    if pengaturan is None:
        try:
            pengaturan = get_pengaturan_barber()
        except Exception:
            pengaturan = None

    mulai = time(9, 0)
    selesai = time(20, 0)
    if pengaturan is not None:
        raw_mulai = pengaturan["jam_mulai"] if isinstance(pengaturan, dict) else getattr(pengaturan, "jam_mulai", None)
        raw_selesai = pengaturan["jam_selesai"] if isinstance(pengaturan, dict) else getattr(pengaturan, "jam_selesai", None)
        if isinstance(raw_mulai, time):
            mulai = raw_mulai
        if isinstance(raw_selesai, time):
            selesai = raw_selesai

    cur = datetime.combine(date.today(), mulai)
    end = datetime.combine(date.today(), selesai)
    if end < cur:
        return JAM_OPERASIONAL

    slots: list[str] = []
    while cur <= end:
        slots.append(cur.strftime("%H:%M"))
        cur += timedelta(minutes=30)
    return slots or JAM_OPERASIONAL


def get_promo_dict(aktif_saja: bool = True) -> dict:
    """Ambil daftar kode promo dari DB (fallback ke PROMO_CODES default bila DB belum siap)."""
    from app.models import Promo

    try:
        query = Promo.query
        if aktif_saja:
            query = query.filter_by(aktif=True)
        items = query.order_by(Promo.kode.asc()).all()
        today = date.today()
        result = {}
        for p in items:
            if aktif_saja:
                if p.berlaku_sampai and p.berlaku_sampai < today:
                    continue
                if p.kuota is not None and p.terpakai >= p.kuota:
                    continue
            result[p.kode] = {
                "tipe": p.tipe,
                "nilai": p.nilai,
                "min_transaksi": p.min_transaksi,
                "deskripsi": p.deskripsi
                or (
                    f"Diskon {int(p.nilai)}%"
                    if p.tipe == "persen"
                    else f"Potongan {format_rupiah(p.nilai)}"
                ),
            }
        return result
    except Exception:
        return PROMO_CODES


def increment_promo_usage(kode_promo: str | None) -> None:
    """Tambah counter terpakai pada promo DB bila ada."""
    from app.models import Promo

    if not kode_promo:
        return
    try:
        promo = Promo.query.filter_by(kode=kode_promo.strip().upper()).first()
        if promo:
            promo.terpakai = (promo.terpakai or 0) + 1
    except Exception:
        pass


def hitung_diskon(
    total_harga: Decimal, kode_promo: str | None
) -> tuple[Decimal, str | None, str | None]:
    """Hitung nominal diskon dari kode promo DB. Return: (diskon, kode_valid, error)."""
    from app.models import Promo

    kode = (kode_promo or "").strip().upper()
    if not kode:
        return Decimal("0.00"), None, None

    try:
        promo_obj = Promo.query.filter_by(kode=kode).first()
    except Exception:
        promo_obj = None

    if promo_obj is not None:
        if not promo_obj.aktif:
            return Decimal("0.00"), None, f"Kode promo '{kode}' sedang tidak aktif."
        if promo_obj.berlaku_sampai and promo_obj.berlaku_sampai < date.today():
            return Decimal("0.00"), None, f"Kode promo '{kode}' sudah kedaluwarsa."
        if promo_obj.kuota is not None and promo_obj.terpakai >= promo_obj.kuota:
            return Decimal("0.00"), None, f"Kuota kode promo '{kode}' sudah habis."
        if total_harga < promo_obj.min_transaksi:
            return (
                Decimal("0.00"),
                None,
                f"Kode promo '{kode}' butuh minimal transaksi {format_rupiah(promo_obj.min_transaksi)}.",
            )
        if promo_obj.tipe == "persen":
            diskon = (total_harga * promo_obj.nilai / Decimal("100")).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        else:
            diskon = promo_obj.nilai
        return min(diskon, total_harga), kode, None

    # Fallback ke PROMO_CODES hanya bila tabel promo belum punya data sama sekali
    promo = PROMO_CODES.get(kode)
    if not promo:
        return Decimal("0.00"), None, f"Kode promo '{kode}' tidak ditemukan."

    if total_harga < promo["min_transaksi"]:
        return (
            Decimal("0.00"),
            None,
            f"Kode promo '{kode}' butuh minimal transaksi {format_rupiah(promo['min_transaksi'])}.",
        )

    if promo["tipe"] == "persen":
        diskon = (total_harga * promo["nilai"] / Decimal("100")).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    else:
        diskon = promo["nilai"]

    return min(diskon, total_harga), kode, None


def auto_expire_reservasi() -> int:
    """Batalkan otomatis reservasi menunggu (non-tunai) yang melewati batas waktu bayar."""
    from app.models import db

    try:
        pengaturan = get_pengaturan_barber()
        expire_menit = int(
            pengaturan["expire_menit"]
            if isinstance(pengaturan, dict)
            else getattr(pengaturan, "expire_menit", 30)
        )
        if expire_menit <= 0:
            return 0

        now_utc = datetime.now(timezone.utc)
        cutoff = now_utc - timedelta(minutes=expire_menit)
        kandidat = Reservasi.query.filter_by(status_reservasi="menunggu").all()
        changed = 0
        for res in kandidat:
            pay = res.pembayaran
            if pay and pay.status_pembayaran == "lunas":
                continue
            if pay and pay.metode_pembayaran == "tunai":
                continue
            created = res.created_at
            if not created:
                continue
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if created <= cutoff:
                res.status_reservasi = "dibatalkan"
                res.alasan_batal = f"Otomatis dibatalkan (melewati batas bayar {expire_menit} menit)"
                if pay and pay.status_pembayaran == "menunggu_verifikasi":
                    pay.status_pembayaran = "ditolak"
                changed += 1
        if changed > 0:
            db.session.commit()
        return changed
    except Exception:
        return 0


def wa_link(no_hp: str | None, pesan: str = "") -> str:
    """Buat tautan WhatsApp (wa.me) dengan nomor Indonesia yang sudah dinormalisasi."""
    digits = re.sub(r"\D", "", no_hp or "")
    if not digits:
        return "#"
    if digits.startswith("0"):
        digits = "62" + digits[1:]
    elif not digits.startswith("62"):
        digits = "62" + digits
    return f"https://wa.me/{digits}?text={quote(pesan or '')}"


def allowed_file(filename: str, allowed_extensions: set[str]) -> bool:
    """Validasi ekstensi file upload."""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_extensions


def hitung_jarak_meter(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Hitung jarak antar dua titik GPS dalam meter (rumus Haversine)."""
    r_bumi = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return r_bumi * c


def simpan_foto_upload(
    file_storage, folder_path: str, prefix: str, allowed_extensions: set[str]
) -> tuple[str | None, str | None]:
    """Simpan file gambar yang diupload ke folder static. Return (filename, error)."""
    if not file_storage or not file_storage.filename:
        return None, None
    if not allowed_file(file_storage.filename, allowed_extensions):
        return None, "Format foto harus PNG, JPG, JPEG, atau WEBP."
    ext = file_storage.filename.rsplit(".", 1)[1].lower()
    filename = f"{prefix}_{secrets.token_hex(6)}.{ext}"
    folder = Path(folder_path)
    folder.mkdir(parents=True, exist_ok=True)
    file_storage.save(folder / filename)
    return filename, None


def hapus_foto_lama(folder_path: str, filename: str | None) -> None:
    """Hapus file foto lama secara aman jika ada."""
    if not filename:
        return
    try:
        (Path(folder_path) / Path(filename).name).unlink(missing_ok=True)
    except OSError:
        pass


def barber_image_url(barber) -> str | None:
    """URL foto profil barber (upload admin jika ada, None jika belum diupload)."""
    if barber and getattr(barber, "foto", None):
        foto_path = Path(current_app.config["BARBER_UPLOAD_FOLDER"]) / Path(barber.foto).name
        if foto_path.exists():
            return url_for("static", filename=f"uploads/barber/{Path(barber.foto).name}")
    return None


def layanan_image_url(layanan) -> str:
    """URL foto katalog layanan (upload admin jika ada, jika tidak gambar real default)."""
    if layanan and getattr(layanan, "foto", None):
        foto_path = Path(current_app.config["LAYANAN_UPLOAD_FOLDER"]) / Path(layanan.foto).name
        if foto_path.exists():
            return url_for("static", filename=f"uploads/layanan/{Path(layanan.foto).name}")
    nama = (getattr(layanan, "nama_layanan", "") or "").lower()
    if any(k in nama for k in ("jenggot", "kumis", "beard", "shav")):
        return url_for("static", filename="img/service-beard.jpg")
    if any(k in nama for k in ("cuci", "wash")):
        return url_for("static", filename="img/service-wash.jpg")
    if any(k in nama for k in ("paket", "grooming", "lengkap")):
        return url_for("static", filename="img/studio-barbershop.jpg")
    if any(k in nama for k in ("creambath", "spa", "masker", "color", "cat")):
        return url_for("static", filename="img/service-creambath.jpg")
    return url_for("static", filename="img/service-haircut.jpg")


def hero_image_url() -> str:
    """URL foto hero beranda (upload admin jika ada, jika tidak foto bawaan)."""
    pengaturan = get_pengaturan_barber()
    fname = pengaturan["foto_hero"] if isinstance(pengaturan, dict) else getattr(pengaturan, "foto_hero", None)
    if fname:
        p = Path(current_app.config["SITE_UPLOAD_FOLDER"]) / Path(fname).name
        if p.exists():
            return url_for("static", filename=f"uploads/site/{Path(fname).name}")
    return url_for("static", filename="img/hero-barbershop.jpg")


def studio_image_url() -> str:
    """URL foto interior studio (upload admin jika ada, jika tidak foto bawaan)."""
    pengaturan = get_pengaturan_barber()
    fname = pengaturan["foto_studio"] if isinstance(pengaturan, dict) else getattr(pengaturan, "foto_studio", None)
    if fname:
        p = Path(current_app.config["SITE_UPLOAD_FOLDER"]) / Path(fname).name
        if p.exists():
            return url_for("static", filename=f"uploads/site/{Path(fname).name}")
    return url_for("static", filename="img/studio-barbershop.jpg")


def get_pengaturan_barber():
    """Ambil profil & lokasi GPS barbershop dengan fallback aman."""
    from app.models import PengaturanBarber, db

    try:
        pengaturan = PengaturanBarber.query.first()
        if pengaturan:
            return pengaturan
        lat_env = (current_app.config.get("BARBER_LATITUDE") or "").strip()
        lon_env = (current_app.config.get("BARBER_LONGITUDE") or "").strip()
        radius_env = int(current_app.config.get("BARBER_RADIUS_METER", 200))
        pengaturan = PengaturanBarber(
            nama_barber="BARBER & CO",
            alamat="Jl. Sudirman No. 88, Kota Anda",
            telepon="(021) 555-0199",
            jam_buka="Setiap Hari • 09:00 - 20:00 WIB",
            jam_mulai=time(9, 0),
            jam_selesai=time(20, 0),
            expire_menit=30,
            latitude=Decimal(lat_env) if lat_env else None,
            longitude=Decimal(lon_env) if lon_env else None,
            radius_meter=max(10, radius_env),
        )
        db.session.add(pengaturan)
        db.session.commit()
        return pengaturan
    except Exception:
        return {
            "nama_barber": "BARBER & CO",
            "alamat": "Jl. Sudirman No. 88, Kota Anda",
            "telepon": "(021) 555-0199",
            "jam_buka": "Setiap Hari • 09:00 - 20:00 WIB",
            "jam_mulai": time(9, 0),
            "jam_selesai": time(20, 0),
            "expire_menit": 30,
            "foto_hero": None,
            "foto_studio": None,
            "latitude": None,
            "longitude": None,
            "radius_meter": 200,
        }