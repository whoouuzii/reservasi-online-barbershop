-- ============================================================================
-- MIGRASI DATABASE v3: Jam Buka/Tutup TIME, Auto-Expire, Foto Hero/Studio,
-- Kelola Kode Promo
-- Jalankan di phpMyAdmin bila menggunakan database manual.
-- (Aplikasi juga memiliki auto-migrasi aman saat startup.)
-- ============================================================================

ALTER TABLE `pengaturan_barber`
  ADD COLUMN `jam_mulai` TIME NOT NULL DEFAULT '09:00:00' AFTER `jam_buka`,
  ADD COLUMN `jam_selesai` TIME NOT NULL DEFAULT '20:00:00' AFTER `jam_mulai`,
  ADD COLUMN `expire_menit` INT NOT NULL DEFAULT 30 AFTER `jam_selesai`,
  ADD COLUMN `foto_hero` VARCHAR(255) NULL AFTER `expire_menit`,
  ADD COLUMN `foto_studio` VARCHAR(255) NULL AFTER `foto_hero`;

CREATE TABLE IF NOT EXISTS `promo` (
  `id_promo` INT NOT NULL AUTO_INCREMENT,
  `kode` VARCHAR(30) NOT NULL,
  `deskripsi` VARCHAR(150) NULL,
  `tipe` ENUM('persen', 'nominal') NOT NULL DEFAULT 'persen',
  `nilai` DECIMAL(10, 2) NOT NULL,
  `min_transaksi` DECIMAL(10, 2) NOT NULL DEFAULT 0.00,
  `kuota` INT NULL,
  `terpakai` INT NOT NULL DEFAULT 0,
  `berlaku_sampai` DATE NULL,
  `aktif` TINYINT(1) NOT NULL DEFAULT 1,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id_promo`),
  UNIQUE KEY `uq_promo_kode` (`kode`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO `promo` (`kode`, `deskripsi`, `tipe`, `nilai`, `min_transaksi`, `aktif`)
VALUES
  ('BARBER10', 'Diskon 10% (min. transaksi Rp35.000)', 'persen', 10.00, 35000.00, 1),
  ('HEMAT15K', 'Potongan Rp15.000 (min. transaksi Rp60.000)', 'nominal', 15000.00, 60000.00, 1)
ON DUPLICATE KEY UPDATE `kode` = `kode`;
