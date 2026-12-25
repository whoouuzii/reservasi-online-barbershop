import base64
import calendar
import csv
import io
import secrets
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from app.models import Admin, PengaturanBarber, Presensi, db
from app.utils.auth import roles_required
from app.utils.helpers import get_pengaturan_barber, hitung_jarak_meter

presensi_bp = Blueprint("presensi", __name__, url_prefix="/presensi")

MAX_FOTO_BYTES = 3 * 1024 * 1024  # 3 MB


def _safe_csv_cell(value) -> str:
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text}"
    return text


def _decode_camera_foto(data_url: str) -> tuple[bytes | None, str | None, str | None]:
    """Decode foto kamera real-time (base64 JPEG/PNG/WEBP) dan validasi magic bytes."""
    raw = (data_url or "").strip()
    if not raw.startswith("data:image/") or ";base64," not in raw:
        return None, None, "Foto wajib diambil langsung dari kamera real-time."

    header, b64_part = raw.split(";base64,", 1)
    mime = header.replace("data:", "").strip().lower()
    if mime not in ("image/jpeg", "image/jpg", "image/png", "image/webp"):
        return None, None, "Format foto kamera tidak didukung."

    try:
        img_bytes = base64.b64decode(b64_part, validate=True)
    except (ValueError, base64.binascii.Error):
        return None, None, "Data foto kamera rusak. Silakan ambil ulang."

    if not img_bytes or len(img_bytes) < 500:
        return None, None, "Foto kamera kosong atau terlalu kecil. Silakan ambil ulang."
    if len(img_bytes) > MAX_FOTO_BYTES:
        return None, None, "Ukuran foto melebihi batas 3 MB."

    if img_bytes.startswith(b"\xff\xd8\xff"):
        return img_bytes, "jpg", None
    if img_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return img_bytes, "png", None
    if img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
        return img_bytes, "webp", None
    return None, None, "File gambar kamera tidak valid."


def _hitung_rentang(periode: str, ref_str: str | None) -> tuple[str, date, date, str]:
    """Hitung tanggal mulai & selesai untuk rekap mingguan atau bulanan."""
    today = date.today()
    periode_clean = (periode or "mingguan").strip().lower()
    if periode_clean not in ("mingguan", "bulanan"):
        periode_clean = "mingguan"

    if periode_clean == "bulanan":
        if ref_str:
            try:
                parts = ref_str.split("-")
                tahun, bulan = int(parts[0]), int(parts[1])
                last_day = calendar.monthrange(tahun, bulan)[1]
                start = date(tahun, bulan, 1)
                end = date(tahun, bulan, last_day)
                return "bulanan", start, end, f"{tahun:04d}-{bulan:02d}"
            except (ValueError, IndexError):
                pass
        last_day = calendar.monthrange(today.year, today.month)[1]
        start = date(today.year, today.month, 1)
        end = date(today.year, today.month, last_day)
        return "bulanan", start, end, f"{today.year:04d}-{today.month:02d}"

    # Mingguan (Senin - Minggu)
    ref_date = today
    if ref_str:
        try:
            ref_date = date.fromisoformat(ref_str)
        except ValueError:
            ref_date = today
    start = ref_date - timedelta(days=ref_date.weekday())
    end = start + timedelta(days=6)
    return "mingguan", start, end, ref_date.isoformat()


