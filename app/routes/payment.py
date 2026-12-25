import hashlib
import hmac
import json
import secrets
from decimal import Decimal, InvalidOperation
from pathlib import Path
import requests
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
from sqlalchemy import Enum as SAEnum
from app.models import Pembayaran, Reservasi, db, utc_now
from app.utils.auth import roles_required
from app.utils.helpers import hitung_diskon, increment_promo_usage

payment_bp = Blueprint("payment", __name__)


def _midtrans_urls() -> tuple[str, str]:
    if current_app.config.get("MIDTRANS_IS_PRODUCTION", False):
        return (
            "https://app.midtrans.com/snap/v1/transactions",
            "https://api.midtrans.com/v2/{order_id}/status",
        )
    return (
        "https://app.sandbox.midtrans.com/snap/v1/transactions",
        "https://api.sandbox.midtrans.com/v2/{order_id}/status",
    )


def _midtrans_snap_js_url() -> str:
    if current_app.config.get("MIDTRANS_IS_PRODUCTION", False):
        return "https://app.midtrans.com/snap/snap.js"
    return "https://app.sandbox.midtrans.com/snap/snap.js"


def _midtrans_cache_path() -> Path:
    instance_dir = Path(current_app.instance_path)
    instance_dir.mkdir(parents=True, exist_ok=True)
    return instance_dir / "midtrans_sessions.json"


def _load_midtrans_cache() -> dict:
    path = _midtrans_cache_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_midtrans_cache(cache: dict) -> None:
    path = _midtrans_cache_path()
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def save_midtrans_session(order_id: str, session_data: dict) -> None:
    cache = _load_midtrans_cache()
    cache[order_id] = session_data
    _write_midtrans_cache(cache)


def get_midtrans_session(order_id: str | None) -> dict | None:
    if not order_id:
        return None
    cache = _load_midtrans_cache()
    entry = cache.get(order_id)
    return entry if isinstance(entry, dict) else None


def delete_midtrans_session(order_id: str | None) -> None:
    if not order_id:
        return
    cache = _load_midtrans_cache()
    if order_id in cache:
        cache.pop(order_id, None)
        _write_midtrans_cache(cache)


def get_midtrans_method_map() -> dict[str, str]:
    cache = _load_midtrans_cache()
    return {
        order_id: str(info.get("metode", "")).lower()
        for order_id, info in cache.items()
        if isinstance(info, dict) and info.get("metode")
    }


def _enabled_payments_for(metode: str) -> list[str]:
    if metode == "qris":
        return ["other_qris", "gopay"]
    if metode == "ewallet":
        return ["gopay", "shopeepay"]
    if metode == "transfer":
        return ["bank_transfer", "echannel"]
    return []


def _extract_payment_instructions(payload: dict) -> dict:
    payment_type = (payload.get("payment_type") or "").lower()
    trx_status = (payload.get("transaction_status") or "").lower()
    expiry_time = payload.get("expiry_time") or ""

    va_list: list[dict[str, str]] = []
    for va in payload.get("va_numbers") or []:
        bank = str(va.get("bank") or "").upper()
        number = str(va.get("va_number") or "").strip()
        if number:
            va_list.append({"label": f"Virtual Account {bank}".strip(), "nomor": number})

    permata_va = str(payload.get("permata_va_number") or "").strip()
    if permata_va:
        va_list.append({"label": "Virtual Account PERMATA", "nomor": permata_va})

    bill_key = str(payload.get("bill_key") or "").strip()
    biller_code = str(payload.get("biller_code") or "").strip()
    if bill_key:
        label = (
            f"Mandiri Bill Payment (Kode Perusahaan: {biller_code})"
            if biller_code
            else "Mandiri Bill Payment"
        )
        va_list.append({"label": label, "nomor": bill_key})

    payment_code = str(payload.get("payment_code") or "").strip()
    if payment_code:
        store = str(payload.get("store") or "Minimarket").title()
        va_list.append({"label": f"Kode Pembayaran {store}", "nomor": payment_code})

    qr_url = None
    deeplink_url = None
    for action in payload.get("actions") or []:
        name = str(action.get("name") or "").lower()
        url = action.get("url")
        if not url:
            continue
        if name == "generate-qr-code" and not qr_url:
            qr_url = url
        elif name == "deeplink-redirect" and not deeplink_url:
            deeplink_url = url

    return {
        "payment_type": payment_type,
        "transaction_status": trx_status,
        "expiry_time": expiry_time,
        "va_list": va_list,
        "qr_url": qr_url,
        "deeplink_url": deeplink_url,
    }


