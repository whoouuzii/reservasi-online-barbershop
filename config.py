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
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # Maksimal 2 MB
    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}