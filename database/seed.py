import sys
from decimal import Decimal
from pathlib import Path

# Pastikan folder root proyek terbaca saat file dijalankan langsung
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import create_app
from app.models import Admin, Barber, Layanan, Pelanggan, db


def seed_database():
    app = create_app()

    with app.app_context():
        # 1. Data akun staf (Admin & Kasir) - hanya untuk pengujian lokal
        staf_data = [
            ("Administrator", "admin", "admin123", "admin"),
            ("Kasir Utama", "kasir", "kasir123", "kasir"),
        ]
        for nama, username, password, role in staf_data:
            if not Admin.query.filter_by(username=username).first():
                akun = Admin(nama=nama, username=username, role=role)
                akun.set_password(password)
                db.session.add(akun)

        # 2. Data akun demo Pelanggan - hanya untuk pengujian lokal
        email_demo = "pelanggan@demo.com"
        if not Pelanggan.query.filter_by(email=email_demo).first():
            pelanggan = Pelanggan(
                nama="Budi Santoso",
                email=email_demo,
                no_hp="081234567890",
            )
            pelanggan.set_password("pelanggan123")
            db.session.add(pelanggan)

        # 3. Data master Barber
        barber_data = [
            ("Andi Pratama", "Fade & Classic Cut", "Sel-Min 09:00-20:00"),
            ("Rizky Saputra", "Pompadour & Beard Trim", "Sen-Sab 10:00-21:00"),
            ("Dimas Kurniawan", "Hair Coloring & Styling", "Rab-Min 11:00-21:00"),
        ]
        for nama, spesialisasi, jadwal in barber_data:
            if not Barber.query.filter_by(nama=nama).first():
                db.session.add(
                    Barber(
                        nama=nama,
                        spesialisasi=spesialisasi,
                        jadwal_kerja=jadwal,
                        aktif=True,
                    )
                )

        # 4. Data master Layanan
        layanan_data = [
            ("Potong Rambut Reguler", "Konsultasi gaya, potong rambut, dan finishing.", 30, Decimal("35000.00")),
            ("Potong Rambut & Cuci", "Potong rambut lengkap dengan cuci dan pijat kepala ringan.", 45, Decimal("50000.00")),
            ("Cukur & Rapikan Jenggot", "Shaving presisi dan hot towel untuk jenggot atau kumis.", 25, Decimal("25000.00")),
            ("Paket Grooming Lengkap", "Potong rambut, cuci, hair tonic, dan rapikan jenggot.", 60, Decimal("70000.00")),
            ("Creambath & Hair Spa", "Perawatan kulit kepala agar rambut tetap sehat dan segar.", 45, Decimal("55000.00")),
        ]
        for nama_layanan, deskripsi, durasi, harga in layanan_data:
            if not Layanan.query.filter_by(nama_layanan=nama_layanan).first():
                db.session.add(
                    Layanan(
                        nama_layanan=nama_layanan,
                        deskripsi=deskripsi,
                        durasi_menit=durasi,
                        harga=harga,
                        aktif=True,
                    )
                )

        db.session.commit()
        print("Seeding database selesai.")


if __name__ == "__main__":
    seed_database()