def _supports_ewallet_column() -> bool:
    col_type = Pembayaran.__table__.columns["metode_pembayaran"].type
    if isinstance(col_type, SAEnum) and col_type.enums:
        return "ewallet" in col_type.enums
    return False


def _normalize_metode_for_db(metode: str) -> str:
    if metode == "ewallet" and not _supports_ewallet_column():
        return "qris"
    return metode


def _map_payment_type(payment_type: str | None, fallback: str = "transfer") -> str:
    pt = (payment_type or "").lower()
    if pt in ("gopay", "shopeepay", "ovo", "dana", "linkaja"):
        return _normalize_metode_for_db("ewallet")
    if pt in ("qris",):
        return "qris"
    if pt in ("bank_transfer", "echannel", "permata", "cstore"):
        return "transfer"
    return _normalize_metode_for_db(fallback) if fallback in ("qris", "ewallet", "transfer", "tunai") else "transfer"


def _terapkan_status_midtrans(pay: Pembayaran, payload: dict) -> tuple[bool, str]:
    trx_status = (payload.get("transaction_status") or "").lower()
    fraud_status = (payload.get("fraud_status") or "").lower()
    gross_raw = payload.get("gross_amount")

    if gross_raw is not None:
        try:
            gross_nominal = Decimal(str(gross_raw)).quantize(Decimal("0.01"))
        except InvalidOperation:
            return False, "Format nominal dari Midtrans tidak valid."
        expected_nominal = Decimal(str(pay.jumlah_bayar)).quantize(Decimal("0.01"))
        if gross_nominal != expected_nominal:
            return False, "Nominal pembayaran tidak sesuai dengan tagihan."

    payment_type = payload.get("payment_type")
    if payment_type:
        pay.metode_pembayaran = _map_payment_type(payment_type, pay.metode_pembayaran)

    reservasi = pay.reservasi

    if trx_status == "settlement" or (
        trx_status == "capture" and fraud_status == "accept"
    ):
        if pay.status_pembayaran != "lunas" and reservasi.status_reservasi != "dibatalkan":
            pay.status_pembayaran = "lunas"
            pay.tanggal_bayar = utc_now()
            if reservasi.status_reservasi == "menunggu":
                reservasi.status_reservasi = "terkonfirmasi"
        return True, "Pembayaran berhasil! Silakan datang tepat waktu."

    if trx_status == "capture":
        return True, "Pembayaran sedang ditinjau sistem (status challenge)."

    if trx_status == "pending":
        return True, "Menunggu pembayaran diselesaikan melalui kode QR / nomor pembayaran."

    if trx_status in ("deny", "cancel", "expire"):
        if pay.status_pembayaran != "lunas":
            pay.status_pembayaran = "ditolak"
        return True, "Transaksi dibatalkan, kedaluwarsa, atau ditolak. Silakan bayar ulang."

    if trx_status in ("refund", "partial_refund"):
        pay.status_pembayaran = "refund"
        return True, "Pembayaran berstatus Refund."

    return True, f"Status Midtrans saat ini: {trx_status or 'tidak diketahui'}."


