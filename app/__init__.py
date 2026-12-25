from pathlib import Path
from flask import Flask
from config import Config
from app.models import db


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Pastikan folder upload bukti pembayaran selalu tersedia
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)

    # Hubungkan SQLAlchemy ke aplikasi Flask
    db.init_app(app)

    # Buat tabel database otomatis jika belum ada
    with app.app_context():
        db.create_all()

    # Route sementara untuk memastikan server berjalan
    @app.route("/")
    def index():
        return "Server Reservasi Online Barbershop berjalan dengan baik."

    return app