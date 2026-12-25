from urllib.parse import urlsplit
from flask import (
    Blueprint,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from app.models import Admin, Pelanggan, db
from app.utils.auth import login_user, logout_user

auth_bp = Blueprint("auth", __name__)


def _is_safe_next_url(target: str | None) -> bool:
    """Pastikan parameter redirect `next` hanya mengarah ke path internal."""
    if not target:
        return False
    parsed = urlsplit(target)
    return (
        not parsed.scheme
        and not parsed.netloc
        and target.startswith("/")
        and not target.startswith("//")
    )


def _validasi_akun(identifier: str, password: str):
    """Validasi kredensial Pelanggan (email) atau staf Admin/Kasir (username)."""
    if "@" in identifier:
        pelanggan = Pelanggan.query.filter_by(email=identifier.lower()).first()
        if pelanggan and pelanggan.check_password(password):
            return pelanggan.id_pelanggan, "pelanggan", pelanggan.nama
        return None

    staf = Admin.query.filter_by(username=identifier).first()
    if staf and staf.check_password(password):
        return staf.id_admin, staf.role, staf.nama
    return None


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("index"))

    if request.method == "POST":
        nama = request.form.get("nama", "").strip()
        email = request.form.get("email", "").strip().lower()
        no_hp = request.form.get("no_hp", "").strip()
        password = request.form.get("password", "")
        konfirmasi = request.form.get("konfirmasi_password", "")

        form_data = {"nama": nama, "email": email, "no_hp": no_hp}
        nomor_bersih = no_hp.replace("+", "").replace("-", "").replace(" ", "")

        if not all([nama, email, no_hp, password, konfirmasi]):
            flash("Semua kolom wajib diisi.", "danger")
            return render_template("auth/register.html", form_data=form_data)

        if "@" not in email or "." not in email.split("@")[-1]:
            flash("Format email tidak valid.", "danger")
            return render_template("auth/register.html", form_data=form_data)

        if not nomor_bersih.isdigit() or len(nomor_bersih) < 10:
            flash("Nomor HP minimal 10 digit angka.", "danger")
            return render_template("auth/register.html", form_data=form_data)

        if len(password) < 6:
            flash("Password minimal 6 karakter.", "danger")
            return render_template("auth/register.html", form_data=form_data)

        if password != konfirmasi:
            flash("Konfirmasi password tidak cocok.", "danger")
            return render_template("auth/register.html", form_data=form_data)

        if Pelanggan.query.filter_by(email=email).first():
            flash("Email sudah terdaftar. Silakan login.", "warning")
            return render_template("auth/register.html", form_data=form_data)

        pelanggan = Pelanggan(nama=nama, email=email, no_hp=no_hp)
        pelanggan.set_password(password)
        db.session.add(pelanggan)
        db.session.commit()

        flash("Registrasi berhasil! Silakan login dengan akun Anda.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html", form_data={})


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("index"))

    next_url = request.form.get("next") or request.args.get("next") or ""

    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")

        if not identifier or not password:
            flash("Email/username dan password wajib diisi.", "danger")
            return render_template("auth/login.html", next_url=next_url)

        hasil = _validasi_akun(identifier, password)
        if not hasil:
            flash("Email/username atau password salah.", "danger")
            return render_template("auth/login.html", next_url=next_url)

        user_id, role, nama = hasil
        login_user(user_id, role, nama)
        flash(f"Selamat datang, {nama}!", "success")

        if _is_safe_next_url(next_url):
            return redirect(next_url)
        return redirect(url_for("index"))

    return render_template("auth/login.html", next_url=next_url)


@auth_bp.route("/logout", methods=["POST"])
def logout():
    logout_user()
    flash("Anda telah logout.", "info")
    return redirect(url_for("auth.login"))