def _bangun_rekap(
    start: date, end: date, filter_admin_id: int | None
) -> tuple[list[dict], dict]:
    query = Presensi.query.filter(Presensi.tanggal >= start, Presensi.tanggal <= end)
    if filter_admin_id:
        query = query.filter(Presensi.id_admin == filter_admin_id)
    records = query.order_by(Presensi.tanggal.desc(), Presensi.waktu.asc()).all()

    grouped: dict[tuple[date, int], dict] = {}
    for rec in records:
        key = (rec.tanggal, rec.id_admin)
        if key not in grouped:
            grouped[key] = {
                "tanggal": rec.tanggal,
                "admin": rec.admin,
                "masuk": None,
                "pulang": None,
                "durasi_teks": "-",
                "status": "Belum Lengkap",
                "status_class": "warning text-dark",
            }
        if rec.jenis == "masuk":
            grouped[key]["masuk"] = rec
        elif rec.jenis == "pulang":
            grouped[key]["pulang"] = rec

    rows = sorted(
        grouped.values(),
        key=lambda r: (r["tanggal"], r["admin"].nama if r["admin"] else ""),
        reverse=True,
    )

    total_hadir = len(rows)
    lengkap = 0
    hanya_masuk = 0
    jarak_values: list[float] = []
    total_menit_kerja = 0

    for row in rows:
        m = row["masuk"]
        p = row["pulang"]
        if m:
            jarak_values.append(float(m.jarak_meter))
        if p:
            jarak_values.append(float(p.jarak_meter))

        if m and p:
            lengkap += 1
            row["status"] = "Hadir Lengkap"
            row["status_class"] = "success"
            w_masuk = m.waktu.replace(tzinfo=None)
            w_pulang = p.waktu.replace(tzinfo=None)
            selisih = max(0, int((w_pulang - w_masuk).total_seconds() // 60))
            total_menit_kerja += selisih
            jam, menit = divmod(selisih, 60)
            row["durasi_teks"] = f"{jam}j {menit}m"
        elif m and not p:
            hanya_masuk += 1
            row["status"] = "Belum Pulang"
            row["status_class"] = "warning text-dark"
        else:
            row["status"] = "Pulang Saja"
            row["status_class"] = "secondary"

    rata_jarak = round(sum(jarak_values) / len(jarak_values), 1) if jarak_values else 0.0
    jam_total, menit_total = divmod(total_menit_kerja, 60)
    ringkasan = {
        "total_hadir": total_hadir,
        "lengkap": lengkap,
        "hanya_masuk": hanya_masuk,
        "rata_jarak": rata_jarak,
        "total_jam_kerja": f"{jam_total}j {menit_total}m",
    }
    return rows, ringkasan


@presensi_bp.route("/")
@roles_required("kasir", "admin")
def halaman_presensi():
    role = session.get("user_role")
    user_id = session.get("user_id")
    today = date.today()

    pengaturan = get_pengaturan_barber()
    p_lat = (
        float(pengaturan["latitude"] if isinstance(pengaturan, dict) else pengaturan.latitude)
        if (pengaturan["latitude"] if isinstance(pengaturan, dict) else pengaturan.latitude) is not None
        else None
    )
    p_lon = (
        float(pengaturan["longitude"] if isinstance(pengaturan, dict) else pengaturan.longitude)
        if (pengaturan["longitude"] if isinstance(pengaturan, dict) else pengaturan.longitude) is not None
        else None
    )
    radius_meter = int(
        pengaturan["radius_meter"] if isinstance(pengaturan, dict) else pengaturan.radius_meter
    )

    masuk_hari_ini = Presensi.query.filter_by(
        id_admin=user_id, tanggal=today, jenis="masuk"
    ).first()
    pulang_hari_ini = Presensi.query.filter_by(
        id_admin=user_id, tanggal=today, jenis="pulang"
    ).first()

    periode, tgl_mulai, tgl_selesai, ref_val = _hitung_rentang(
        request.args.get("periode", "mingguan"), request.args.get("ref")
    )

    staf_list = Admin.query.order_by(Admin.role.asc(), Admin.nama.asc()).all() if role == "admin" else []
    filter_admin_raw = request.args.get("id_admin", "").strip()
    filter_admin_id = None
    if role == "admin":
        if filter_admin_raw.isdigit():
            filter_admin_id = int(filter_admin_raw)
    else:
        filter_admin_id = user_id

    rekap_rows, ringkasan = _bangun_rekap(tgl_mulai, tgl_selesai, filter_admin_id)

    return render_template(
        "presensi/index.html",
        pengaturan=pengaturan,
        barber_lat=p_lat,
        barber_lon=p_lon,
        radius_meter=radius_meter,
        today=today,
        masuk_hari_ini=masuk_hari_ini,
        pulang_hari_ini=pulang_hari_ini,
        periode=periode,
        tgl_mulai=tgl_mulai,
        tgl_selesai=tgl_selesai,
        ref_val=ref_val,
        staf_list=staf_list,
        filter_admin_id=filter_admin_id if role == "admin" else None,
        rekap_rows=rekap_rows,
        ringkasan=ringkasan,
    )


@presensi_bp.route("/absen", methods=["POST"])
@roles_required("kasir", "admin")
def absen():
    user_id = session.get("user_id")
    today = date.today()
    jenis = request.form.get("jenis", "").strip().lower()
    catatan = request.form.get("catatan", "").strip()[:255]
    foto_data = request.form.get("foto_data", "")
    lat_raw = request.form.get("latitude", "").strip()
    lon_raw = request.form.get("longitude", "").strip()

    if jenis not in ("masuk", "pulang"):
        flash("Jenis presensi tidak valid.", "danger")
        return redirect(url_for("presensi.halaman_presensi"))

    if Presensi.query.filter_by(id_admin=user_id, tanggal=today, jenis=jenis).first():
        flash(f"Anda sudah melakukan presensi {jenis} hari ini.", "info")
        return redirect(url_for("presensi.halaman_presensi"))

    if jenis == "pulang" and not Presensi.query.filter_by(
        id_admin=user_id, tanggal=today, jenis="masuk"
    ).first():
        flash("Silakan lakukan presensi Masuk terlebih dahulu sebelum Pulang.", "warning")
        return redirect(url_for("presensi.halaman_presensi"))

    pengaturan = get_pengaturan_barber()
    b_lat = pengaturan["latitude"] if isinstance(pengaturan, dict) else pengaturan.latitude
    b_lon = pengaturan["longitude"] if isinstance(pengaturan, dict) else pengaturan.longitude
    radius_meter = int(
        pengaturan["radius_meter"] if isinstance(pengaturan, dict) else pengaturan.radius_meter
    )

    if b_lat is None or b_lon is None:
        flash(
            "Koordinat lokasi barbershop belum diatur oleh Admin. Silakan atur terlebih dahulu di Pengaturan Lokasi.",
            "danger",
        )
        return redirect(url_for("presensi.halaman_presensi"))

    try:
        user_lat = Decimal(lat_raw)
        user_lon = Decimal(lon_raw)
        if not (-90 <= user_lat <= 90 and -180 <= user_lon <= 180):
            raise InvalidOperation("Koordinat di luar jangkauan")
    except (InvalidOperation, ValueError):
        flash("Lokasi GPS tidak terdeteksi. Aktifkan izin lokasi di browser Anda.", "danger")
        return redirect(url_for("presensi.halaman_presensi"))

    jarak = hitung_jarak_meter(float(user_lat), float(user_lon), float(b_lat), float(b_lon))
    if jarak > radius_meter:
        flash(
            f"Presensi ditolak! Jarak Anda {jarak:.0f} meter dari lokasi barbershop (maksimal {radius_meter} meter).",
            "danger",
        )
        return redirect(url_for("presensi.halaman_presensi"))

    img_bytes, ext, err = _decode_camera_foto(foto_data)
    if err:
        flash(err, "danger")
        return redirect(url_for("presensi.halaman_presensi"))

    filename = f"presensi_{user_id}_{today.strftime('%Y%m%d')}_{jenis}_{secrets.token_hex(4)}.{ext}"
    folder = Path(current_app.config["PRESENSI_UPLOAD_FOLDER"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / filename).write_bytes(img_bytes)

    presensi = Presensi(
        id_admin=user_id,
        tanggal=today,
        jenis=jenis,
        waktu=datetime.now(),
        foto=filename,
        latitude=user_lat.quantize(Decimal("0.0000001")),
        longitude=user_lon.quantize(Decimal("0.0000001")),
        jarak_meter=round(jarak, 1),
        status_lokasi="valid",
        catatan=catatan or None,
    )
    db.session.add(presensi)
    db.session.commit()

    flash(
        f"Presensi {jenis.title()} berhasil dicatat (jarak {jarak:.0f} m dari barbershop).",
        "success",
    )
    return redirect(url_for("presensi.halaman_presensi"))


@presensi_bp.route("/pengaturan", methods=["POST"])
@roles_required("admin")
def simpan_pengaturan():
    nama_barber = request.form.get("nama_barber", "").strip() or "BARBER & CO"
    alamat = request.form.get("alamat", "").strip() or "-"
    telepon = request.form.get("telepon", "").strip() or "-"
    jam_buka = request.form.get("jam_buka", "").strip() or "Setiap Hari • 09:00 - 20:00 WIB"
    lat_raw = request.form.get("latitude", "").strip()
    lon_raw = request.form.get("longitude", "").strip()
    radius_raw = request.form.get("radius_meter", "200").strip()

    try:
        radius_meter = max(10, min(5000, int(radius_raw)))
    except ValueError:
        radius_meter = 200

    lat_val = None
    lon_val = None
    if lat_raw or lon_raw:
        try:
            lat_val = Decimal(lat_raw).quantize(Decimal("0.0000001"))
            lon_val = Decimal(lon_raw).quantize(Decimal("0.0000001"))
            if not (-90 <= lat_val <= 90 and -180 <= lon_val <= 180):
                raise InvalidOperation("Di luar jangkauan")
        except (InvalidOperation, ValueError):
            flash("Koordinat latitude/longitude tidak valid.", "danger")
            return redirect(url_for("presensi.halaman_presensi"))

    pengaturan = PengaturanBarber.query.first()
    if not pengaturan:
        pengaturan = PengaturanBarber()
        db.session.add(pengaturan)

    pengaturan.nama_barber = nama_barber[:100]
    pengaturan.alamat = alamat[:255]
    pengaturan.telepon = telepon[:30]
    pengaturan.jam_buka = jam_buka[:100]
    pengaturan.latitude = lat_val
    pengaturan.longitude = lon_val
    pengaturan.radius_meter = radius_meter
    db.session.commit()

    flash("Pengaturan profil & titik GPS barbershop berhasil disimpan.", "success")
    return redirect(url_for("presensi.halaman_presensi"))


@presensi_bp.route("/csv")
@roles_required("kasir", "admin")
def export_csv():
    role = session.get("user_role")
    user_id = session.get("user_id")
    periode, tgl_mulai, tgl_selesai, _ = _hitung_rentang(
        request.args.get("periode", "mingguan"), request.args.get("ref")
    )
    filter_admin_raw = request.args.get("id_admin", "").strip()
    filter_admin_id = None
    if role == "admin":
        if filter_admin_raw.isdigit():
            filter_admin_id = int(filter_admin_raw)
    else:
        filter_admin_id = user_id

    rekap_rows, _ = _bangun_rekap(tgl_mulai, tgl_selesai, filter_admin_id)

    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output)
    writer.writerow(
        [
            "Tanggal",
            "Nama Staf",
            "Role",
            "Jam Masuk",
            "Jarak Masuk (m)",
            "Jam Pulang",
            "Jarak Pulang (m)",
            "Durasi Kerja",
            "Status",
        ]
    )
    for row in rekap_rows:
        m = row["masuk"]
        p = row["pulang"]
        writer.writerow(
            [
                row["tanggal"].isoformat(),
                _safe_csv_cell(row["admin"].nama if row["admin"] else "-"),
                row["admin"].role if row["admin"] else "-",
                m.waktu.strftime("%H:%M:%S") if m else "-",
                f"{m.jarak_meter:.1f}" if m else "-",
                p.waktu.strftime("%H:%M:%S") if p else "-",
                f"{p.jarak_meter:.1f}" if p else "-",
                row["durasi_teks"],
                row["status"],
            ]
        )

    filename = f"rekap_presensi_{periode}_{tgl_mulai.isoformat()}_{tgl_selesai.isoformat()}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
