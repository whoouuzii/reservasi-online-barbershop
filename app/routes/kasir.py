from datetime import date, datetime
from decimal import Decimal
import secrets
from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from sqlalchemy import or_
from app.models import (
    Barber,
    DetailReservasi,
    Layanan,
    Pembayaran,
    Pelanggan,
    Reservasi,
    db,
    utc_now,
)
from app.routes.payment import get_midtrans_method_map
from app.utils.auth import roles_required
from app.utils.helpers import (
    STATUS_PEMBAYARAN_BADGE,
    STATUS_RESERVASI_BADGE,
    auto_expire_reservasi,
    cek_ketersediaan_jadwal,
    generate_jam_operasional,
    generate_kode_booking,
)

kasir_bp = Blueprint("kasir", __name__, url_prefix="/kasir")

VALID_TABS = {
    "semua",
    "perlu_verifikasi",
    "menunggu",
    "terkonfirmasi",
    "diproses",
    "selesai",
    "dibatalkan",
}

ALLOWED_TRANSITIONS = {
    "menunggu": {"terkonfirmasi", "dibatalkan"},
    "terkonfirmasi": {"diproses", "dibatalkan"},
    "diproses": {"selesai"},
    "selesai": set(),
    "dibatalkan": set(),
}


def _clean_tab(value: str | None) -> str:
    tab = (value or "semua").strip().lower()
    return tab if tab in VALID_TABS else "semua"


@kasir_bp.route("/")
@roles_required("kasir", "admin")
def dashboard():
    auto_expire_reservasi()
    status_filter = _clean_tab(request.args.get("status"))
    q = request.args.get("q", "").strip()
    tanggal_str = request.args.get("tanggal", "").strip()

    today = date.today()
    stats = {
        "verifikasi": Pembayaran.query.filter(
            Pembayaran.metode_pembayaran == "tunai",
            Pembayaran.status_pembayaran == "menunggu_verifikasi",
        ).count(),
        "hari_ini": Reservasi.query.filter(
            Reservasi.tanggal_reservasi == today,
            Reservasi.status_reservasi != "dibatalkan",
        ).count(),
        "diproses": Reservasi.query.filter_by(status_reservasi="diproses").count(),
        "selesai_hari_ini": Reservasi.query.filter(
            Reservasi.tanggal_reservasi == today,
            Reservasi.status_reservasi == "selesai",
        ).count(),
    }

    query = Reservasi.query

    if status_filter == "perlu_verifikasi":
        query = query.join(
            Pembayaran, Reservasi.id_reservasi == Pembayaran.id_reservasi
        ).filter(
            Pembayaran.metode_pembayaran == "tunai",
            Pembayaran.status_pembayaran == "menunggu_verifikasi",
        )
    elif status_filter != "semua":
        query = query.filter(Reservasi.status_reservasi == status_filter)

    if q:
        pola = f"%{q}%"
        query = query.join(Pelanggan).filter(
            or_(Reservasi.kode_booking.ilike(pola), Pelanggan.nama.ilike(pola))
        )

    if tanggal_str:
        try:
            tanggal_filter = date.fromisoformat(tanggal_str)
            query = query.filter(Reservasi.tanggal_reservasi == tanggal_filter)
        except ValueError:
            flash("Format tanggal filter tidak valid.", "warning")
            tanggal_str = ""

    reservasi_list = query.order_by(
        Reservasi.tanggal_reservasi.desc(),
        Reservasi.jam_reservasi.asc(),
        Reservasi.id_reservasi.desc(),
    ).all()

    return render_template(
        "kasir/dashboard.html",
        reservasi_list=reservasi_list,
        status_filter=status_filter,
        q=q,
        tanggal_str=tanggal_str,
        stats=stats,
        res_badges=STATUS_RESERVASI_BADGE,
        pay_badges=STATUS_PEMBAYARAN_BADGE,
        mt_methods=get_midtrans_method_map(),
        layanan_list=Layanan.query.filter_by(aktif=True).order_by(Layanan.id_layanan.asc()).all(),
        barber_list=Barber.query.filter_by(aktif=True).order_by(Barber.id_barber.asc()).all(),
        jam_list=generate_jam_operasional(),
        today_iso=today.isoformat(),
    )


