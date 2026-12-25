import csv
import io
from datetime import date
from decimal import Decimal, InvalidOperation
from flask import (
    Blueprint,
    Response,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import func
from app.models import Admin, Barber, Layanan, Pembayaran, Reservasi, Ulasan, db
from app.utils.auth import roles_required
from app.utils.helpers import STATUS_PEMBAYARAN_BADGE, STATUS_RESERVASI_BADGE

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _safe_csv_cell(value) -> str:
    """Cegah formula injection saat CSV dibuka di Excel/Spreadsheet."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@"):
        return f"'{text}"
    return text


def _parse_harga(raw_value: str) -> Decimal | None:
    bersih = (raw_value or "").strip().replace(".", "").replace(",", "")
    if not bersih:
        return None
    try:
        nominal = Decimal(bersih)
    except InvalidOperation:
        return None
    if not nominal.is_finite() or nominal < 0:
        return None
    return nominal.quantize(Decimal("0.01"))


def _get_laporan_data(mulai_raw: str | None, selesai_raw: str | None):
    today = date.today()
    default_mulai = today.replace(day=1)

    try:
        tgl_mulai = date.fromisoformat(mulai_raw) if mulai_raw else default_mulai
    except ValueError:
        tgl_mulai = default_mulai

    try:
        tgl_selesai = date.fromisoformat(selesai_raw) if selesai_raw else today
    except ValueError:
        tgl_selesai = today

    if tgl_mulai > tgl_selesai:
        tgl_mulai, tgl_selesai = tgl_selesai, tgl_mulai

    reservasi_list = (
        Reservasi.query.filter(
            Reservasi.tanggal_reservasi >= tgl_mulai,
            Reservasi.tanggal_reservasi <= tgl_selesai,
        )
        .order_by(Reservasi.tanggal_reservasi.desc(), Reservasi.jam_reservasi.desc())
        .all()
    )

    status_counts = {
        "menunggu": 0,
        "terkonfirmasi": 0,
        "diproses": 0,
        "selesai": 0,
        "dibatalkan": 0,
    }
    metode_totals = {
        "qris": Decimal("0.00"),
        "transfer": Decimal("0.00"),
        "tunai": Decimal("0.00"),
    }
    total_pendapatan = Decimal("0.00")
    total_diskon = Decimal("0.00")
    total_refund = Decimal("0.00")
    transaksi_lunas = 0

    for r in reservasi_list:
        if r.status_reservasi in status_counts:
            status_counts[r.status_reservasi] += 1

        if r.pembayaran:
            if r.pembayaran.status_pembayaran == "lunas":
                total_pendapatan += r.pembayaran.jumlah_bayar
                total_diskon += r.pembayaran.nominal_diskon or Decimal("0.00")
                transaksi_lunas += 1
                metode = r.pembayaran.metode_pembayaran
                if metode in metode_totals:
                    metode_totals[metode] += r.pembayaran.jumlah_bayar
            elif r.pembayaran.status_pembayaran == "refund":
                total_refund += r.pembayaran.jumlah_bayar

    ringkasan = {
        "total_reservasi": len(reservasi_list),
        "transaksi_lunas": transaksi_lunas,
        "total_pendapatan": total_pendapatan,
        "total_diskon": total_diskon,
        "total_refund": total_refund,
        "status_counts": status_counts,
        "metode_totals": metode_totals,
    }
    return tgl_mulai, tgl_selesai, reservasi_list, ringkasan


# ---------- Dashboard ----------
@admin_bp.route("/")
@roles_required("admin")
def dashboard():
    total_pendapatan_raw = (
        db.session.query(func.coalesce(func.sum(Pembayaran.jumlah_bayar), 0))
        .filter(Pembayaran.status_pembayaran == "lunas")
        .scalar()
    )
    rata_rating_raw = (
        db.session.query(func.avg(Ulasan.rating))
        .filter(Ulasan.status_tampil.is_(True))
        .scalar()
    )

    stats = {
        "total_pendapatan": Decimal(str(total_pendapatan_raw or 0)),
        "total_reservasi": Reservasi.query.count(),
        "perlu_verifikasi": Pembayaran.query.filter_by(
            status_pembayaran="menunggu_verifikasi"
        ).count(),
        "barber_aktif": Barber.query.filter_by(aktif=True).count(),
        "barber_total": Barber.query.count(),
        "layanan_aktif": Layanan.query.filter_by(aktif=True).count(),
        "layanan_total": Layanan.query.count(),
        "ulasan_tampil": Ulasan.query.filter_by(status_tampil=True).count(),
        "ulasan_total": Ulasan.query.count(),
        "rata_rating": round(float(rata_rating_raw), 1) if rata_rating_raw is not None else 0.0,
        "total_staf": Admin.query.count(),
    }

    reservasi_terbaru = (
        Reservasi.query.order_by(Reservasi.created_at.desc()).limit(5).all()
    )

    return render_template(
        "admin/dashboard.html",
        stats=stats,
        reservasi_terbaru=reservasi_terbaru,
        res_badges=STATUS_RESERVASI_BADGE,
        pay_badges=STATUS_PEMBAYARAN_BADGE,
    )


# ---------- Kelola Barber ----------
@admin_bp.route("/barber")
@roles_required("admin")
def barber_list():
    barber_items = Barber.query.order_by(Barber.id_barber.asc()).all()
    jumlah_reservasi = {b.id_barber: b.reservasi.count() for b in barber_items}
    return render_template(
        "admin/barber.html",
        barber_items=barber_items,
        jumlah_reservasi=jumlah_reservasi,
        edit_item=None,
        form_data={"aktif": True},
    )


@admin_bp.route("/barber/tambah", methods=["POST"])
@roles_required("admin")
def barber_tambah():
    nama = request.form.get("nama", "").strip()
    spesialisasi = request.form.get("spesialisasi", "").strip()
    jadwal_kerja = request.form.get("jadwal_kerja", "").strip()
    aktif = request.form.get("aktif") == "on"

    if not nama or not jadwal_kerja:
        flash("Nama barber dan jadwal kerja wajib diisi.", "danger")
        barber_items = Barber.query.order_by(Barber.id_barber.asc()).all()
        jumlah_reservasi = {b.id_barber: b.reservasi.count() for b in barber_items}
        return render_template(
            "admin/barber.html",
            barber_items=barber_items,
            jumlah_reservasi=jumlah_reservasi,
            edit_item=None,
            form_data={
                "nama": nama,
                "spesialisasi": spesialisasi,
                "jadwal_kerja": jadwal_kerja,
                "aktif": aktif,
            },
        )

    barber = Barber(
        nama=nama,
        spesialisasi=spesialisasi or None,
        jadwal_kerja=jadwal_kerja,
        aktif=aktif,
    )
    db.session.add(barber)
    db.session.commit()
    flash(f"Barber '{nama}' berhasil ditambahkan.", "success")
    return redirect(url_for("admin.barber_list"))


@admin_bp.route("/barber/<int:id_barber>/edit", methods=["GET", "POST"])
@roles_required("admin")
def barber_edit(id_barber):
    barber = db.get_or_404(Barber, id_barber)

    if request.method == "POST":
        nama = request.form.get("nama", "").strip()
        spesialisasi = request.form.get("spesialisasi", "").strip()
        jadwal_kerja = request.form.get("jadwal_kerja", "").strip()
        aktif = request.form.get("aktif") == "on"

        if not nama or not jadwal_kerja:
            flash("Nama barber dan jadwal kerja wajib diisi.", "danger")
            barber_items = Barber.query.order_by(Barber.id_barber.asc()).all()
            jumlah_reservasi = {b.id_barber: b.reservasi.count() for b in barber_items}
            return render_template(
                "admin/barber.html",
                barber_items=barber_items,
                jumlah_reservasi=jumlah_reservasi,
                edit_item=barber,
                form_data={
                    "nama": nama,
                    "spesialisasi": spesialisasi,
                    "jadwal_kerja": jadwal_kerja,
                    "aktif": aktif,
                },
            )

        barber.nama = nama
        barber.spesialisasi = spesialisasi or None
        barber.jadwal_kerja = jadwal_kerja
        barber.aktif = aktif
        db.session.commit()
        flash(f"Data barber '{nama}' berhasil diperbarui.", "success")
        return redirect(url_for("admin.barber_list"))

    barber_items = Barber.query.order_by(Barber.id_barber.asc()).all()
    jumlah_reservasi = {b.id_barber: b.reservasi.count() for b in barber_items}
    return render_template(
        "admin/barber.html",
        barber_items=barber_items,
        jumlah_reservasi=jumlah_reservasi,
        edit_item=barber,
        form_data={
            "nama": barber.nama,
            "spesialisasi": barber.spesialisasi or "",
            "jadwal_kerja": barber.jadwal_kerja,
            "aktif": barber.aktif,
        },
    )


@admin_bp.route("/barber/<int:id_barber>/toggle", methods=["POST"])
@roles_required("admin")
def barber_toggle(id_barber):
    barber = db.get_or_404(Barber, id_barber)
    barber.aktif = not barber.aktif
    db.session.commit()
    status_teks = "diaktifkan" if barber.aktif else "dinonaktifkan"
    flash(f"Barber '{barber.nama}' berhasil {status_teks}.", "info")
    return redirect(url_for("admin.barber_list"))


@admin_bp.route("/barber/<int:id_barber>/hapus", methods=["POST"])
@roles_required("admin")
def barber_hapus(id_barber):
    barber = db.get_or_404(Barber, id_barber)
    if barber.reservasi.count() > 0:
        flash(
            f"Barber '{barber.nama}' sudah memiliki riwayat reservasi. Nonaktifkan saja agar data tetap utuh.",
            "warning",
        )
        return redirect(url_for("admin.barber_list"))

    nama = barber.nama
    db.session.delete(barber)
    db.session.commit()
    flash(f"Barber '{nama}' berhasil dihapus.", "success")
    return redirect(url_for("admin.barber_list"))


# ---------- Kelola Layanan ----------
@admin_bp.route("/layanan")
@roles_required("admin")
def layanan_list():
    layanan_items = Layanan.query.order_by(Layanan.id_layanan.asc()).all()
    jumlah_pakai = {l.id_layanan: l.detail_reservasi.count() for l in layanan_items}
    return render_template(
        "admin/layanan.html",
        layanan_items=layanan_items,
        jumlah_pakai=jumlah_pakai,
        edit_item=None,
        form_data={"durasi_menit": 30, "aktif": True},
    )


@admin_bp.route("/layanan/tambah", methods=["POST"])
@roles_required("admin")
def layanan_tambah():
    nama_layanan = request.form.get("nama_layanan", "").strip()
    deskripsi = request.form.get("deskripsi", "").strip()
    durasi_raw = request.form.get("durasi_menit", "").strip()
    harga_raw = request.form.get("harga", "").strip()
    aktif = request.form.get("aktif") == "on"

    form_data = {
        "nama_layanan": nama_layanan,
        "deskripsi": deskripsi,
        "durasi_menit": durasi_raw,
        "harga": harga_raw,
        "aktif": aktif,
    }

    try:
        durasi_menit = int(durasi_raw)
    except ValueError:
        durasi_menit = 0

    harga = _parse_harga(harga_raw)

    if not nama_layanan or durasi_menit <= 0 or harga is None:
        flash("Isi nama layanan, durasi (menit > 0), dan harga yang valid.", "danger")
        layanan_items = Layanan.query.order_by(Layanan.id_layanan.asc()).all()
        jumlah_pakai = {l.id_layanan: l.detail_reservasi.count() for l in layanan_items}
        return render_template(
            "admin/layanan.html",
            layanan_items=layanan_items,
            jumlah_pakai=jumlah_pakai,
            edit_item=None,
            form_data=form_data,
        )

    layanan = Layanan(
        nama_layanan=nama_layanan,
        deskripsi=deskripsi or None,
        durasi_menit=durasi_menit,
        harga=harga,
        aktif=aktif,
    )
    db.session.add(layanan)
    db.session.commit()
    flash(f"Layanan '{nama_layanan}' berhasil ditambahkan.", "success")
    return redirect(url_for("admin.layanan_list"))


@admin_bp.route("/layanan/<int:id_layanan>/edit", methods=["GET", "POST"])
@roles_required("admin")
def layanan_edit(id_layanan):
    layanan = db.get_or_404(Layanan, id_layanan)

    if request.method == "POST":
        nama_layanan = request.form.get("nama_layanan", "").strip()
        deskripsi = request.form.get("deskripsi", "").strip()
        durasi_raw = request.form.get("durasi_menit", "").strip()
        harga_raw = request.form.get("harga", "").strip()
        aktif = request.form.get("aktif") == "on"

        try:
            durasi_menit = int(durasi_raw)
        except ValueError:
            durasi_menit = 0

        harga = _parse_harga(harga_raw)

        if not nama_layanan or durasi_menit <= 0 or harga is None:
            flash("Isi nama layanan, durasi (menit > 0), dan harga yang valid.", "danger")
            layanan_items = Layanan.query.order_by(Layanan.id_layanan.asc()).all()
            jumlah_pakai = {l.id_layanan: l.detail_reservasi.count() for l in layanan_items}
            return render_template(
                "admin/layanan.html",
                layanan_items=layanan_items,
                jumlah_pakai=jumlah_pakai,
                edit_item=layanan,
                form_data={
                    "nama_layanan": nama_layanan,
                    "deskripsi": deskripsi,
                    "durasi_menit": durasi_raw,
                    "harga": harga_raw,
                    "aktif": aktif,
                },
            )

        layanan.nama_layanan = nama_layanan
        layanan.deskripsi = deskripsi or None
        layanan.durasi_menit = durasi_menit
        layanan.harga = harga
        layanan.aktif = aktif
        db.session.commit()
        flash(f"Layanan '{nama_layanan}' berhasil diperbarui.", "success")
        return redirect(url_for("admin.layanan_list"))

    layanan_items = Layanan.query.order_by(Layanan.id_layanan.asc()).all()
    jumlah_pakai = {l.id_layanan: l.detail_reservasi.count() for l in layanan_items}
    return render_template(
        "admin/layanan.html",
        layanan_items=layanan_items,
        jumlah_pakai=jumlah_pakai,
        edit_item=layanan,
        form_data={
            "nama_layanan": layanan.nama_layanan,
            "deskripsi": layanan.deskripsi or "",
            "durasi_menit": layanan.durasi_menit,
            "harga": int(layanan.harga),
            "aktif": layanan.aktif,
        },
    )


@admin_bp.route("/layanan/<int:id_layanan>/toggle", methods=["POST"])
@roles_required("admin")
def layanan_toggle(id_layanan):
    layanan = db.get_or_404(Layanan, id_layanan)
    layanan.aktif = not layanan.aktif
    db.session.commit()
    status_teks = "diaktifkan" if layanan.aktif else "dinonaktifkan"
    flash(f"Layanan '{layanan.nama_layanan}' berhasil {status_teks}.", "info")
    return redirect(url_for("admin.layanan_list"))


@admin_bp.route("/layanan/<int:id_layanan>/hapus", methods=["POST"])
@roles_required("admin")
def layanan_hapus(id_layanan):
    layanan = db.get_or_404(Layanan, id_layanan)
    if layanan.detail_reservasi.count() > 0:
        flash(
            f"Layanan '{layanan.nama_layanan}' sudah pernah dipesan. Nonaktifkan saja agar riwayat transaksi aman.",
            "warning",
        )
        return redirect(url_for("admin.layanan_list"))

    nama = layanan.nama_layanan
    db.session.delete(layanan)
    db.session.commit()
    flash(f"Layanan '{nama}' berhasil dihapus.", "success")
    return redirect(url_for("admin.layanan_list"))


# ---------- Moderasi Ulasan ----------
@admin_bp.route("/ulasan")
@roles_required("admin")
def ulasan_list():
    status_filter = request.args.get("status", "semua").strip().lower()
    query = Ulasan.query

    if status_filter == "tampil":
        query = query.filter_by(status_tampil=True)
    elif status_filter == "sembunyi":
        query = query.filter_by(status_tampil=False)
    else:
        status_filter = "semua"

    ulasan_items = query.order_by(Ulasan.created_at.desc()).all()
    rata_rating_raw = (
        db.session.query(func.avg(Ulasan.rating))
        .filter(Ulasan.status_tampil.is_(True))
        .scalar()
    )
    rata_rating = round(float(rata_rating_raw), 1) if rata_rating_raw is not None else 0.0

    return render_template(
        "admin/ulasan.html",
        ulasan_items=ulasan_items,
        status_filter=status_filter,
        rata_rating=rata_rating,
    )


@admin_bp.route("/ulasan/<int:id_ulasan>/toggle", methods=["POST"])
@roles_required("admin")
def ulasan_toggle(id_ulasan):
    ulasan = db.get_or_404(Ulasan, id_ulasan)
    ulasan.status_tampil = not ulasan.status_tampil
    db.session.commit()
    status_teks = "ditampilkan di katalog" if ulasan.status_tampil else "disembunyikan"
    flash(f"Ulasan berhasil {status_teks}.", "info")
    return_status = request.form.get("return_status", "semua")
    return redirect(url_for("admin.ulasan_list", status=return_status))


@admin_bp.route("/ulasan/<int:id_ulasan>/hapus", methods=["POST"])
@roles_required("admin")
def ulasan_hapus(id_ulasan):
    ulasan = db.get_or_404(Ulasan, id_ulasan)
    db.session.delete(ulasan)
    db.session.commit()
    flash("Ulasan berhasil dihapus.", "success")
    return_status = request.form.get("return_status", "semua")
    return redirect(url_for("admin.ulasan_list", status=return_status))


# ---------- Kelola Staf (Admin & Kasir) ----------
@admin_bp.route("/staf")
@roles_required("admin")
def staf_list():
    staf_items = Admin.query.order_by(Admin.role.asc(), Admin.id_admin.asc()).all()
    jumlah_verifikasi = {
        s.id_admin: s.pembayaran_diverifikasi.count() for s in staf_items
    }
    return render_template(
        "admin/staf.html",
        staf_items=staf_items,
        jumlah_verifikasi=jumlah_verifikasi,
        edit_item=None,
        form_data={"role": "kasir"},
    )


@admin_bp.route("/staf/tambah", methods=["POST"])
@roles_required("admin")
def staf_tambah():
    nama = request.form.get("nama", "").strip()
    username = request.form.get("username", "").strip().lower()
    role = request.form.get("role", "").strip().lower()
    password = request.form.get("password", "")

    form_data = {"nama": nama, "username": username, "role": role}

    def _render_error(msg):
        flash(msg, "danger")
        staf_items = Admin.query.order_by(Admin.role.asc(), Admin.id_admin.asc()).all()
        jumlah_verifikasi = {
            s.id_admin: s.pembayaran_diverifikasi.count() for s in staf_items
        }
        return render_template(
            "admin/staf.html",
            staf_items=staf_items,
            jumlah_verifikasi=jumlah_verifikasi,
            edit_item=None,
            form_data=form_data,
        )

    if not nama or not username or not password:
        return _render_error("Nama, username, dan password wajib diisi.")
    if " " in username or "@" in username or len(username) < 3:
        return _render_error("Username minimal 3 karakter, tanpa spasi dan tanpa '@'.")
    if role not in ("admin", "kasir"):
        return _render_error("Role harus Admin atau Kasir.")
    if len(password) < 6:
        return _render_error("Password minimal 6 karakter.")
    if Admin.query.filter_by(username=username).first():
        return _render_error(f"Username '{username}' sudah digunakan.")

    akun = Admin(nama=nama, username=username, role=role)
    akun.set_password(password)
    db.session.add(akun)
    db.session.commit()
    flash(f"Akun {role.title()} '{username}' berhasil ditambahkan.", "success")
    return redirect(url_for("admin.staf_list"))


@admin_bp.route("/staf/<int:id_admin>/edit", methods=["GET", "POST"])
@roles_required("admin")
def staf_edit(id_admin):
    staf = db.get_or_404(Admin, id_admin)

    if request.method == "POST":
        nama = request.form.get("nama", "").strip()
        username = request.form.get("username", "").strip().lower()
        role = request.form.get("role", "").strip().lower()
        password = request.form.get("password", "")

        form_data = {"nama": nama, "username": username, "role": role}

        def _render_error(msg):
            flash(msg, "danger")
            staf_items = Admin.query.order_by(Admin.role.asc(), Admin.id_admin.asc()).all()
            jumlah_verifikasi = {
                s.id_admin: s.pembayaran_diverifikasi.count() for s in staf_items
            }
            return render_template(
                "admin/staf.html",
                staf_items=staf_items,
                jumlah_verifikasi=jumlah_verifikasi,
                edit_item=staf,
                form_data=form_data,
            )

        if not nama or not username:
            return _render_error("Nama dan username wajib diisi.")
        if " " in username or "@" in username or len(username) < 3:
            return _render_error("Username minimal 3 karakter, tanpa spasi dan tanpa '@'.")
        if role not in ("admin", "kasir"):
            return _render_error("Role harus Admin atau Kasir.")
        if password and len(password) < 6:
            return _render_error("Password baru minimal 6 karakter.")

        duplikat = Admin.query.filter(
            Admin.username == username, Admin.id_admin != staf.id_admin
        ).first()
        if duplikat:
            return _render_error(f"Username '{username}' sudah digunakan akun lain.")

        if staf.id_admin == session["user_id"] and role != "admin":
            return _render_error("Anda tidak dapat menurunkan role akun yang sedang digunakan.")

        if (
            staf.role == "admin"
            and role != "admin"
            and Admin.query.filter_by(role="admin").count() <= 1
        ):
            return _render_error("Minimal harus ada satu akun Admin aktif.")

        staf.nama = nama
        staf.username = username
        staf.role = role
        if password:
            staf.set_password(password)
        db.session.commit()

        if staf.id_admin == session["user_id"]:
            session["user_nama"] = staf.nama

        flash(f"Akun '{username}' berhasil diperbarui.", "success")
        return redirect(url_for("admin.staf_list"))

    staf_items = Admin.query.order_by(Admin.role.asc(), Admin.id_admin.asc()).all()
    jumlah_verifikasi = {
        s.id_admin: s.pembayaran_diverifikasi.count() for s in staf_items
    }
    return render_template(
        "admin/staf.html",
        staf_items=staf_items,
        jumlah_verifikasi=jumlah_verifikasi,
        edit_item=staf,
        form_data={
            "nama": staf.nama,
            "username": staf.username,
            "role": staf.role,
        },
    )


@admin_bp.route("/staf/<int:id_admin>/hapus", methods=["POST"])
@roles_required("admin")
def staf_hapus(id_admin):
    staf = db.get_or_404(Admin, id_admin)

    if staf.id_admin == session["user_id"]:
        flash("Anda tidak dapat menghapus akun yang sedang digunakan.", "warning")
        return redirect(url_for("admin.staf_list"))

    if staf.role == "admin" and Admin.query.filter_by(role="admin").count() <= 1:
        flash("Minimal harus ada satu akun Admin.", "warning")
        return redirect(url_for("admin.staf_list"))

    if staf.pembayaran_diverifikasi.count() > 0:
        flash(
            f"Akun '{staf.username}' sudah pernah memverifikasi pembayaran. Reset password jika ingin menonaktifkan akses.",
            "warning",
        )
        return redirect(url_for("admin.staf_list"))

    username = staf.username
    db.session.delete(staf)
    db.session.commit()
    flash(f"Akun '{username}' berhasil dihapus.", "success")
    return redirect(url_for("admin.staf_list"))


# ---------- Laporan Transaksi & Pendapatan ----------
@admin_bp.route("/laporan")
@roles_required("admin")
def laporan():
    tgl_mulai, tgl_selesai, reservasi_list, ringkasan = _get_laporan_data(
        request.args.get("mulai"), request.args.get("selesai")
    )
    return render_template(
        "admin/laporan.html",
        tgl_mulai=tgl_mulai,
        tgl_selesai=tgl_selesai,
        reservasi_list=reservasi_list,
        ringkasan=ringkasan,
        res_badges=STATUS_RESERVASI_BADGE,
        pay_badges=STATUS_PEMBAYARAN_BADGE,
    )


@admin_bp.route("/laporan/csv")
@roles_required("admin")
def laporan_csv():
    tgl_mulai, tgl_selesai, reservasi_list, _ = _get_laporan_data(
        request.args.get("mulai"), request.args.get("selesai")
    )

    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output)
    writer.writerow(
        [
            "Kode Booking",
            "Tanggal",
            "Jam",
            "Pelanggan",
            "Barber",
            "Layanan",
            "Status Reservasi",
            "Metode Bayar",
            "Status Bayar",
            "Total Layanan",
            "Promo",
            "Diskon",
            "Jumlah Bayar",
            "Verifikator",
        ]
    )

    for r in reservasi_list:
        layanan_str = "; ".join(d.layanan.nama_layanan for d in r.details if d.layanan)
        pay = r.pembayaran
        writer.writerow(
            [
                _safe_csv_cell(r.kode_booking),
                r.tanggal_reservasi.strftime("%Y-%m-%d"),
                r.jam_reservasi.strftime("%H:%M"),
                _safe_csv_cell(r.pelanggan.nama),
                _safe_csv_cell(r.barber.nama),
                _safe_csv_cell(layanan_str),
                r.status_reservasi,
                pay.metode_pembayaran if pay else "-",
                pay.status_pembayaran if pay else "belum_dibayar",
                int(r.total_harga),
                _safe_csv_cell(pay.kode_promo if pay and pay.kode_promo else "-"),
                int(pay.nominal_diskon) if pay and pay.nominal_diskon else 0,
                int(pay.jumlah_bayar) if pay else 0,
                _safe_csv_cell(pay.verifikator.nama if pay and pay.verifikator else "-"),
            ]
        )

    filename = f"laporan_barbershop_{tgl_mulai.isoformat()}_{tgl_selesai.isoformat()}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )