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
- Jalankan ulang `supabase/schema.sql` setelah perubahan skema agar penghapusan akun menghapus profil dan seluruh check-in/chat terkait melalui foreign key cascade.
- Jalankan backend dan pastikan `http://127.0.0.1:8000/api/db/health` menampilkan status `connected`.
- Autentikasi memakai Supabase Auth. Perubahan profil, check-in, dan riwayat chat disimpan di database setelah pengguna login. Pesan NARA juga memperbarui skor pada check-in hari ini; check-in tanggal lain tidak diubah.
- Pendaftaran membuat pengguna melalui Supabase Admin API di backend dan mengaktifkan akun tanpa email konfirmasi. Email harus tetap berformat valid, tetapi tidak dibatasi ke Gmail. Status “terverifikasi” pada profil adalah penanda manual internal dan tidak membuktikan kepemilikan email.
