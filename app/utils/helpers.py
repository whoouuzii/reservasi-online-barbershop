from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
import secrets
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
    "menunggu_verifikasi": ("Menunggu Verifikasi", "warning text-dark"),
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


def hitung_diskon(
    total_harga: Decimal, kode_promo: str | None
) -> tuple[Decimal, str | None, str | None]:
    """Hitung nominal diskon dari kode promo. Return: (diskon, kode_valid, error)."""
    kode = (kode_promo or "").strip().upper()
    if not kode:
        return Decimal("0.00"), None, None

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


def allowed_file(filename: str, allowed_extensions: set[str]) -> bool:
    """Validasi ekstensi file upload."""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_extensions