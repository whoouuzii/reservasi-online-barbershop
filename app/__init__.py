from pathlib import Path
from flask import Flask, render_template
from config import Config
from app.models import db


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)

    with app.app_context():
        db.create_all()

    from app.utils.helpers import format_rupiah
    from app.routes.auth import auth_bp
    from app.routes.pelanggan import pelanggan_bp
    from app.routes.kasir import kasir_bp
    from app.routes.admin import admin_bp

    app.jinja_env.filters["rupiah"] = format_rupiah
    app.register_blueprint(auth_bp)
    app.register_blueprint(pelanggan_bp)
    app.register_blueprint(kasir_bp)
    app.register_blueprint(admin_bp)

    @app.route("/")
    def index():
        return render_template("index.html")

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