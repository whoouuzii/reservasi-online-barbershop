from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import secrets
from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from app.models import (
    Barber,
    DetailReservasi,
    Layanan,
    Pembayaran,
    Reservasi,
    Ulasan,
    db,
    utc_now,
)
from app.routes.payment import get_midtrans_method_map
from app.utils.auth import roles_required
from app.utils.helpers import (
    STATUS_PEMBAYARAN_BADGE,
    STATUS_RESERVASI_BADGE,
    allowed_file,
    auto_expire_reservasi,
    cek_ketersediaan_jadwal,
    generate_jam_operasional,
    generate_kode_booking,
    get_promo_dict,
    hitung_diskon,
    increment_promo_usage,
)

pelanggan_bp = Blueprint("pelanggan", __name__)


@pelanggan_bp.route("/katalog")
def katalog():
    layanan_list = Layanan.query.filter_by(aktif=True).order_by(Layanan.id_layanan.asc()).all()
    barber_list = Barber.query.filter_by(aktif=True).order_by(Barber.id_barber.asc()).all()
    ulasan_list = (
        Ulasan.query.filter_by(status_tampil=True)
        .order_by(Ulasan.created_at.desc())
        .limit(6)
        .all()
    )
    return render_template(
        "pelanggan/katalog.html",
        layanan_list=layanan_list,
        barber_list=barber_list,
        ulasan_list=ulasan_list,
    )


@pelanggan_bp.route("/api/slot-tersedia")
def api_slot_tersedia():
    """API daftar slot jam (tersedia / sudah terisi) untuk kapster & tanggal tertentu."""
    auto_expire_reservasi()
    jam_list = generate_jam_operasional()
    barber_raw = request.args.get("id_barber", "").strip()
    tanggal_str = request.args.get("tanggal", "").strip()
    durasi_raw = request.args.get("durasi", "30").strip()
    exclude_raw = request.args.get("exclude", "").strip()

    try:
        durasi = max(15, int(durasi_raw))
    except ValueError:
        durasi = 30
    exclude_id = int(exclude_raw) if exclude_raw.isdigit() else None

    if not barber_raw.isdigit() or not tanggal_str:
        return jsonify({"slots": [{"jam": j, "tersedia": True, "alasan": ""} for j in jam_list]})

    try:
        id_barber = int(barber_raw)
        tanggal = date.fromisoformat(tanggal_str)
    except ValueError:
        return jsonify({"slots": []})

    now = datetime.now()
    slots = []
    for j in jam_list:
        jam_obj = datetime.strptime(j, "%H:%M").time()
        if datetime.combine(tanggal, jam_obj) < now:
            slots.append({"jam": j, "tersedia": False, "alasan": "Lewat"})
            continue
        tersedia, _ = cek_ketersediaan_jadwal(
            id_barber, tanggal, jam_obj, durasi_menit=durasi, exclude_reservasi_id=exclude_id
        )
        slots.append({"jam": j, "tersedia": tersedia, "alasan": "Terisi" if not tersedia else ""})
    return jsonify({"slots": slots})


