import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-ubah-di-env")
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "sqlite:///barbershop.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    UPLOAD_FOLDER = str(BASE_DIR / "app" / "static" / "uploads" / "bukti_pembayaran")
    BARBER_UPLOAD_FOLDER = str(BASE_DIR / "app" / "static" / "uploads" / "barber")
    LAYANAN_UPLOAD_FOLDER = str(BASE_DIR / "app" / "static" / "uploads" / "layanan")
    PRESENSI_UPLOAD_FOLDER = str(BASE_DIR / "app" / "static" / "uploads" / "presensi")
    SITE_UPLOAD_FOLDER = str(BASE_DIR / "app" / "static" / "uploads" / "site")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # Maksimal 5 MB
    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
    BARBER_LATITUDE = os.getenv("BARBER_LATITUDE", "")
    BARBER_LONGITUDE = os.getenv("BARBER_LONGITUDE", "")
    BARBER_RADIUS_METER = int(os.getenv("BARBER_RADIUS_METER", "200"))
    MIDTRANS_SERVER_KEY = os.getenv("MIDTRANS_SERVER_KEY", "")
    MIDTRANS_CLIENT_KEY = os.getenv("MIDTRANS_CLIENT_KEY", "")
    MIDTRANS_IS_PRODUCTION = (
        os.getenv("MIDTRANS_IS_PRODUCTION", "false").lower() == "true"
    )