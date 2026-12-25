from functools import wraps
from flask import abort, flash, redirect, request, session, url_for
from app.models import Admin, Pelanggan, db


def login_user(user_id: int, role: str, nama: str) -> None:
    """Simpan sesi login baru dan bersihkan sesi lama untuk mencegah session fixation."""
    if role not in ("pelanggan", "kasir", "admin"):
        raise ValueError(f"Role tidak valid: {role}")
    session.clear()
    session["user_id"] = user_id
    session["user_role"] = role
    session["user_nama"] = nama


def logout_user() -> None:
    """Hapus seluruh data sesi pengguna."""
    session.clear()


def get_current_user():
    """Ambil objek Pelanggan atau Admin yang sedang login dari database."""
    user_id = session.get("user_id")
    role = session.get("user_role")
    if not user_id or not role:
        return None
    if role == "pelanggan":
        return db.session.get(Pelanggan, user_id)
    if role in ("admin", "kasir"):
        return db.session.get(Admin, user_id)
    return None


def login_required(view_func):
    """Wajibkan pengguna sudah login sebelum mengakses route."""

    @wraps(view_func)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session or "user_role" not in session:
            flash("Silakan login terlebih dahulu.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return view_func(*args, **kwargs)

    return wrapped_view


def roles_required(*allowed_roles):
    """Batasi akses route hanya untuk role tertentu (pelanggan/kasir/admin)."""

    def decorator(view_func):
        @wraps(view_func)
        def wrapped_view(*args, **kwargs):
            role = session.get("user_role")
            if "user_id" not in session or not role:
                flash("Silakan login terlebih dahulu.", "warning")
                return redirect(url_for("auth.login", next=request.path))
            if role not in allowed_roles:
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped_view

    return decorator