@payment_bp.route("/reservasi/<int:id_reservasi>/midtrans", methods=["POST"])
@roles_required("pelanggan")
def bayar_midtrans(id_reservasi):
    reservasi = Reservasi.query.filter_by(
        id_reservasi=id_reservasi, id_pelanggan=session["user_id"]
    ).first_or_404()

    server_key = (current_app.config.get("MIDTRANS_SERVER_KEY") or "").strip()
    if not server_key:
        flash("MIDTRANS_SERVER_KEY belum diisi di file .env.", "danger")
        return redirect(
            url_for("pelanggan.pembayaran", id_reservasi=reservasi.id_reservasi)
        )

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
        flash("Pembayaran untuk reservasi ini sudah tercatat.", "info")
        return redirect(url_for("pelanggan.riwayat"))

    metode = request.form.get("metode_pembayaran", "qris").strip().lower()
    if metode not in ("qris", "ewallet", "transfer"):
        flash("Midtrans hanya tersedia untuk QRIS, E-Wallet, atau Transfer.", "warning")
        return redirect(
            url_for("pelanggan.pembayaran", id_reservasi=reservasi.id_reservasi)
        )

    metode_db = _normalize_metode_for_db(metode)

    kode_promo = request.form.get("kode_promo", "").strip().upper()
    diskon, kode_valid, promo_err = hitung_diskon(reservasi.total_harga, kode_promo)
    if promo_err:
        flash(promo_err, "danger")
        return redirect(
            url_for("pelanggan.pembayaran", id_reservasi=reservasi.id_reservasi)
        )

    jumlah_bayar = max(Decimal("0.00"), reservasi.total_harga - diskon)
    gross_amount = int(jumlah_bayar)
    if gross_amount < 1:
        flash("Nominal pembayaran harus lebih dari Rp0 untuk Midtrans.", "danger")
        return redirect(
            url_for("pelanggan.pembayaran", id_reservasi=reservasi.id_reservasi)
        )

    order_id = f"MT-{reservasi.kode_booking}-{secrets.token_hex(2).upper()}"
    snap_url, _ = _midtrans_urls()

    payload = {
        "transaction_details": {
            "order_id": order_id,
            "gross_amount": gross_amount,
        },
        "item_details": [
            {
                "id": reservasi.kode_booking,
                "price": gross_amount,
                "quantity": 1,
                "name": f"Reservasi {reservasi.kode_booking}"[:50],
            }
        ],
        "customer_details": {
            "first_name": reservasi.pelanggan.nama[:50],
            "email": reservasi.pelanggan.email,
            "phone": reservasi.pelanggan.no_hp,
        },
        "callbacks": {
            "finish": url_for(
                "payment.cek_status_midtrans",
                id_reservasi=reservasi.id_reservasi,
                _external=True,
            )
        },
    }

    enabled_payments = _enabled_payments_for(metode)
    if enabled_payments:
        payload["enabled_payments"] = enabled_payments

    try:
        resp = requests.post(
            snap_url, json=payload, auth=(server_key, ""), timeout=15
        )
        data = resp.json()
        # Jika kanal tertentu belum aktif di akun Midtrans, ulangi tanpa filter enabled_payments
        if (
            resp.status_code == 400
            and "enabled_payments" in payload
            and any(
                "enabled_payments" in str(m).lower() or "payment channel" in str(m).lower()
                for m in (data.get("error_messages") or [])
            )
        ):
            payload.pop("enabled_payments", None)
            resp = requests.post(
                snap_url, json=payload, auth=(server_key, ""), timeout=15
            )
            data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        flash(f"Gagal menghubungi server Midtrans: {exc}", "danger")
        return redirect(
            url_for("pelanggan.pembayaran", id_reservasi=reservasi.id_reservasi)
        )

    if resp.status_code not in (200, 201) or "redirect_url" not in data:
        error_msgs = data.get("error_messages") or []
        detail = ", ".join(error_msgs) if error_msgs else f"HTTP {resp.status_code}"
        flash(f"Midtrans menolak permintaan transaksi: {detail}", "danger")
        return redirect(
            url_for("pelanggan.pembayaran", id_reservasi=reservasi.id_reservasi)
        )

    old_order_id = reservasi.pembayaran.bukti_bayar if reservasi.pembayaran else None
    if old_order_id and old_order_id.startswith("MT-"):
        delete_midtrans_session(old_order_id)

    if reservasi.pembayaran:
        pay = reservasi.pembayaran
        pay.metode_pembayaran = metode_db
        pay.kode_promo = kode_valid
        pay.nominal_diskon = diskon
        pay.jumlah_bayar = jumlah_bayar
        pay.bukti_bayar = order_id
        pay.status_pembayaran = "menunggu_verifikasi"
        pay.diverifikasi_oleh = None
        pay.tanggal_bayar = utc_now()
    else:
        pay = Pembayaran(
            id_reservasi=reservasi.id_reservasi,
            metode_pembayaran=metode_db,
            kode_promo=kode_valid,
            nominal_diskon=diskon,
            jumlah_bayar=jumlah_bayar,
            bukti_bayar=order_id,
            status_pembayaran="menunggu_verifikasi",
        )
        db.session.add(pay)

    increment_promo_usage(kode_valid)
    db.session.commit()

    save_midtrans_session(
        order_id,
        {
            "snap_token": data.get("token", ""),
            "redirect_url": data.get("redirect_url", ""),
            "metode": metode,
        },
    )

    return redirect(
        url_for("payment.detail_midtrans", id_reservasi=reservasi.id_reservasi, open=1)
    )


