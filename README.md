# NARA – Asisten Kesehatan Kognitif (Multi-Platform Stack)

Arsitektur proyek untuk aplikasi **NARA** lintas perangkat (**Web / PWA**, **Android**, **iOS / iPadOS** via **Capacitor**, **Windows & macOS** via **Tauri**, **Backend AI & Psikometri** via **Python + FastAPI**, dan **Database** via **PostgreSQL / Supabase**).

## Struktur Folder
- `frontend/`: React + Vite + Tailwind CSS + PWA + Capacitor + Tauri
- `backend/`: Python + FastAPI (CAT-IRT 20-Item 5-Level dengan *Early Stopping*, XGBoost, SHAP, DiCE, dan Closed-Loop Chat)
- `supabase/`: Skema PostgreSQL (`schema.sql`) untuk autentikasi/profil, check-in 1x/hari, riwayat IRT/XGBoost, dan log chat

## Cara Menjalankan di Lokal
1. **Backend FastAPI:**
   ```bash
   cd backend
   # Salin .env.example menjadi .env, lalu isi konfigurasi Supabase
   python -m venv .venv
   # Windows: gunakan Python virtualenv secara langsung agar uvicorn dan
   # dependensi Supabase memakai interpreter yang sama
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
   # Linux/macOS:
   # .venv/bin/python -m pip install -r requirements.txt
   # .venv/bin/python -m uvicorn app.main:app --reload --port 8000
   ```
2. **Frontend React + Vite:**
   ```bash
   cd frontend
   npm install
   npm run dev
   ```

## Koneksi Supabase
- Isi `backend/.env` dengan URL, publishable key, dan secret key Supabase. Jangan pernah menaruh `SUPABASE_SECRET_KEY` di frontend.
- Jalankan `supabase/schema.sql` melalui Supabase SQL Editor untuk membuat tabel, mengaktifkan RLS, dan memberi akses tabel hanya ke role `service_role` backend.
- Jika tabel profil sudah ada tetapi gagal di-update karena kolom username/telepon/umur/kota belum ada, buka `supabase/profile-update-migration.sql`, salin seluruh isinya ke Supabase Dashboard → SQL Editor → New query, lalu tekan Run.
- Jalankan ulang `supabase/schema.sql` setelah perubahan skema agar penghapusan akun menghapus profil dan seluruh check-in/chat terkait melalui foreign key cascade.
- Login mendukung email atau username. Saat mendaftar, username disarankan otomatis dari nama dan dapat diedit setelah dicek ketersediaannya; username juga dapat diubah dari halaman Profil. Username harus unik dan memakai 3–30 huruf, angka, atau garis bawah. Password dapat ditampilkan/sembunyikan melalui ikon mata.
- Jalankan backend dan pastikan `http://127.0.0.1:8000/api/db/health` menampilkan status `connected`.
- Frontend lokal memakai proxy Vite dari `/api` ke `http://127.0.0.1:8000` agar tidak terkena CORS. Untuk deployment frontend dan backend terpisah, isi `content` pada meta `nara-api-base-url` di `frontend/public/nara.html` dengan URL backend HTTPS; kosongkan jika API diproxy pada origin frontend yang sama.
- Autentikasi memakai Supabase Auth. Perubahan profil, check-in, dan riwayat chat disimpan di database setelah pengguna login. Pesan NARA juga memperbarui skor pada check-in hari ini; check-in tanggal lain tidak diubah.
- Verifikasi email mengirim OTP melalui Supabase Auth. Konfigurasikan SMTP dan template email Supabase agar menampilkan `{{ .Token }}`.
- Penghapusan akun meminta password saat ini, lalu menjadwalkan penghapusan setelah 7 hari. Pengguna dapat membatalkannya dari pengaturan sebelum tenggat.
- Agar penghapusan berjalan otomatis, deploy backend, buat secret repository GitHub `BACKEND_API_URL` (URL backend tanpa path) dan `ACCOUNT_DELETION_CRON_SECRET` dengan nilai acak yang sama di environment backend, lalu simpan juga secret tersebut di GitHub Actions. Workflow `.github/workflows/process-account-deletions.yml` memproses akun yang sudah melewati tenggat setiap jam.