@pelanggan_bp.route("/reservasi/buat", methods=["GET", "POST"])
@roles_required("pelanggan")
def buat_reservasi():
    auto_expire_reservasi()
    layanan_list = Layanan.query.filter_by(aktif=True).order_by(Layanan.id_layanan.asc()).all()
    barber_list = Barber.query.filter_by(aktif=True).order_by(Barber.id_barber.asc()).all()
    jam_list = generate_jam_operasional()
    today_iso = date.today().isoformat()

    if request.method == "POST":
        raw_layanan_ids = request.form.getlist("layanan_ids")
        barber_raw = request.form.get("id_barber", "")
        tanggal_str = request.form.get("tanggal_reservasi", "").strip()
        jam_str = request.form.get("jam_reservasi", "").strip()
        catatan = request.form.get("catatan", "").strip()

        layanan_ids = []
        for item in raw_layanan_ids:
            try:
                val = int(item)
                if val not in layanan_ids:
                    layanan_ids.append(val)
            except ValueError:
                pass

        form_data = {
            "layanan_ids": layanan_ids,
            "id_barber": barber_raw,
            "tanggal_reservasi": tanggal_str,
            "jam_reservasi": jam_str,
            "catatan": catatan,
        }

        if not layanan_ids:
            flash("Pilih minimal satu layanan.", "danger")
            return render_template(
                "pelanggan/reservasi_form.html",
                layanan_list=layanan_list,
                barber_list=barber_list,
                jam_list=jam_list,
                today_iso=today_iso,
                form_data=form_data,
            )

        layanan_terpilih = Layanan.query.filter(
            Layanan.id_layanan.in_(layanan_ids), Layanan.aktif.is_(True)
        ).all()
        if not layanan_terpilih:
            flash("Layanan yang dipilih tidak tersedia.", "danger")
            return render_template(
                "pelanggan/reservasi_form.html",
                layanan_list=layanan_list,
                barber_list=barber_list,
                jam_list=jam_list,
                today_iso=today_iso,
                form_data=form_data,
            )

        try:
            barber = Barber.query.filter_by(id_barber=int(barber_raw), aktif=True).first()
        except ValueError:
            barber = None
        if not barber:
            flash("Pilih barber yang tersedia.", "danger")
            return render_template(
                "pelanggan/reservasi_form.html",
                layanan_list=layanan_list,
                barber_list=barber_list,
                jam_list=jam_list,
                today_iso=today_iso,
                form_data=form_data,
            )

        try:
            tanggal = date.fromisoformat(tanggal_str)
            if jam_str not in jam_list:
                raise ValueError("Jam di luar operasional")
            jam = datetime.strptime(jam_str, "%H:%M").time()
        except ValueError:
            flash("Tanggal atau jam reservasi tidak valid.", "danger")
            return render_template(
                "pelanggan/reservasi_form.html",
                layanan_list=layanan_list,
                barber_list=barber_list,
                jam_list=jam_list,
                today_iso=today_iso,
                form_data=form_data,
            )

        if datetime.combine(tanggal, jam) < datetime.now():
            flash("Waktu reservasi tidak boleh berada di masa lalu.", "danger")
            return render_template(
                "pelanggan/reservasi_form.html",
                layanan_list=layanan_list,
                barber_list=barber_list,
                jam_list=jam_list,
                today_iso=today_iso,
                form_data=form_data,
            )

        total_durasi = sum(l.durasi_menit for l in layanan_terpilih)
        total_harga = sum((l.harga for l in layanan_terpilih), Decimal("0.00"))

        # <<include>> Cek Ketersediaan Jadwal
        tersedia, pesan_bentrok = cek_ketersediaan_jadwal(
            barber.id_barber, tanggal, jam, durasi_menit=total_durasi
        )
        if not tersedia:
            flash(pesan_bentrok, "warning")
            return render_template(
                "pelanggan/reservasi_form.html",
                layanan_list=layanan_list,
                barber_list=barber_list,
                jam_list=jam_list,
                today_iso=today_iso,
                form_data=form_data,
            )

        reservasi = Reservasi(
            kode_booking=generate_kode_booking(),
            id_pelanggan=session["user_id"],
            id_barber=barber.id_barber,
            tanggal_reservasi=tanggal,
            jam_reservasi=jam,
            total_harga=total_harga,
            status_reservasi="menunggu",
            catatan=catatan or None,
        )
        db.session.add(reservasi)
        db.session.flush()

        for layanan in layanan_terpilih:
            db.session.add(
                DetailReservasi(
                    id_reservasi=reservasi.id_reservasi,
                    id_layanan=layanan.id_layanan,
                    harga_saat_pesan=layanan.harga,
                )
            )

        db.session.commit()
        flash(
            f"Reservasi berhasil dibuat dengan kode {reservasi.kode_booking}.",
            "success",
        )
        return redirect(url_for("pelanggan.riwayat"))

    selected_layanan = []
    layanan_param = request.args.get("layanan", "")
    if layanan_param.isdigit():
        selected_layanan.append(int(layanan_param))

    return render_template(
        "pelanggan/reservasi_form.html",
        layanan_list=layanan_list,
        barber_list=barber_list,
        jam_list=jam_list,
        today_iso=today_iso,
        form_data={
            "layanan_ids": selected_layanan,
            "id_barber": request.args.get("barber", ""),
            "tanggal_reservasi": today_iso,
            "jam_reservasi": "",
            "catatan": "",
        },
    )


