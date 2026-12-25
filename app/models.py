from datetime import datetime, timezone
from decimal import Decimal
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


def utc_now():
    return datetime.now(timezone.utc)


class Pelanggan(db.Model):
    __tablename__ = "pelanggan"

    id_pelanggan = db.Column(db.Integer, primary_key=True)
    nama = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    no_hp = db.Column(db.String(20), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)

    reservasi = db.relationship("Reservasi", back_populates="pelanggan", lazy="dynamic")
    ulasan = db.relationship("Ulasan", back_populates="pelanggan", lazy="dynamic")

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<Pelanggan {self.id_pelanggan} - {self.nama}>"


class Admin(db.Model):
    """Mencakup staf dengan hak akses Admin dan Kasir."""

    __tablename__ = "admin"

    id_admin = db.Column(db.Integer, primary_key=True)
    nama = db.Column(db.String(100), nullable=False)
    username = db.Column(db.String(60), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(
        db.Enum("admin", "kasir", name="admin_role_enum"),
        nullable=False,
        default="kasir",
    )
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)

    pembayaran_diverifikasi = db.relationship(
        "Pembayaran", back_populates="verifikator", lazy="dynamic"
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<Admin {self.username} ({self.role})>"


class Barber(db.Model):
    __tablename__ = "barber"

    id_barber = db.Column(db.Integer, primary_key=True)
    nama = db.Column(db.String(100), nullable=False)
    spesialisasi = db.Column(db.String(100), nullable=True)
    jadwal_kerja = db.Column(db.String(120), nullable=False)
    aktif = db.Column(db.Boolean, default=True, nullable=False)

    reservasi = db.relationship("Reservasi", back_populates="barber", lazy="dynamic")

    def __repr__(self):
        return f"<Barber {self.nama}>"


class Layanan(db.Model):
    __tablename__ = "layanan"

    id_layanan = db.Column(db.Integer, primary_key=True)
    nama_layanan = db.Column(db.String(100), nullable=False)
    deskripsi = db.Column(db.Text, nullable=True)
    durasi_menit = db.Column(db.Integer, nullable=False, default=30)
    harga = db.Column(db.Numeric(10, 2), nullable=False)
    aktif = db.Column(db.Boolean, default=True, nullable=False)

    detail_reservasi = db.relationship(
        "DetailReservasi", back_populates="layanan", lazy="dynamic"
    )

    def __repr__(self):
        return f"<Layanan {self.nama_layanan} - {self.harga}>"


class Reservasi(db.Model):
    __tablename__ = "reservasi"

    id_reservasi = db.Column(db.Integer, primary_key=True)
    kode_booking = db.Column(db.String(20), unique=True, nullable=False, index=True)
    id_pelanggan = db.Column(
        db.Integer, db.ForeignKey("pelanggan.id_pelanggan"), nullable=False
    )
    id_barber = db.Column(
        db.Integer, db.ForeignKey("barber.id_barber"), nullable=False
    )
    tanggal_reservasi = db.Column(db.Date, nullable=False, index=True)
    jam_reservasi = db.Column(db.Time, nullable=False)
    total_harga = db.Column(
        db.Numeric(10, 2), nullable=False, default=Decimal("0.00")
    )
    status_reservasi = db.Column(
        db.Enum(
            "menunggu",
            "terkonfirmasi",
            "diproses",
            "selesai",
            "dibatalkan",
            name="status_reservasi_enum",
        ),
        nullable=False,
        default="menunggu",
    )
    alasan_batal = db.Column(db.String(255), nullable=True)
    catatan = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)

    pelanggan = db.relationship("Pelanggan", back_populates="reservasi")
    barber = db.relationship("Barber", back_populates="reservasi")
    details = db.relationship(
        "DetailReservasi",
        back_populates="reservasi",
        cascade="all, delete-orphan",
    )
    pembayaran = db.relationship(
        "Pembayaran",
        back_populates="reservasi",
        uselist=False,
        cascade="all, delete-orphan",
    )
    ulasan = db.relationship(
        "Ulasan",
        back_populates="reservasi",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<Reservasi {self.kode_booking} - {self.status_reservasi}>"


class DetailReservasi(db.Model):
    """Tabel perantara many-to-many antara Reservasi dan Layanan."""

    __tablename__ = "detail_reservasi"
    __table_args__ = (
        db.UniqueConstraint("id_reservasi", "id_layanan", name="uq_reservasi_layanan"),
    )

    id_detail = db.Column(db.Integer, primary_key=True)
    id_reservasi = db.Column(
        db.Integer, db.ForeignKey("reservasi.id_reservasi"), nullable=False
    )
    id_layanan = db.Column(
        db.Integer, db.ForeignKey("layanan.id_layanan"), nullable=False
    )
    harga_saat_pesan = db.Column(db.Numeric(10, 2), nullable=False)

    reservasi = db.relationship("Reservasi", back_populates="details")
    layanan = db.relationship("Layanan", back_populates="detail_reservasi")


class Pembayaran(db.Model):
    __tablename__ = "pembayaran"

    id_pembayaran = db.Column(db.Integer, primary_key=True)
    id_reservasi = db.Column(
        db.Integer,
        db.ForeignKey("reservasi.id_reservasi"),
        unique=True,
        nullable=False,
    )
    metode_pembayaran = db.Column(
        db.Enum("transfer", "qris", "tunai", name="metode_pembayaran_enum"),
        nullable=False,
    )
    kode_promo = db.Column(db.String(30), nullable=True)
    nominal_diskon = db.Column(
        db.Numeric(10, 2), nullable=False, default=Decimal("0.00")
    )
    jumlah_bayar = db.Column(db.Numeric(10, 2), nullable=False)
    bukti_bayar = db.Column(db.String(255), nullable=True)
    status_pembayaran = db.Column(
        db.Enum(
            "menunggu_verifikasi",
            "lunas",
            "ditolak",
            "refund",
            name="status_pembayaran_enum",
        ),
        nullable=False,
        default="menunggu_verifikasi",
    )
    diverifikasi_oleh = db.Column(
        db.Integer, db.ForeignKey("admin.id_admin"), nullable=True
    )
    tanggal_bayar = db.Column(
        db.DateTime(timezone=True), default=utc_now, nullable=False
    )

    reservasi = db.relationship("Reservasi", back_populates="pembayaran")
    verifikator = db.relationship("Admin", back_populates="pembayaran_diverifikasi")


class Ulasan(db.Model):
    __tablename__ = "ulasan"
    __table_args__ = (
        db.CheckConstraint("rating >= 1 AND rating <= 5", name="ck_ulasan_rating"),
    )

    id_ulasan = db.Column(db.Integer, primary_key=True)
    id_reservasi = db.Column(
        db.Integer,
        db.ForeignKey("reservasi.id_reservasi"),
        unique=True,
        nullable=False,
    )
    id_pelanggan = db.Column(
        db.Integer, db.ForeignKey("pelanggan.id_pelanggan"), nullable=False
    )
    rating = db.Column(db.Integer, nullable=False)
    komentar = db.Column(db.Text, nullable=True)
    status_tampil = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)

    reservasi = db.relationship("Reservasi", back_populates="ulasan")
    pelanggan = db.relationship("Pelanggan", back_populates="ulasan")