@payment_bp.route("/reservasi/<int:id_reservasi>/midtrans/detail", methods=["GET"])
@roles_required("pelanggan")
def detail_midtrans(id_reservasi):
    reservasi = Reservasi.query.filter_by(
        id_reservasi=id_reservasi, id_pelanggan=session["user_id"]
    ).first_or_404()

    pay = reservasi.pembayaran
    if not pay or not pay.bukti_bayar or not pay.bukti_bayar.startswith("MT-"):
        flash("Tidak ada sesi pembayaran gateway aktif untuk reservasi ini.", "warning")
        return redirect(url_for("pelanggan.riwayat"))

    if pay.status_pembayaran == "lunas":
        flash("Pembayaran berhasil! Silakan datang tepat waktu.", "success")
        return redirect(url_for("pelanggan.riwayat"))

    if reservasi.status_reservasi == "dibatalkan":
        flash("Reservasi ini sudah dibatalkan.", "warning")
        return redirect(url_for("pelanggan.riwayat"))

    if pay.status_pembayaran == "ditolak":
        flash("Pembayaran sebelumnya gagal atau kedaluwarsa. Silakan buat pembayaran baru.", "warning")
        return redirect(url_for("pelanggan.pembayaran", id_reservasi=reservasi.id_reservasi))

    snap_info = get_midtrans_session(pay.bukti_bayar) or {}
    metode_label = (snap_info.get("metode") or pay.metode_pembayaran or "qris").lower()
    instruksi = {
        "payment_type": "",
        "transaction_status": "",
        "expiry_time": "",
        "va_list": [],
        "qr_url": None,
        "deeplink_url": None,
    }
    midtrans_not_selected = False

    server_key = (current_app.config.get("MIDTRANS_SERVER_KEY") or "").strip()
    if server_key:
        _, status_url_tpl = _midtrans_urls()
        status_url = status_url_tpl.format(order_id=pay.bukti_bayar)
        try:
            resp = requests.get(status_url, auth=(server_key, ""), timeout=10)
            data = resp.json()
            if resp.status_code == 404 or str(data.get("status_code")) == "404":
                midtrans_not_selected = True
            else:
                trx_status = (data.get("transaction_status") or "").lower()
                fraud_status = (data.get("fraud_status") or "").lower()
                if trx_status == "settlement" or (
                    trx_status == "capture" and fraud_status == "accept"
                ):
                    ok, pesan = _terapkan_status_midtrans(pay, data)
                    if ok:
                        db.session.commit()
                        flash(pesan, "success")
                        return redirect(url_for("pelanggan.riwayat"))
                elif trx_status in ("deny", "cancel", "expire"):
                    ok, pesan = _terapkan_status_midtrans(pay, data)
                    if ok:
                        db.session.commit()
                        flash(pesan, "warning")
                        return redirect(
                            url_for("pelanggan.pembayaran", id_reservasi=reservasi.id_reservasi)
                        )
                instruksi = _extract_payment_instructions(data)
        except (requests.RequestException, ValueError):
            pass

    auto_open = (
        request.args.get("open") == "1"
        and not instruksi["va_list"]
        and not instruksi["qr_url"]
        and bool(snap_info.get("snap_token"))
    )

    return render_template(
        "pelanggan/pembayaran_gateway.html",
        reservasi=reservasi,
        pembayaran=pay,
        metode_label=metode_label,
        snap_token=snap_info.get("snap_token", ""),
        redirect_url=snap_info.get("redirect_url", ""),
        snap_js_url=_midtrans_snap_js_url(),
        client_key=(current_app.config.get("MIDTRANS_CLIENT_KEY") or "").strip(),
        is_production=bool(current_app.config.get("MIDTRANS_IS_PRODUCTION", False)),
        instruksi=instruksi,
        midtrans_not_selected=midtrans_not_selected,
        auto_open=auto_open,
    )