@kasir_bp.route("/walkin", methods=["POST"])
@roles_required("kasir", "admin")
def tambah_walkin():
    """Tambah reservasi walk-in langsung dari panel kasir."""
    nama = request.form.get("nama", "").strip()
    no_hp = request.form.get("no_hp", "").strip()
    raw_layanan_ids = request.form.getlist("layanan_ids")
    barber_raw = request.form.get("id_barber", "").strip()
    tanggal_str = request.form.get("tanggal_reservasi", date.today().isoformat()).strip()
    jam_str = request.form.get("jam_reservasi", "").strip()
    langsung_lunas = request.form.get("langsung_lunas") == "on"
    catatan = request.form.get("catatan", "").strip()

    if not nama or not no_hp or not raw_layanan_ids or not barber_raw.isdigit() or not jam_str:
        flash("Lengkapi nama, no HP, layanan, kapster, dan jam untuk walk-in.", "danger")
        return redirect(url_for("kasir.dashboard"))

    layanan_ids = [int(x) for x in raw_layanan_ids if x.isdigit()]
    layanan_terpilih = Layanan.query.filter(
        Layanan.id_layanan.in_(layanan_ids), Layanan.aktif.is_(True)
    ).all()
    barber = Barber.query.filter_by(id_barber=int(barber_raw), aktif=True).first()
    if not layanan_terpilih or not barber:
        flash("Layanan atau kapster walk-in tidak valid.", "danger")
        return redirect(url_for("kasir.dashboard"))

    try:
        tanggal = date.fromisoformat(tanggal_str)
        jam = datetime.strptime(jam_str, "%H:%M").time()
    except ValueError:
        flash("Tanggal atau jam walk-in tidak valid.", "danger")
        return redirect(url_for("kasir.dashboard"))

    total_durasi = sum(l.durasi_menit for l in layanan_terpilih)
    total_harga = sum((l.harga for l in layanan_terpilih), Decimal("0.00"))

    tersedia, pesan_bentrok = cek_ketersediaan_jadwal(
        barber.id_barber, tanggal, jam, durasi_menit=total_durasi
    )
    if not tersedia:
        flash(pesan_bentrok, "warning")
        return redirect(url_for("kasir.dashboard"))

    # Cari pelanggan berdasarkan no_hp atau buat akun tamu walk-in otomatis
    pelanggan = Pelanggan.query.filter_by(no_hp=no_hp).first()
    if not pelanggan:
        email_guest = f"walkin.{secrets.token_hex(4)}@barber.local"
        pelanggan = Pelanggan(nama=nama[:100], email=email_guest, no_hp=no_hp[:20])
        pelanggan.set_password(secrets.token_urlsafe(12))
        db.session.add(pelanggan)
        db.session.flush()

    reservasi = Reservasi(
        kode_booking=generate_kode_booking(),
        id_pelanggan=pelanggan.id_pelanggan,
        id_barber=barber.id_barber,
        tanggal_reservasi=tanggal,
        jam_reservasi=jam,
        total_harga=total_harga,
        status_reservasi="terkonfirmasi" if langsung_lunas else "menunggu",
        catatan=f"[Walk-in] {catatan}" if catatan else "[Walk-in]",
    )
    db.session.add(reservasi)
    db.session.flush()

    for l in layanan_terpilih:
        db.session.add(
            DetailReservasi(
                id_reservasi=reservasi.id_reservasi,
                id_layanan=l.id_layanan,
                harga_saat_pesan=l.harga,
            )
        )

    if langsung_lunas:
        db.session.add(
            Pembayaran(
                id_reservasi=reservasi.id_reservasi,
                metode_pembayaran="tunai",
                nominal_diskon=Decimal("0.00"),
                jumlah_bayar=total_harga,
                bukti_bayar=None,
                status_pembayaran="lunas",
                diverifikasi_oleh=session["user_id"],
                tanggal_bayar=utc_now(),
            )
        )

    db.session.commit()
    flash(
        f"Reservasi walk-in {reservasi.kode_booking} untuk {nama} berhasil ditambahkan.",
        "success",
    )
    return redirect(url_for("kasir.dashboard"))


