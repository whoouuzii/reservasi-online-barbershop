from pathlib import Path
from flask import Flask, render_template
from sqlalchemy import text
from config import Config
from app.models import db


def _ensure_media_columns(database) -> None:
    """Pastikan kolom tambahan pada tabel lama tersedia otomatis & promo default terisi."""
    try:
        insp = database.inspect(database.engine)
        table_names = set(insp.get_table_names())
        dialect = database.engine.dialect.name

        migrations = {
            "barber": [
                ("foto", "VARCHAR(255) NULL", "AFTER `jadwal_kerja`"),
            ],
            "layanan": [
                ("foto", "VARCHAR(255) NULL", "AFTER `harga`"),
            ],
            "pengaturan_barber": [
                ("jam_mulai", "TIME NOT NULL DEFAULT '09:00:00'", "AFTER `jam_buka`"),
                ("jam_selesai", "TIME NOT NULL DEFAULT '20:00:00'", "AFTER `jam_mulai`"),
                ("expire_menit", "INT NOT NULL DEFAULT 30", "AFTER `jam_selesai`"),
                ("foto_hero", "VARCHAR(255) NULL", "AFTER `expire_menit`"),
                ("foto_studio", "VARCHAR(255) NULL", "AFTER `foto_hero`"),
            ],
        }

        for table_name, cols in migrations.items():
            if table_name not in table_names:
                continue
            existing_cols = {c["name"] for c in insp.get_columns(table_name)}
            for col_name, col_type, after_clause in cols:
                if col_name not in existing_cols:
                    if dialect == "mysql":
                        ddl = f"ALTER TABLE `{table_name}` ADD COLUMN `{col_name}` {col_type} {after_clause}"
                    else:
                        clean_type = col_type.replace("INT ", "INTEGER ")
                        ddl = f"ALTER TABLE {table_name} ADD COLUMN {col_name} {clean_type}"
                    with database.engine.begin() as conn:
                        conn.execute(text(ddl))

        # Seed promo default bila tabel promo masih kosong
        from decimal import Decimal
        from app.models import Promo

        if Promo.query.count() == 0:
            database.session.add(
                Promo(
                    kode="BARBER10",
                    deskripsi="Diskon 10% (min. transaksi Rp35.000)",
                    tipe="persen",
                    nilai=Decimal("10.00"),
                    min_transaksi=Decimal("35000.00"),
                    aktif=True,
                )
            )
            database.session.add(
                Promo(
                    kode="HEMAT15K",
                    deskripsi="Potongan Rp15.000 (min. transaksi Rp60.000)",
                    tipe="nominal",
                    nilai=Decimal("15000.00"),
                    min_transaksi=Decimal("60000.00"),
                    aktif=True,
                )
            )
            database.session.commit()
    except Exception:
        pass


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["BARBER_UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["LAYANAN_UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["PRESENSI_UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["SITE_UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)

    with app.app_context():
        db.create_all()
        _ensure_media_columns(db)

    from app.utils.helpers import (
        barber_image_url,
        format_rupiah,
        get_pengaturan_barber,
        hero_image_url,
        layanan_image_url,
        studio_image_url,
        wa_link,
    )
    from app.models import Barber, Layanan, Ulasan
    from app.routes.auth import auth_bp
    from app.routes.pelanggan import pelanggan_bp
    from app.routes.kasir import kasir_bp
    from app.routes.admin import admin_bp
    from app.routes.payment import payment_bp
    from app.routes.presensi import presensi_bp

    app.jinja_env.filters["rupiah"] = format_rupiah
    app.jinja_env.globals["barber_image_url"] = barber_image_url
    app.jinja_env.globals["layanan_image_url"] = layanan_image_url
    app.jinja_env.globals["hero_image_url"] = hero_image_url
    app.jinja_env.globals["studio_image_url"] = studio_image_url
    app.jinja_env.globals["wa_link"] = wa_link

    app.register_blueprint(auth_bp)
    app.register_blueprint(pelanggan_bp)
    app.register_blueprint(kasir_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(payment_bp)
    app.register_blueprint(presensi_bp)

    @app.route("/")
    def index():
        try:
            layanan_list = (
                Layanan.query.filter_by(aktif=True)
                .order_by(Layanan.id_layanan.asc())
                .all()
            )
            barber_list = (
                Barber.query.filter_by(aktif=True)
                .order_by(Barber.id_barber.asc())
                .all()
            )
            ulasan_list = (
                Ulasan.query.filter_by(status_tampil=True)
                .order_by(Ulasan.created_at.desc())
                .limit(6)
                .all()
            )
        except Exception:
            layanan_list = []
            barber_list = []
            ulasan_list = []

        pengaturan = get_pengaturan_barber()
        return render_template(
            "index.html",
            layanan_list=layanan_list,
            barber_list=barber_list,
            ulasan_list=ulasan_list,
            pengaturan=pengaturan,
        )

    @app.errorhandler(403)
    def forbidden(_error):
        return (
            render_template(
                "index.html",
                error_title="403 - Akses Ditolak",
                error_message="Anda tidak memiliki izin untuk membuka halaman ini.",
            ),
            403,
        )

    return app