@payment_bp.route("/reservasi/<int:id_reservasi>/midtrans/status-json", methods=["GET"])
@roles_required("pelanggan")
def status_json_midtrans(id_reservasi):
    """Polling ringan status pembayaran Midtrans tanpa reload manual."""
    reservasi = Reservasi.query.filter_by(
        id_reservasi=id_reservasi, id_pelanggan=session["user_id"]
    ).first_or_404()

    pay = reservasi.pembayaran
    if not pay:
        return jsonify({"paid": False, "status": "belum_dibayar"})

    if pay.status_pembayaran == "lunas":
        return jsonify({"paid": True, "status": "lunas", "redirect": url_for("pelanggan.riwayat")})

    if pay.status_pembayaran == "ditolak":
        return jsonify({"paid": False, "status": "ditolak", "redirect": url_for("pelanggan.pembayaran", id_reservasi=reservasi.id_reservasi)})

    if not pay.bukti_bayar or not pay.bukti_bayar.startswith("MT-"):
        return jsonify({"paid": False, "status": pay.status_pembayaran})

    server_key = (current_app.config.get("MIDTRANS_SERVER_KEY") or "").strip()
    if not server_key:
        return jsonify({"paid": False, "status": pay.status_pembayaran})

    _, status_url_tpl = _midtrans_urls()
    try:
        resp = requests.get(
            status_url_tpl.format(order_id=pay.bukti_bayar),
            auth=(server_key, ""),
            timeout=8,
        )
        if resp.status_code == 200:
            data = resp.json()
            ok, _ = _terapkan_status_midtrans(pay, data)
            if ok:
                db.session.commit()
    except (requests.RequestException, ValueError):
        pass

    if pay.status_pembayaran == "lunas":
        flash("Pembayaran berhasil! Silakan datang tepat waktu.", "success")
        return jsonify({"paid": True, "status": "lunas", "redirect": url_for("pelanggan.riwayat")})

    if pay.status_pembayaran == "ditolak":
        flash("Transaksi kedaluwarsa atau ditolak. Silakan bayar ulang.", "warning")
        return jsonify({"paid": False, "status": "ditolak", "redirect": url_for("pelanggan.pembayaran", id_reservasi=reservasi.id_reservasi)})

    return jsonify({"paid": False, "status": pay.status_pembayaran})


@payment_bp.route(
    "/reservasi/<int:id_reservasi>/midtrans/cek", methods=["GET", "POST"]
)
@roles_required("pelanggan")
def cek_status_midtrans(id_reservasi):
    reservasi = Reservasi.query.filter_by(
        id_reservasi=id_reservasi, id_pelanggan=session["user_id"]
    ).first_or_404()

    pay = reservasi.pembayaran
    if not pay or not pay.bukti_bayar or not pay.bukti_bayar.startswith("MT-"):
        flash("Tidak ada transaksi Midtrans aktif untuk reservasi ini.", "warning")
        return redirect(url_for("pelanggan.riwayat"))

    server_key = (current_app.config.get("MIDTRANS_SERVER_KEY") or "").strip()
    if not server_key:
        flash("MIDTRANS_SERVER_KEY belum diisi di file .env.", "danger")
        return redirect(url_for("pelanggan.riwayat"))

    _, status_url_tpl = _midtrans_urls()
    status_url = status_url_tpl.format(order_id=pay.bukti_bayar)

    try:
        resp = requests.get(status_url, auth=(server_key, ""), timeout=15)
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        flash(f"Gagal memeriksa status Midtrans: {exc}", "danger")
        return redirect(url_for("pelanggan.riwayat"))

    if resp.status_code == 404 or str(data.get("status_code")) == "404":
        flash(
            "Menunggu pembayaran. Silakan buka kode QR / nomor pembayaran untuk menyelesaikan transaksi.",
            "info",
        )
        return redirect(
            url_for("payment.detail_midtrans", id_reservasi=reservasi.id_reservasi)
        )

    ok, pesan = _terapkan_status_midtrans(pay, data)
    if not ok:
        flash(pesan, "danger")
        return redirect(url_for("pelanggan.riwayat"))

    db.session.commit()
    if pay.status_pembayaran == "lunas":
        flash(pesan, "success")
        return redirect(url_for("pelanggan.riwayat"))
    if pay.status_pembayaran == "menunggu_verifikasi":
        flash(pesan, "info")
        return redirect(
            url_for("payment.detail_midtrans", id_reservasi=reservasi.id_reservasi)
        )
    flash(pesan, "warning")
    return redirect(url_for("pelanggan.riwayat"))