@kasir_bp.route("/pembayaran/<int:id_pembayaran>/refund", methods=["POST"])
@roles_required("kasir", "admin")
def tandai_refund(id_pembayaran):
    pay = db.get_or_404(Pembayaran, id_pembayaran)
    reservasi = pay.reservasi
    return_status = _clean_tab(request.form.get("return_status"))

    if reservasi.status_reservasi != "dibatalkan" or pay.status_pembayaran != "lunas":
        flash("Refund hanya berlaku untuk reservasi dibatalkan yang sudah lunas.", "warning")
    else:
        pay.status_pembayaran = "refund"
        pay.diverifikasi_oleh = session["user_id"]
        db.session.commit()
        flash(f"Status pembayaran {reservasi.kode_booking} diubah menjadi Refund.", "info")

    return redirect(url_for("kasir.dashboard", status=return_status))


@kasir_bp.route("/reservasi/<int:id_reservasi>/bayar-tunai", methods=["POST"])
@roles_required("kasir", "admin")
def bayar_tunai(id_reservasi):
    reservasi = db.get_or_404(Reservasi, id_reservasi)
    return_status = _clean_tab(request.form.get("return_status"))

    if reservasi.status_reservasi == "dibatalkan":
        flash("Reservasi yang sudah dibatalkan tidak bisa dibayar.", "warning")
        return redirect(url_for("kasir.dashboard", status=return_status))

    if reservasi.pembayaran and reservasi.pembayaran.status_pembayaran == "lunas":
        flash("Pembayaran reservasi ini sudah berstatus Lunas.", "info")
        return redirect(url_for("kasir.dashboard", status=return_status))

    if reservasi.pembayaran:
        pay = reservasi.pembayaran
        if pay.status_pembayaran == "ditolak":
            pay.kode_promo = None
            pay.nominal_diskon = Decimal("0.00")
            pay.jumlah_bayar = reservasi.total_harga
        pay.metode_pembayaran = "tunai"
        pay.bukti_bayar = None
        pay.status_pembayaran = "lunas"
        pay.diverifikasi_oleh = session["user_id"]
        pay.tanggal_bayar = utc_now()
    else:
        pay = Pembayaran(
            id_reservasi=reservasi.id_reservasi,
            metode_pembayaran="tunai",
            nominal_diskon=Decimal("0.00"),
            jumlah_bayar=reservasi.total_harga,
            bukti_bayar=None,
            status_pembayaran="lunas",
            diverifikasi_oleh=session["user_id"],
            tanggal_bayar=utc_now(),
        )
        db.session.add(pay)

    if reservasi.status_reservasi == "menunggu":
        reservasi.status_reservasi = "terkonfirmasi"

    db.session.commit()
    flash(
        f"Pembayaran tunai untuk {reservasi.kode_booking} dicatat (Lunas).",
        "success",
    )
    return redirect(url_for("kasir.dashboard", status=return_status))