@pelanggan_bp.route("/reservasi/<int:id_reservasi>/reschedule", methods=["GET", "POST"])
@roles_required("pelanggan")
def reschedule_reservasi(id_reservasi):
    reservasi = Reservasi.query.filter_by(
        id_reservasi=id_reservasi, id_pelanggan=session["user_id"]
    ).first_or_404()

    if reservasi.status_reservasi not in ("menunggu", "terkonfirmasi"):
        flash("Hanya reservasi berstatus Menunggu atau Terkonfirmasi yang bisa diubah jadwalnya.", "warning")
        return redirect(url_for("pelanggan.riwayat"))

    jam_list = generate_jam_operasional()
    barber_list = Barber.query.filter_by(aktif=True).order_by(Barber.id_barber.asc()).all()
    today_iso = date.today().isoformat()
    total_durasi = sum(d.layanan.durasi_menit for d in reservasi.details if d.layanan) or 30

    if request.method == "POST":
        barber_raw = request.form.get("id_barber", str(reservasi.id_barber)).strip()
        tanggal_str = request.form.get("tanggal_reservasi", "").strip()
        jam_str = request.form.get("jam_reservasi", "").strip()

        try:
            barber = Barber.query.filter_by(id_barber=int(barber_raw), aktif=True).first()
        except ValueError:
            barber = None
        if not barber:
            flash("Pilih kapster yang valid.", "danger")
            return render_template(
                "pelanggan/reschedule.html",
                reservasi=reservasi,
                barber_list=barber_list,
                jam_list=jam_list,
                today_iso=today_iso,
                total_durasi=total_durasi,
            )

        try:
            tanggal = date.fromisoformat(tanggal_str)
            if jam_str not in jam_list:
                raise ValueError("Jam di luar operasional")
            jam = datetime.strptime(jam_str, "%H:%M").time()
        except ValueError:
            flash("Tanggal atau jam baru tidak valid.", "danger")
            return render_template(
                "pelanggan/reschedule.html",
                reservasi=reservasi,
                barber_list=barber_list,
                jam_list=jam_list,
                today_iso=today_iso,
                total_durasi=total_durasi,
            )

        if datetime.combine(tanggal, jam) < datetime.now():
            flash("Jadwal baru tidak boleh berada di masa lalu.", "danger")
            return render_template(
                "pelanggan/reschedule.html",
                reservasi=reservasi,
                barber_list=barber_list,
                jam_list=jam_list,
                today_iso=today_iso,
                total_durasi=total_durasi,
            )

        tersedia, pesan_bentrok = cek_ketersediaan_jadwal(
            barber.id_barber,
            tanggal,
            jam,
            durasi_menit=total_durasi,
            exclude_reservasi_id=reservasi.id_reservasi,
        )
        if not tersedia:
            flash(pesan_bentrok, "warning")
            return render_template(
                "pelanggan/reschedule.html",
                reservasi=reservasi,
                barber_list=barber_list,
                jam_list=jam_list,
                today_iso=today_iso,
                total_durasi=total_durasi,
            )

        reservasi.id_barber = barber.id_barber
        reservasi.tanggal_reservasi = tanggal
        reservasi.jam_reservasi = jam
        db.session.commit()
        flash(
            f"Jadwal {reservasi.kode_booking} berhasil dipindahkan ke {tanggal.strftime('%d-%m-%Y')} pukul {jam.strftime('%H:%M')} WIB.",
            "success",
        )
        return redirect(url_for("pelanggan.riwayat"))

    return render_template(
        "pelanggan/reschedule.html",
        reservasi=reservasi,
        barber_list=barber_list,
        jam_list=jam_list,
        today_iso=today_iso,
        total_durasi=total_durasi,
    )


@pelanggan_bp.route("/riwayat")
@roles_required("pelanggan")
def riwayat():
    auto_expire_reservasi()
    status_filter = request.args.get("status", "semua").strip().lower()
    valid_statuses = set(STATUS_RESERVASI_BADGE.keys())

    query = Reservasi.query.filter_by(id_pelanggan=session["user_id"])
    if status_filter in valid_statuses:
        query = query.filter_by(status_reservasi=status_filter)
    else:
        status_filter = "semua"

    reservasi_list = query.order_by(Reservasi.created_at.desc()).all()
    return render_template(
        "pelanggan/riwayat.html",
        reservasi_list=reservasi_list,
        status_filter=status_filter,
        res_badges=STATUS_RESERVASI_BADGE,
        pay_badges=STATUS_PEMBAYARAN_BADGE,
        mt_methods=get_midtrans_method_map(),
    )


