# NARA — Asisten Kesehatan Kognitif

NARA adalah aplikasi check-in dan skrining kesejahteraan kognitif. Hasilnya merupakan estimasi, bukan diagnosis atau pengganti konsultasi tenaga kesehatan.

## Komponen

- `frontend/`: React + Vite, PWA, dan konfigurasi Capacitor. Antarmuka NARA utama berada di `frontend/public/nara.html`.
- `backend/`: API FastAPI untuk autentikasi Supabase, profil, check-in, chat, dan mesin IRT.
- `supabase/`: skema database dan migrasi SQL.
- `data/nhanes-2021-2023-phq9/`: data referensi CDC NHANES PHQ-9 dan dokumentasinya. Data ini tidak digunakan untuk melatih atau mengalibrasi skor NARA. Lihat README dataset untuk sumber dan batas penggunaannya.

Skor dan kecocokan frasa gejala bukan diagnosis klinis. Kamus frasa digunakan sebagai konteks percakapan dan tidak mengubah skor skrining.

## Lisensi

NARA dilisensikan di bawah [MIT License](LICENSE). Copyright (c) 2026 fikryfathurr.

## Screenshots

<p align="center">
  <img src="screenshoots/1.png" alt="Halaman perkenalan NARA" width="180">
  <img src="screenshoots/2.png" alt="Halaman masuk dan daftar" width="180">
  <img src="screenshoots/3.png" alt="Dashboard kesehatan kognitif" width="180">
  <img src="screenshoots/4.png" alt="Faktor kontribusi skor" width="180">
</p>
<p align="center">
  <img src="screenshoots/5.png" alt="Simulasi rekomendasi kebiasaan" width="180">
  <img src="screenshoots/6.png" alt="Form check-in harian" width="180">
  <img src="screenshoots/7.png" alt="Percakapan dengan NARA" width="180">
  <img src="screenshoots/8.png" alt="Halaman pengaturan profil" width="180">
</p>

## Menjalankan secara lokal

Pastikan Python, Node.js, dan npm tersedia. Jalankan backend dan frontend di terminal terpisah.

### Backend

```powershell
cd backend
Copy-Item .env.example .env
# Isi backend/.env dengan konfigurasi Supabase sebelum menjalankan server.
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

Variabel Supabase yang digunakan:

- `SUPABASE_URL`
- `SUPABASE_PUBLISHABLE_KEY`
- `SUPABASE_SECRET_KEY` — hanya di backend; jangan pernah masukkan ke frontend.
- `ACCOUNT_DELETION_CRON_SECRET` — diperlukan untuk pemrosesan penghapusan akun terjadwal.

Backend juga menerima nama key lama `SUPABASE_ANON_KEY` dan `SUPABASE_SERVICE_ROLE_KEY`.

### Frontend

```powershell
cd frontend
npm ci
npm run dev
```

Buka URL yang ditampilkan Vite (biasanya `http://localhost:5173`). Proxy `/api` lokal diarahkan ke `http://127.0.0.1:8000`.

## Supabase

1. Buat proyek Supabase dan isi nilai URL serta key backend pada `backend/.env`.
2. Jalankan `supabase/schema.sql` melalui Supabase Dashboard → **SQL Editor** untuk membuat atau memperbarui tabel dan kolom, termasuk jadwal penghapusan akun.
3. Jika tabel profil lama belum memiliki kolom username, telepon, umur, atau kota, jalankan `supabase/profile-update-migration.sql`.
4. Pastikan `http://127.0.0.1:8000/api/db/health` menunjukkan koneksi database berhasil.

Pendaftaran tidak meminta username. Sistem membuat username awal otomatis; setelah masuk, pengguna dapat mengubahnya di halaman Profil. Login tetap menerima email atau username.

Jika upload foto profil gagal, jalankan juga `supabase/profile-avatar-migration.sql` di SQL Editor. Bucket `profile-avatars` harus tetap privat; backend memakai `SUPABASE_SECRET_KEY` untuk upload dan URL bertanda tangan.

Permintaan hapus akun meminta password saat ini dan menjadwalkan penghapusan setelah 7 hari. Pengguna dapat membatalkan jadwal sebelum tenggat. Untuk benar-benar menghapus akun yang sudah jatuh tempo secara otomatis, deploy backend dan atur GitHub Actions secrets berikut:

- `BACKEND_API_URL`: URL dasar backend yang dapat diakses GitHub Actions, tanpa path endpoint.
- `ACCOUNT_DELETION_CRON_SECRET`: nilainya harus sama dengan variabel backend.

Workflow `.github/workflows/process-account-deletions.yml` memproses jadwal setiap jam. **Jangan abaikan atau hapus workflow ini dari Git** jika penghapusan otomatis diinginkan.

## Rentang dashboard

- **7 hari terakhir**: dari tanggal hari ini dikurangi 7 hari sampai hari ini.
- **1 bulan** dan **3 bulan terakhir**: menggunakan pengurangan bulan kalender, dengan tanggal awal disesuaikan jika bulan tujuan lebih pendek.

## Validasi

Backend (jalankan dari folder `backend`):

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

Frontend (jalankan dari folder `frontend`):

```powershell
node --test
npm run build
```