@kasir_bp.route("/reservasi/<int:id_reservasi>/kehadiran", methods=["POST"])
@roles_required("kasir", "admin")
def konfirmasi_kehadiran(id_reservasi):
    reservasi = db.get_or_404(Reservasi, id_reservasi)
    aksi_hadir = request.form.get("aksi_hadir", "").strip().lower()
    return_status = _clean_tab(request.form.get("return_status"))

    if reservasi.status_reservasi not in ("menunggu", "terkonfirmasi"):
        flash("Kehadiran hanya dapat dikonfirmasi pada reservasi menunggu atau terkonfirmasi.", "warning")
        return redirect(url_for("kasir.dashboard", status=return_status))

    pay = reservasi.pembayaran
    if not pay or pay.status_pembayaran != "lunas":
        flash(
            "Pembayaran belum lunas (Menunggu Pembayaran). Gunakan tombol Batalkan jika ingin membatalkan reservasi.",
            "warning",
        )
        return redirect(url_for("kasir.dashboard", status=return_status))

    if aksi_hadir == "hadir":
        reservasi.status_reservasi = "diproses"
        db.session.commit()
        flash(f"Pelanggan {reservasi.kode_booking} ditandai Hadir (Diproses).", "success")

    elif aksi_hadir == "tidak_hadir":
        alasan = (request.form.get("alasan_batal") or "").strip() or "Tidak hadir sesuai jadwal"
        reservasi.status_reservasi = "dibatalkan"
        reservasi.alasan_batal = alasan[:255]
        pesan = f"Reservasi {reservasi.kode_booking} ditandai Tidak Hadir (Dibatalkan)."
        if reservasi.pembayaran and reservasi.pembayaran.status_pembayaran == "lunas":
            reservasi.pembayaran.status_pembayaran = "refund"
            pesan += " Status pembayaran diubah menjadi Refund."
        db.session.commit()
        flash(pesan, "info")

    else:
        flash("Pilihan kehadiran tidak valid.", "danger")

    return redirect(url_for("kasir.dashboard", status=return_status))


@kasir_bp.route("/reservasi/<int:id_reservasi>/status", methods=["POST"])
@roles_required("kasir", "admin")
def ubah_status(id_reservasi):
    reservasi = db.get_or_404(Reservasi, id_reservasi)
    status_baru = request.form.get("status", "").strip().lower()
    return_status = _clean_tab(request.form.get("return_status"))

    allowed = ALLOWED_TRANSITIONS.get(reservasi.status_reservasi, set())
    if status_baru not in allowed:
        flash(
            f"Perubahan status dari '{reservasi.status_reservasi}' ke '{status_baru}' tidak diizinkan.",
            "warning",
        )
        return redirect(url_for("kasir.dashboard", status=return_status))

    if status_baru == "dibatalkan":
        alasan = request.form.get("alasan_batal", "").strip()
        if not alasan:
            flash("Alasan pembatalan wajib diisi.", "danger")
            return redirect(url_for("kasir.dashboard", status=return_status))
        if len(alasan) > 255:
            flash("Alasan pembatalan maksimal 255 karakter.", "danger")
            return redirect(url_for("kasir.dashboard", status=return_status))

        reservasi.status_reservasi = "dibatalkan"
        reservasi.alasan_batal = alasan
        pesan = f"Reservasi {reservasi.kode_booking} dibatalkan."
        if reservasi.pembayaran and reservasi.pembayaran.status_pembayaran == "lunas":
            reservasi.pembayaran.status_pembayaran = "refund"
            pesan += " Status pembayaran diubah menjadi Refund."
        db.session.commit()
        flash(pesan, "info")
        return redirect(url_for("kasir.dashboard", status=return_status))

    if status_baru == "selesai":
        if not reservasi.pembayaran or reservasi.pembayaran.status_pembayaran != "lunas":
            flash(
                "Pembayaran harus berstatus Lunas sebelum layanan ditandai Selesai.",
                "warning",
            )
            return redirect(url_for("kasir.dashboard", status=return_status))

    reservasi.status_reservasi = status_baru
    db.session.commit()
    flash(
        f"Status reservasi {reservasi.kode_booking} diubah menjadi '{status_baru.title()}'.",
        "success",
    )
    return redirect(url_for("kasir.dashboard", status=return_status))


@kasir_bp.route("/reservasi/<int:id_reservasi>/struk")
@roles_required("kasir", "admin")
def cetak_struk(id_reservasi):
    reservasi = db.get_or_404(Reservasi, id_reservasi)
    waktu_cetak = datetime.now().strftime("%d-%m-%Y %H:%M WIB")
    return render_template(
        "kasir/struk.html",
        reservasi=reservasi,
        waktu_cetak=waktu_cetak,
        res_badges=STATUS_RESERVASI_BADGE,
        pay_badges=STATUS_PEMBAYARAN_BADGE,
    )