@pelanggan_bp.route("/reservasi/<int:id_reservasi>/pembayaran", methods=["GET", "POST"])
@roles_required("pelanggan")
def pembayaran(id_reservasi):
    reservasi = Reservasi.query.filter_by(
        id_reservasi=id_reservasi, id_pelanggan=session["user_id"]
    ).first_or_404()

    if reservasi.status_reservasi == "dibatalkan":
        flash("Reservasi yang sudah dibatalkan tidak dapat dibayar.", "warning")
        return redirect(url_for("pelanggan.riwayat"))

    if reservasi.pembayaran and reservasi.pembayaran.status_pembayaran != "ditolak":
        if (
            reservasi.pembayaran.status_pembayaran == "menunggu_verifikasi"
            and reservasi.pembayaran.bukti_bayar
            and reservasi.pembayaran.bukti_bayar.startswith("MT-")
        ):
            return redirect(
                url_for("payment.detail_midtrans", id_reservasi=reservasi.id_reservasi)
            )
        if (
            reservasi.pembayaran.status_pembayaran == "menunggu_verifikasi"
            and reservasi.pembayaran.metode_pembayaran in ("qris", "transfer")
            and not reservasi.pembayaran.bukti_bayar
        ):
            return redirect(
                url_for("pelanggan.gateway_simulasi", id_reservasi=reservasi.id_reservasi)
            )
        flash("Pembayaran untuk reservasi ini sudah tercatat.", "info")
        return redirect(url_for("pelanggan.riwayat"))

    if request.method == "POST":
        metode = request.form.get("metode_pembayaran", "").strip().lower()
        kode_promo = request.form.get("kode_promo", "").strip().upper()
        aksi = request.form.get("aksi", "manual").strip().lower()
        file_bukti = request.files.get("bukti_bayar")

        form_data = {"metode_pembayaran": metode, "kode_promo": kode_promo}

        if metode not in ("transfer", "qris", "tunai"):
            flash("Pilih metode pembayaran yang valid.", "danger")
            return render_template(
                "pelanggan/pembayaran.html",
                reservasi=reservasi,
                promo_list=get_promo_dict(aktif_saja=True),
                form_data=form_data,
            )

        # <<extend>> Input Kode Promo
        diskon, kode_valid, promo_err = hitung_diskon(reservasi.total_harga, kode_promo)
        if promo_err:
            flash(promo_err, "danger")
            return render_template(
                "pelanggan/pembayaran.html",
                reservasi=reservasi,
                promo_list=get_promo_dict(aktif_saja=True),
                form_data=form_data,
            )

        jumlah_bayar = max(Decimal("0.00"), reservasi.total_harga - diskon)

        # Mode Simulasi Payment Gateway (tanpa upload bukti manual)
        if aksi == "gateway":
            if metode not in ("qris", "transfer"):
                flash("Payment gateway hanya tersedia untuk QRIS atau Transfer.", "warning")
                return render_template(
                    "pelanggan/pembayaran.html",
                    reservasi=reservasi,
                    promo_list=get_promo_dict(aktif_saja=True),
                    form_data=form_data,
                )

            if reservasi.pembayaran:
                bukti_lama = reservasi.pembayaran.bukti_bayar
                if bukti_lama and not bukti_lama.startswith("SIM-PG-"):
                    upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
                    (upload_dir / Path(bukti_lama).name).unlink(missing_ok=True)

                pay = reservasi.pembayaran
                pay.metode_pembayaran = metode
                pay.kode_promo = kode_valid
                pay.nominal_diskon = diskon
                pay.jumlah_bayar = jumlah_bayar
                pay.bukti_bayar = None
                pay.status_pembayaran = "menunggu_verifikasi"
                pay.diverifikasi_oleh = None
                pay.tanggal_bayar = utc_now()
            else:
                pay = Pembayaran(
                    id_reservasi=reservasi.id_reservasi,
                    metode_pembayaran=metode,
                    kode_promo=kode_valid,
                    nominal_diskon=diskon,
                    jumlah_bayar=jumlah_bayar,
                    bukti_bayar=None,
                    status_pembayaran="menunggu_verifikasi",
                )
                db.session.add(pay)

            db.session.commit()
            return redirect(
                url_for("pelanggan.gateway_simulasi", id_reservasi=reservasi.id_reservasi)
            )

        # Mode Manual (upload bukti untuk verifikasi Kasir / bayar tunai)
        has_file = bool(file_bukti and file_bukti.filename)
        if metode in ("transfer", "qris") and not has_file:
            flash("Unggah bukti pembayaran untuk metode manual, atau pilih tombol Gateway.", "danger")
            return render_template(
                "pelanggan/pembayaran.html",
                reservasi=reservasi,
                promo_list=get_promo_dict(aktif_saja=True),
                form_data=form_data,
            )

        filename_baru = None
        if has_file:
            allowed_ext = current_app.config["ALLOWED_EXTENSIONS"]
            if not allowed_file(file_bukti.filename, allowed_ext):
                flash("Format bukti bayar harus PNG, JPG, JPEG, atau WEBP.", "danger")
                return render_template(
                    "pelanggan/pembayaran.html",
                    reservasi=reservasi,
                    promo_list=get_promo_dict(aktif_saja=True),
                    form_data=form_data,
                )

            ext = file_bukti.filename.rsplit(".", 1)[1].lower()
            filename_baru = f"bukti_{reservasi.kode_booking}_{secrets.token_hex(4)}.{ext}"
            upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
            upload_dir.mkdir(parents=True, exist_ok=True)
            file_bukti.save(upload_dir / filename_baru)

        if reservasi.pembayaran:
            bukti_lama = reservasi.pembayaran.bukti_bayar
            if bukti_lama and not bukti_lama.startswith("SIM-PG-") and filename_baru:
                upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
                (upload_dir / Path(bukti_lama).name).unlink(missing_ok=True)

            pay = reservasi.pembayaran
            pay.metode_pembayaran = metode
            pay.kode_promo = kode_valid
            pay.nominal_diskon = diskon
            pay.jumlah_bayar = jumlah_bayar
            pay.bukti_bayar = filename_baru
            pay.status_pembayaran = "menunggu_verifikasi"
            pay.diverifikasi_oleh = None
            pay.tanggal_bayar = utc_now()
        else:
            pay = Pembayaran(
                id_reservasi=reservasi.id_reservasi,
                metode_pembayaran=metode,
                kode_promo=kode_valid,
                nominal_diskon=diskon,
                jumlah_bayar=jumlah_bayar,
                bukti_bayar=filename_baru,
                status_pembayaran="menunggu_verifikasi",
            )
            db.session.add(pay)

        increment_promo_usage(kode_valid)
        db.session.commit()
        if metode == "tunai":
            flash("Pilihan bayar tunai dicatat. Silakan bayar langsung di kasir.", "success")
        else:
            flash("Pembayaran dikirim dan sedang menunggu verifikasi kasir.", "success")
        return redirect(url_for("pelanggan.riwayat"))

    form_data = {
        "metode_pembayaran": (
            reservasi.pembayaran.metode_pembayaran if reservasi.pembayaran else "qris"
        ),
        "kode_promo": (
            reservasi.pembayaran.kode_promo or "" if reservasi.pembayaran else ""
        ),
    }
    return render_template(
        "pelanggan/pembayaran.html",
        reservasi=reservasi,
        promo_list=get_promo_dict(aktif_saja=True),
        form_data=form_data,
    )


