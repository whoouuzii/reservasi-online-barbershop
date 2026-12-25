from datetime import date, datetime
from decimal import Decimal
from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from sqlalchemy import or_
from app.models import Pembayaran, Pelanggan, Reservasi, db, utc_now
from app.utils.auth import roles_required
from app.utils.helpers import STATUS_PEMBAYARAN_BADGE, STATUS_RESERVASI_BADGE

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
    status_filter = _clean_tab(request.args.get("status"))
    q = request.args.get("q", "").strip()
    tanggal_str = request.args.get("tanggal", "").strip()

    today = date.today()
    stats = {
        "verifikasi": Pembayaran.query.filter_by(
            status_pembayaran="menunggu_verifikasi"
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
        ).filter(Pembayaran.status_pembayaran == "menunggu_verifikasi")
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
    )


@kasir_bp.route("/pembayaran/<int:id_pembayaran>/verifikasi", methods=["POST"])
@roles_required("kasir", "admin")
def verifikasi_pembayaran(id_pembayaran):
    pay = db.get_or_404(Pembayaran, id_pembayaran)
    reservasi = pay.reservasi
    aksi = request.form.get("aksi", "").strip().lower()
    return_status = _clean_tab(request.form.get("return_status"))

    if aksi == "terima":
        if reservasi.status_reservasi == "dibatalkan":
            flash("Reservasi yang sudah dibatalkan tidak bisa dilunasi.", "warning")
        elif pay.status_pembayaran != "menunggu_verifikasi":
            flash("Pembayaran ini sudah pernah diproses.", "info")
        else:
            pay.status_pembayaran = "lunas"
            pay.diverifikasi_oleh = session["user_id"]
            pay.tanggal_bayar = utc_now()
            if reservasi.status_reservasi == "menunggu":
                reservasi.status_reservasi = "terkonfirmasi"
            db.session.commit()
            flash(
                f"Pembayaran {reservasi.kode_booking} diverifikasi (Lunas).",
                "success",
            )
    elif aksi == "tolak":
        if pay.status_pembayaran != "menunggu_verifikasi":
            flash("Pembayaran ini sudah pernah diproses.", "info")
        else:
            pay.status_pembayaran = "ditolak"
            pay.diverifikasi_oleh = session["user_id"]
            db.session.commit()
            flash(
                f"Pembayaran {reservasi.kode_booking} ditolak. Pelanggan dapat membayar ulang.",
                "warning",
            )
    elif aksi == "refund":
        if reservasi.status_reservasi != "dibatalkan" or pay.status_pembayaran != "lunas":
            flash("Refund hanya berlaku untuk reservasi dibatalkan yang sudah lunas.", "warning")
        else:
            pay.status_pembayaran = "refund"
            pay.diverifikasi_oleh = session["user_id"]
            db.session.commit()
            flash(f"Status pembayaran {reservasi.kode_booking} diubah menjadi Refund.", "info")
    else:
        flash("Aksi verifikasi tidak valid.", "danger")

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