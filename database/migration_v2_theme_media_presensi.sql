-- ============================================================================
-- MIGRASI DATABASE v2: Foto Barber & Layanan, Presensi Kamera + GPS, Lokasi
-- Jalankan SQL ini di phpMyAdmin pada database barbershop Anda.
-- ============================================================================

-- 1. Tambah kolom foto pada tabel barber
ALTER TABLE `barber`
  ADD COLUMN `foto` VARCHAR(255) NULL AFTER `jadwal_kerja`;

-- 2. Tambah kolom foto pada tabel layanan
ALTER TABLE `layanan`
  ADD COLUMN `foto` VARCHAR(255) NULL AFTER `harga`;

-- 3. Tabel pengaturan profil & titik GPS barbershop (radius default 200 meter)
CREATE TABLE IF NOT EXISTS `pengaturan_barber` (
  `id_pengaturan` INT NOT NULL AUTO_INCREMENT,
  `nama_barber` VARCHAR(100) NOT NULL DEFAULT 'BARBER & CO',
  `alamat` VARCHAR(255) NOT NULL DEFAULT 'Jl. Sudirman No. 88, Kota Anda',
  `telepon` VARCHAR(30) NOT NULL DEFAULT '(021) 555-0199',
  `jam_buka` VARCHAR(100) NOT NULL DEFAULT 'Setiap Hari • 09:00 - 20:00 WIB',
  `latitude` DECIMAL(10, 7) NULL,
  `longitude` DECIMAL(10, 7) NULL,
  `radius_meter` INT NOT NULL DEFAULT 200,
  PRIMARY KEY (`id_pengaturan`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Isi data default pengaturan (ubah koordinat langsung dari Panel Admin -> Presensi)
INSERT INTO `pengaturan_barber` (`id_pengaturan`, `nama_barber`, `alamat`, `telepon`, `jam_buka`, `latitude`, `longitude`, `radius_meter`)
VALUES (1, 'BARBER & CO', 'Jl. Sudirman No. 88, Kota Anda', '(021) 555-0199', 'Setiap Hari • 09:00 - 20:00 WIB', NULL, NULL, 200)
ON DUPLICATE KEY UPDATE `id_pengaturan` = `id_pengaturan`;

-- 4. Tabel presensi staf (Kasir & Admin) wajib foto kamera + GPS <= 200 meter
CREATE TABLE IF NOT EXISTS `presensi` (
  `id_presensi` INT NOT NULL AUTO_INCREMENT,
  `id_admin` INT NOT NULL,
  `tanggal` DATE NOT NULL,
  `jenis` ENUM('masuk', 'pulang') NOT NULL,
  `waktu` DATETIME NOT NULL,
  `foto` VARCHAR(255) NOT NULL,
  `latitude` DECIMAL(10, 7) NOT NULL,
  `longitude` DECIMAL(10, 7) NOT NULL,
  `jarak_meter` DOUBLE NOT NULL,
  `status_lokasi` ENUM('valid', 'di_luar_radius') NOT NULL DEFAULT 'valid',
  `catatan` VARCHAR(255) NULL,
  PRIMARY KEY (`id_presensi`),
  UNIQUE KEY `uq_presensi_harian` (`id_admin`, `tanggal`, `jenis`),
  KEY `idx_presensi_tanggal` (`tanggal`),
  CONSTRAINT `fk_presensi_admin` FOREIGN KEY (`id_admin`) REFERENCES `admin` (`id_admin`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