@pelanggan_bp.route("/reservasi/<int:id_reservasi>/gateway", methods=["GET", "POST"])
@roles_required("pelanggan")
def gateway_simulasi(id_reservasi):
    reservasi = Reservasi.query.filter_by(
        id_reservasi=id_reservasi, id_pelanggan=session["user_id"]
    ).first_or_404()

    pay = reservasi.pembayaran
    if (
        reservasi.status_reservasi == "dibatalkan"
        or not pay
        or pay.status_pembayaran != "menunggu_verifikasi"
        or pay.metode_pembayaran not in ("qris", "transfer")
        or pay.bukti_bayar
    ):
        flash("Sesi payment gateway tidak aktif untuk reservasi ini.", "warning")
        return redirect(url_for("pelanggan.riwayat"))

    if request.method == "POST":
        hasil = request.form.get("hasil", "").strip().lower()

        if hasil == "sukses":
            pay.status_pembayaran = "lunas"
            pay.bukti_bayar = f"SIM-PG-{reservasi.kode_booking}-{secrets.token_hex(2).upper()}"
            pay.tanggal_bayar = utc_now()
            if reservasi.status_reservasi == "menunggu":
                reservasi.status_reservasi = "terkonfirmasi"
            db.session.commit()
            flash(
                "Pembayaran berhasil! Silakan datang tepat waktu.",
                "success",
            )
            return redirect(url_for("pelanggan.riwayat", status="terkonfirmasi"))

        if hasil == "gagal":
            pay.status_pembayaran = "ditolak"
            pay.bukti_bayar = None
            db.session.commit()
            flash(
                "Simulasi pembayaran gagal/ditolak. Anda dapat mencoba bayar ulang.",
                "danger",
            )
            return redirect(url_for("pelanggan.riwayat"))

        if hasil == "batal":
            db.session.delete(pay)
            db.session.commit()
            flash("Sesi gateway dibatalkan. Silakan pilih metode pembayaran lain.", "info")
            return redirect(
                url_for("pelanggan.pembayaran", id_reservasi=reservasi.id_reservasi)
            )

        flash("Aksi simulasi tidak valid.", "danger")
        return redirect(
            url_for("pelanggan.gateway_simulasi", id_reservasi=reservasi.id_reservasi)
        )

    va_number = f"8808{reservasi.id_reservasi:04d}{reservasi.id_pelanggan:04d}90"
    return render_template(
        "pelanggan/gateway_simulasi.html",
        reservasi=reservasi,
        pembayaran=pay,
        va_number=va_number,
    )