@payment_bp.route("/reservasi/<int:id_reservasi>/midtrans/batal", methods=["POST"])
@roles_required("pelanggan")
def batal_sesi_midtrans(id_reservasi):
    reservasi = Reservasi.query.filter_by(
        id_reservasi=id_reservasi, id_pelanggan=session["user_id"]
    ).first_or_404()

    pay = reservasi.pembayaran
    if (
        not pay
        or pay.status_pembayaran != "menunggu_verifikasi"
        or not pay.bukti_bayar
        or not pay.bukti_bayar.startswith("MT-")
    ):
        flash("Sesi Midtrans tidak dapat direset.", "warning")
        return redirect(url_for("pelanggan.riwayat"))

    server_key = (current_app.config.get("MIDTRANS_SERVER_KEY") or "").strip()
    if server_key:
        _, status_url_tpl = _midtrans_urls()
        try:
            resp = requests.get(
                status_url_tpl.format(order_id=pay.bukti_bayar),
                auth=(server_key, ""),
                timeout=10,
            )
            data = resp.json()
            trx_status = (data.get("transaction_status") or "").lower()
            if trx_status in ("settlement", "capture"):
                _terapkan_status_midtrans(pay, data)
                db.session.commit()
                flash(
                    "Transaksi ini ternyata sudah lunas di Midtrans dan otomatis dikonfirmasi.",
                    "success",
                )
                return redirect(url_for("pelanggan.riwayat"))
        except (requests.RequestException, ValueError):
            pass

    old_order_id = pay.bukti_bayar
    db.session.delete(pay)
    db.session.commit()
    delete_midtrans_session(old_order_id)
    flash("Sesi pembayaran direset. Silakan pilih metode pembayaran lagi.", "info")
    return redirect(
        url_for("pelanggan.pembayaran", id_reservasi=reservasi.id_reservasi)
    )


@payment_bp.route("/payment/midtrans/notification", methods=["POST"])
def midtrans_webhook():
    payload = request.get_json(silent=True) or {}
    order_id = str(payload.get("order_id", ""))
    status_code = str(payload.get("status_code", ""))
    gross_amount = str(payload.get("gross_amount", ""))
    signature_key = str(payload.get("signature_key", ""))
    server_key = (current_app.config.get("MIDTRANS_SERVER_KEY") or "").strip()

    if not server_key or not order_id or not signature_key:
        return jsonify({"status": "bad_request"}), 400

    raw_sig = f"{order_id}{status_code}{gross_amount}{server_key}"
    expected_sig = hashlib.sha512(raw_sig.encode("utf-8")).hexdigest()
    if not hmac.compare_digest(expected_sig, signature_key):
        return jsonify({"status": "invalid_signature"}), 403

    pay = Pembayaran.query.filter_by(bukti_bayar=order_id).first()
    if not pay:
        return jsonify({"status": "not_found"}), 404

    ok, pesan = _terapkan_status_midtrans(pay, payload)
    if not ok:
        return jsonify({"status": "error", "message": pesan}), 400

    db.session.commit()
    return jsonify({"status": "ok"}), 200