@pelanggan_bp.route("/reservasi/<int:id_reservasi>/batal", methods=["POST"])
@roles_required("pelanggan")
def batalkan_reservasi(id_reservasi):
    reservasi = Reservasi.query.filter_by(
        id_reservasi=id_reservasi, id_pelanggan=session["user_id"]
    ).first_or_404()

    if reservasi.status_reservasi not in ("menunggu", "terkonfirmasi"):
        flash("Reservasi yang sudah diproses atau selesai tidak dapat dibatalkan.", "warning")
        return redirect(url_for("pelanggan.riwayat"))

    alasan = request.form.get("alasan_batal", "").strip()
    if not alasan:
        flash("Alasan pembatalan wajib diisi.", "danger")
        return redirect(url_for("pelanggan.riwayat"))

    if len(alasan) > 255:
        flash("Alasan pembatalan maksimal 255 karakter.", "danger")
        return redirect(url_for("pelanggan.riwayat"))

    reservasi.status_reservasi = "dibatalkan"
    reservasi.alasan_batal = alasan

    pesan = f"Reservasi {reservasi.kode_booking} berhasil dibatalkan."
    if reservasi.pembayaran and reservasi.pembayaran.status_pembayaran == "lunas":
        reservasi.pembayaran.status_pembayaran = "refund"
        pesan += " Status pembayaran diubah menjadi Refund."

    db.session.commit()
    flash(pesan, "info")
    return redirect(url_for("pelanggan.riwayat", status="dibatalkan"))


@pelanggan_bp.route("/reservasi/<int:id_reservasi>/ulasan", methods=["GET", "POST"])
@roles_required("pelanggan")
def beri_ulasan(id_reservasi):
    reservasi = Reservasi.query.filter_by(
        id_reservasi=id_reservasi, id_pelanggan=session["user_id"]
    ).first_or_404()

    if reservasi.status_reservasi != "selesai":
        flash("Ulasan hanya dapat diberikan setelah layanan selesai.", "warning")
        return redirect(url_for("pelanggan.riwayat"))

    if reservasi.ulasan:
        flash("Anda sudah memberikan ulasan untuk reservasi ini.", "info")
        return redirect(url_for("pelanggan.riwayat"))

    if request.method == "POST":
        rating_raw = request.form.get("rating", "")
        komentar = request.form.get("komentar", "").strip()

        try:
            rating = int(rating_raw)
        except ValueError:
            rating = 0

        if rating < 1 or rating > 5:
            flash("Pilih rating antara 1 sampai 5 bintang.", "danger")
            return render_template(
                "pelanggan/ulasan.html",
                reservasi=reservasi,
                rating=rating_raw,
                komentar=komentar,
            )

        ulasan = Ulasan(
            id_reservasi=reservasi.id_reservasi,
            id_pelanggan=session["user_id"],
            rating=rating,
            komentar=komentar or None,
            status_tampil=True,
        )
        db.session.add(ulasan)
        db.session.commit()

        flash("Terima kasih! Ulasan Anda berhasil disimpan.", "success")
        return redirect(url_for("pelanggan.riwayat", status="selesai"))

    return render_template(
        "pelanggan/ulasan.html",
        reservasi=reservasi,
        rating="5",
        komentar="",
    )