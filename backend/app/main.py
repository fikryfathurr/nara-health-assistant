import hmac
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from gotrue.errors import AuthApiError
from httpx import HTTPError
from postgrest.exceptions import APIError
from pydantic import BaseModel, Field
from storage3.utils import StorageException
from typing import List, Optional

from .irt_engine import compute_prior_theta, select_next_item, update_theta_and_stop
from .ml_engine import predict_risk_scores, generate_counterfactuals, closed_loop_chat_step
from .supabase_service import (
    get_auth_client,
    create_auth_client,
    get_database_client,
    serialize_auth_session,
    user_profile,
)

app = FastAPI(title="NARA Cognitive Health API", version="1.0.0")
PROFILE_AVATAR_BUCKET = "profile-avatars"
PROFILE_AVATAR_MAX_BYTES = 5 * 1024 * 1024
PROFILE_AVATAR_URL_TTL_SECONDS = 24 * 60 * 60

class IrtStartRequest(BaseModel):
    sleep_hours: float
    focus_hours: float
    micro_breaks: int
    task_load: int
    note_text: str = ""


class IrtStepRequest(BaseModel):
    theta: float
    se: float
    step_count: int
    item_id: str
    response_0_to_4: int
    asked_ids: List[str] = Field(default_factory=list)
    response_history: Optional[List[int]] = None
    note_text: str = ""


class PredictRequest(BaseModel):
    sleep_hours: float
    focus_hours: float
    micro_breaks: int
    task_load: int
    irt_theta: float
    target_burnout_pct: Optional[int] = None


class ChatRequest(BaseModel):
    message: str
    nickname: str = "kamu"
    lang: str = "id"
    sleep_hours: float = 6.0
    current_burnout: int = 70
    current_depression: int = 55
    current_cognitive: int = 68
    current_theta: float = 0.8


class AuthRequest(BaseModel):
    email: str
    password: str


class LoginRequest(BaseModel):
    identifier: Optional[str] = Field(default=None, min_length=1, max_length=254)
    email: Optional[str] = Field(default=None, min_length=1, max_length=254)
    password: str = Field(min_length=1)


class RegisterRequest(AuthRequest):
    password: str = Field(min_length=8)
    username: Optional[str] = Field(
        default=None,
        min_length=3,
        max_length=30,
        pattern=r"^[A-Za-z0-9_]{3,30}$",
    )
    full_name: str
    nickname: str
    role_category: str


class ProfileUpdateRequest(BaseModel):
    full_name: str
    nickname: str
    role_category: str
    username: Optional[str] = Field(
        default=None,
        min_length=3,
        max_length=30,
        pattern=r"^[A-Za-z0-9_]{3,30}$",
    )
    phone_number: Optional[str] = Field(default=None, max_length=32)
    age: Optional[int] = Field(default=None, ge=1, le=120)
    city: Optional[str] = Field(default=None, max_length=100)


class EmailOtpVerificationRequest(BaseModel):
    token: str = Field(min_length=6, max_length=8, pattern=r"^\d+$")
    for_email_change: bool = False


class EmailChangeRequest(BaseModel):
    new_email: str = Field(min_length=3, max_length=254)
    refresh_token: str = Field(min_length=1)


class AccountDeletionRequest(BaseModel):
    current_password: str = Field(min_length=1)


class PasswordResetRequest(BaseModel):
    email: str


class PasswordChangeRequest(BaseModel):
    old_password: str = Field(min_length=1)
    new_password: str = Field(min_length=8)


class PasswordRecoveryCompleteRequest(BaseModel):
    new_password: str = Field(min_length=8)


class CheckinRequest(BaseModel):
    checkin_date: date = Field(default_factory=date.today)
    sleep_hours: float = Field(ge=0, le=24)
    focus_hours: float = Field(ge=0, le=24)
    micro_breaks: int = Field(ge=0)
    task_load: int = Field(ge=1, le=5)
    note_text: str = ""
    irt_theta: float
    irt_se: float = Field(ge=0)
    burnout_score: int = Field(ge=0, le=100)
    depression_score: int = Field(ge=0, le=100)
    cognitive_score: int = Field(ge=0, le=100)


class ChatMessagesRequest(BaseModel):
    user_message: str = Field(min_length=1)
    assistant_message: str = Field(min_length=1)
    updated_burnout: int = Field(ge=0, le=100)
    updated_depression: int = Field(ge=0, le=100)
    updated_cognitive: Optional[int] = Field(default=None, ge=0, le=100)
    updated_theta: Optional[float] = Field(default=None, ge=-2.5, le=2.5)
    checkin_date: Optional[date] = None


def _database_data(query: Any) -> Any:
    try:
        return query.execute().data
    except APIError as exc:
        message = getattr(exc, "message", "Supabase rejected the database request")
        raise HTTPException(status_code=502, detail=f"Supabase database request failed: {message}") from exc
    except HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not reach Supabase database") from exc


def _validate_profile_avatar(content_type: str, image_data: bytes) -> None:
    if content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(status_code=415, detail="Profile photos must be JPG, PNG, or WebP images")
    is_valid_image = (
        (content_type == "image/jpeg" and image_data.startswith(b"\xff\xd8\xff"))
        or (content_type == "image/png" and image_data.startswith(b"\x89PNG\r\n\x1a\n"))
        or (
            content_type == "image/webp"
            and len(image_data) >= 12
            and image_data[:4] == b"RIFF"
            and image_data[8:12] == b"WEBP"
        )
    )
    if not image_data or not is_valid_image:
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid supported image")


def _create_profile_avatar_url(path: str) -> str:
    try:
        signed_url = get_database_client().storage.from_(PROFILE_AVATAR_BUCKET).create_signed_url(
            path,
            PROFILE_AVATAR_URL_TTL_SECONDS,
        )
    except (StorageException, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not create a private profile photo URL") from exc
    url = signed_url.get("signedURL") or signed_url.get("signedUrl")
    if not url:
        raise HTTPException(status_code=502, detail="Supabase did not return a profile photo URL")
    return url


def _current_user(authorization: str = Header(...)) -> tuple[Any, dict[str, Any]]:
    scheme, _, access_token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not access_token:
        raise HTTPException(status_code=401, detail="Bearer access token is required")
    try:
        response = get_database_client().auth.get_user(access_token)
    except AuthApiError as exc:
        raise HTTPException(status_code=401, detail="Supabase session is invalid or expired") from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail="Supabase database is not configured for authenticated account operations",
        ) from exc
    except HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not verify Supabase session") from exc
    if not response.user:
        raise HTTPException(status_code=401, detail="Supabase session is invalid")
    try:
        profile = user_profile(response.user)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail="Supabase database is not configured for account operations",
        ) from exc
    except (APIError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not load Supabase profile") from exc
    _ensure_account_not_past_deletion(profile)
    return response.user, profile


def _ensure_account_not_past_deletion(profile: dict[str, Any]) -> None:
    scheduled_for = profile.get("account_deletion_scheduled_for")
    if not scheduled_for:
        return
    try:
        scheduled_at = (
            scheduled_for
            if isinstance(scheduled_for, datetime)
            else datetime.fromisoformat(str(scheduled_for).replace("Z", "+00:00"))
        )
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Invalid account deletion schedule") from exc
    if scheduled_at.tzinfo is None:
        scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
    if scheduled_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=403, detail="Account is scheduled for deletion")


def _account_data(profile: dict[str, Any]) -> dict[str, Any]:
    _ensure_account_not_past_deletion(profile)
    client = get_database_client()
    checkins = _database_data(
        client.table("daily_checkins")
        .select("*")
        .eq("user_id", profile["id"])
        .order("checkin_date", desc=True)
        .limit(90)
    )
    messages = _database_data(
        client.table("chat_messages")
        .select("*")
        .eq("user_id", profile["id"])
        .order("created_at", desc=True)
        .limit(200)
    )
    messages.reverse()
    return {"checkins": checkins, "messages": messages}


@app.get("/health")
def health():
    return {"status": "ok", "service": "NARA Cognitive Health API"}


@app.get("/api/db/health")
def database_health():
    try:
        _database_data(get_database_client().table("profiles").select("id").limit(1))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"status": "ok", "database": "connected"}


@app.post("/api/auth/login")
def login(req: LoginRequest):
    identifier = (req.identifier or req.email or "").strip()
    if not identifier:
        raise HTTPException(status_code=422, detail="Email or username is required")
    if "@" in identifier:
        email = identifier
    elif re.fullmatch(r"[A-Za-z0-9_]{3,30}", identifier):
        try:
            matches = _database_data(
                get_database_client()
                .table("profiles")
                .select("email")
                .eq("username", identifier.lower())
                .limit(1)
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if not matches:
            raise HTTPException(status_code=401, detail="Username/email or password is incorrect")
        email = matches[0]["email"]
    else:
        raise HTTPException(status_code=401, detail="Username/email or password is incorrect")

    try:
        response = get_auth_client().auth.sign_in_with_password(
            {"email": email, "password": req.password}
        )
    except AuthApiError as exc:
        raise HTTPException(status_code=401, detail="Username/email or password is incorrect") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not response.user or not response.session:
        raise HTTPException(status_code=401, detail="Supabase did not return an authenticated session")
    try:
        profile = user_profile(response.user)
        account = _account_data(profile)
    except (APIError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not load account data from Supabase") from exc
    return {**serialize_auth_session(response, profile), **account}


@app.get("/api/auth/username-availability")
def username_availability(
    username: str = Query(min_length=3, max_length=30, pattern=r"^[A-Za-z0-9_]{3,30}$"),
    authorization: Optional[str] = Header(default=None),
):
    normalized_username = username.lower()
    current_profile = None
    if authorization:
        _, current_profile = _current_user(authorization)
    try:
        matches = _database_data(
            get_database_client()
            .table("profiles")
            .select("id")
            .eq("username", normalized_username)
            .limit(1)
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    available = not any(
        not current_profile or str(row["id"]) != str(current_profile["id"])
        for row in matches
    )
    return {"username": normalized_username, "available": available}


@app.post("/api/auth/register")
def register(req: RegisterRequest):
    try:
        database_client = get_database_client()
        username = req.username.lower() if req.username else None
        if username:
            existing_usernames = _database_data(
                database_client.table("profiles")
                .select("id")
                .eq("username", username)
                .limit(1)
            )
            if existing_usernames:
                raise HTTPException(status_code=409, detail="Username sudah digunakan. Pilih username lain.")
        user_metadata = {
            "full_name": req.full_name,
            "nickname": req.nickname,
            "role_category": req.role_category,
        }
        if username:
            user_metadata["username"] = username
        created = database_client.auth.admin.create_user({
            "email": req.email,
            "password": req.password,
            "email_confirm": True,
            "user_metadata": user_metadata,
        })
    except AuthApiError as exc:
        message = (exc.message or "").strip()
        normalized_message = message.lower()
        if any(text in normalized_message for text in ("already registered", "already exists", "email_exists")):
            detail = "Email sudah terdaftar. Silakan masuk atau gunakan fitur lupa password."
        elif "rate limit" in normalized_message or "too many requests" in normalized_message:
            detail = "Terlalu banyak percobaan pendaftaran. Tunggu sebentar lalu coba lagi."
        elif "signup" in normalized_message and "disabled" in normalized_message:
            detail = "Pendaftaran email sedang dinonaktifkan di pengaturan Supabase Auth."
        elif message:
            detail = f"Supabase menolak pendaftaran: {message}"
        else:
            detail = "Supabase menolak pendaftaran. Periksa email, password, dan pengaturan Auth."
        raise HTTPException(status_code=400, detail=detail) from exc
    except HTTPError as exc:
        raise HTTPException(status_code=502, detail="Tidak dapat menghubungi Supabase Auth. Coba lagi sebentar.") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not created.user:
        raise HTTPException(status_code=502, detail="Supabase did not return a registered user")
    try:
        profile = user_profile(created.user)
    except (APIError, HTTPError) as exc:
        raise HTTPException(
            status_code=502,
            detail="Akun sudah dibuat tanpa verifikasi email, tetapi profil gagal disimpan. Coba masuk; jangan daftar ulang.",
        ) from exc
    try:
        response = get_auth_client().auth.sign_in_with_password({
            "email": req.email,
            "password": req.password,
        })
    except AuthApiError as exc:
        raise HTTPException(
            status_code=502,
            detail="Akun sudah dibuat, tetapi sesi masuk otomatis gagal. Coba masuk dengan email dan password tersebut.",
        ) from exc
    except HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail="Akun sudah dibuat, tetapi sesi masuk otomatis gagal. Coba masuk lagi.",
        ) from exc
    if not response.user or not response.session:
        raise HTTPException(
            status_code=502,
            detail="Akun sudah dibuat, tetapi Supabase tidak mengembalikan sesi masuk. Coba masuk lagi.",
        )
    try:
        account = _account_data(profile)
    except HTTPException as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Akun sudah dibuat, tetapi data akun gagal dimuat. Coba masuk; jangan daftar ulang. {exc.detail}",
        ) from exc
    return {**serialize_auth_session(response, profile), **account}


@app.post("/api/auth/refresh")
def refresh_session(refresh_token: str):
    try:
        response = get_auth_client().auth.refresh_session(refresh_token)
    except AuthApiError as exc:
        raise HTTPException(status_code=401, detail="Supabase session expired; please sign in again") from exc
    if not response.user or not response.session:
        raise HTTPException(status_code=401, detail="Supabase session expired; please sign in again")
    try:
        profile = user_profile(response.user)
        account = _account_data(profile)
    except (APIError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not load account data from Supabase") from exc
    return {**serialize_auth_session(response, profile), **account}


@app.post("/api/auth/password-reset")
def request_password_reset(req: PasswordResetRequest):
    try:
        get_auth_client().auth.reset_password_email(req.email)
    except AuthApiError as exc:
        raise HTTPException(status_code=400, detail="Could not request password reset") from exc
    return {"status": "If the account exists, a reset email has been sent"}


@app.post("/api/auth/change-password")
def change_password(
    req: PasswordChangeRequest,
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    user, _ = user_and_profile
    try:
        verified = get_auth_client().auth.sign_in_with_password({
            "email": user.email,
            "password": req.old_password,
        })
    except AuthApiError as exc:
        raise HTTPException(status_code=400, detail="Current password is incorrect") from exc
    if not verified.user or str(verified.user.id) != str(user.id):
        raise HTTPException(status_code=401, detail="Could not verify current account")
    try:
        get_database_client().auth.admin.update_user_by_id(
            str(user.id),
            {"password": req.new_password},
        )
    except AuthApiError as exc:
        raise HTTPException(status_code=502, detail="Could not update Supabase password") from exc
    return {"status": "Password updated"}


@app.post("/api/auth/recovery/complete")
def complete_password_recovery(
    req: PasswordRecoveryCompleteRequest,
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    user, _ = user_and_profile
    try:
        get_database_client().auth.admin.update_user_by_id(
            str(user.id),
            {"password": req.new_password},
        )
    except AuthApiError as exc:
        raise HTTPException(status_code=502, detail="Could not update Supabase password") from exc
    return {"status": "Password updated"}


@app.get("/api/auth/me")
def current_account(user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user)):
    _, profile = user_and_profile
    try:
        return {"profile": profile, **_account_data(profile)}
    except (APIError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not load account data from Supabase") from exc


@app.patch("/api/profile")
def update_profile(
    req: ProfileUpdateRequest,
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    _, profile = user_and_profile
    try:
        database_client = get_database_client()
        updates = req.model_dump(exclude_unset=True)
        if updates.get("username") is None:
            updates.pop("username", None)
        if "username" in updates:
            username = updates["username"].lower()
            existing_usernames = _database_data(
                database_client.table("profiles")
                .select("id")
                .eq("username", username)
                .limit(1)
            )
            if any(str(row["id"]) != str(profile["id"]) for row in existing_usernames):
                raise HTTPException(status_code=409, detail="Username sudah digunakan. Pilih username lain.")
            updates["username"] = username
        _database_data(
            database_client.table("profiles")
            .update(updates)
            .eq("id", profile["id"])
        )
        updated_profiles = _database_data(
            database_client.table("profiles")
            .select("*")
            .eq("id", profile["id"])
            .limit(1)
        )
        if not updated_profiles:
            raise HTTPException(status_code=404, detail="Profile not found")
    except (APIError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not update Supabase profile") from exc
    updated_profile = updated_profiles[0]
    return {
        **updated_profile,
        "account_verified": profile.get("account_verified", False),
    }


@app.post("/api/profile/avatar")
async def upload_profile_avatar(
    request: Request,
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    _, profile = user_and_profile
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > PROFILE_AVATAR_MAX_BYTES:
                raise HTTPException(status_code=413, detail="Profile photos must be 5 MB or smaller")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid Content-Length header") from exc

    image_data = bytearray()
    async for chunk in request.stream():
        image_data.extend(chunk)
        if len(image_data) > PROFILE_AVATAR_MAX_BYTES:
            raise HTTPException(status_code=413, detail="Profile photos must be 5 MB or smaller")
    _validate_profile_avatar(content_type, bytes(image_data))

    path = f"{profile['id']}/avatar"
    try:
        get_database_client().storage.from_(PROFILE_AVATAR_BUCKET).upload(
            path,
            bytes(image_data),
            {
                "content-type": content_type,
                "cache-control": "3600",
                "upsert": "true",
            },
        )
    except StorageException as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Supabase Storage upload failed: {exc}",
        ) from exc
    except HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not reach Supabase Storage") from exc

    _database_data(
        get_database_client()
        .table("profiles")
        .update({"avatar_path": path})
        .eq("id", profile["id"])
    )
    updated_profiles = _database_data(
        get_database_client()
        .table("profiles")
        .select("*")
        .eq("id", profile["id"])
        .limit(1)
    )
    if not updated_profiles:
        raise HTTPException(status_code=502, detail="Could not save profile photo to the account")
    return {
        "avatar_path": path,
        "url": _create_profile_avatar_url(path),
    }


@app.get("/api/profile/avatar-url")
def get_profile_avatar_url(
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    _, profile = user_and_profile
    path = profile.get("avatar_path")
    return {"url": _create_profile_avatar_url(path) if path else None}


@app.post("/api/profile/email-verification/request")
def request_email_verification_otp(
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    _, profile = user_and_profile
    if profile.get("pending_email"):
        raise HTTPException(status_code=409, detail="Confirm the pending email change before requesting another code")

    try:
        _database_data(
            get_database_client()
            .table("profiles")
            .update({"email_change_verified_at": None})
            .eq("id", profile["id"])
        )
        create_auth_client().auth.sign_in_with_otp({
            "email": profile["email"],
            "options": {"should_create_user": False},
        })
    except AuthApiError as exc:
        raise HTTPException(status_code=502, detail="Could not send an email verification code") from exc
    except HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not reach Supabase Auth") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"email": profile["email"], "status": "otp_sent"}


@app.post("/api/profile/email-verification/verify")
def verify_email_otp(
    req: EmailOtpVerificationRequest,
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    user, profile = user_and_profile
    try:
        response = create_auth_client().auth.verify_otp({
            "email": profile["email"],
            "token": req.token,
            "type": "email",
        })
    except AuthApiError as exc:
        raise HTTPException(status_code=400, detail="Kode OTP salah atau sudah kedaluwarsa") from exc
    except HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not reach Supabase Auth") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if not response.user or str(response.user.id) != str(user.id):
        raise HTTPException(status_code=403, detail="Kode OTP tidak cocok dengan akun yang sedang masuk")

    verified_at = datetime.now(timezone.utc).isoformat()
    profile_updates = {
        "email_verified_at": verified_at,
        "email_change_verified_at": verified_at if req.for_email_change else None,
    }
    _database_data(
        get_database_client()
        .table("profiles")
        .update(profile_updates)
        .eq("id", profile["id"])
    )
    return {"account_verified": True, "email": profile["email"]}


@app.post("/api/profile/email-change")
def change_account_email(
    req: EmailChangeRequest,
    authorization: str = Header(...),
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    user, profile = user_and_profile
    verified_at_value = profile.get("email_change_verified_at")
    if not verified_at_value:
        raise HTTPException(status_code=403, detail="Verifikasi OTP email saat ini sebelum mengganti alamat email")
    try:
        verified_at = (
            verified_at_value
            if isinstance(verified_at_value, datetime)
            else datetime.fromisoformat(str(verified_at_value).replace("Z", "+00:00"))
        )
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Verifikasi email sudah tidak berlaku; kirim OTP baru") from exc
    if verified_at.tzinfo is None:
        verified_at = verified_at.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    if now - verified_at > timedelta(minutes=10) or verified_at > now:
        raise HTTPException(status_code=403, detail="Verifikasi email sudah kedaluwarsa; kirim OTP baru")
    if profile.get("pending_email"):
        raise HTTPException(status_code=409, detail="Konfirmasi perubahan email sebelumnya terlebih dahulu")

    new_email = req.new_email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", new_email):
        raise HTTPException(status_code=422, detail="Alamat email baru tidak valid")
    if new_email == profile["email"].lower():
        raise HTTPException(status_code=422, detail="Alamat email baru sama dengan email saat ini")

    scheme, _, access_token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not access_token:
        raise HTTPException(status_code=401, detail="Bearer access token is required")
    try:
        auth_client = create_auth_client()
        auth_client.auth.set_session(access_token, req.refresh_token)
        response = auth_client.auth.update_user({"email": new_email})
    except AuthApiError as exc:
        raise HTTPException(status_code=400, detail="Supabase menolak perubahan email. Periksa alamat email baru.") from exc
    except HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not reach Supabase Auth") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not response.user:
        raise HTTPException(status_code=502, detail="Supabase did not return the updated account")

    pending_email = getattr(response.user, "new_email", None)
    if pending_email is None and (response.user.email or "").lower() == new_email:
        profile_updates = {
            "email": new_email,
            "pending_email": None,
            "email_verified_at": None,
            "email_change_verified_at": None,
        }
    else:
        pending_email = pending_email or new_email
        profile_updates = {
            "pending_email": pending_email,
            "email_verified_at": None,
            "email_change_verified_at": None,
        }
    _database_data(
        get_database_client()
        .table("profiles")
        .update(profile_updates)
        .eq("id", profile["id"])
    )
    return {
        "email": profile_updates.get("email", profile["email"]),
        "pending_email": pending_email,
        "confirmation_required": pending_email is not None,
    }


@app.delete("/api/auth/account")
def delete_account(
    req: AccountDeletionRequest,
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    user, profile = user_and_profile
    try:
        auth_result = create_auth_client().auth.sign_in_with_password({
            "email": user.email,
            "password": req.current_password,
        })
    except AuthApiError as exc:
        raise HTTPException(status_code=401, detail="Password saat ini salah") from exc
    except HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not verify account password") from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail="Supabase authentication is not configured for account deletion",
        ) from exc
    if not auth_result.user or str(auth_result.user.id) != str(user.id):
        raise HTTPException(status_code=401, detail="Could not verify current account")

    existing_schedule = profile.get("account_deletion_scheduled_for")
    if existing_schedule:
        return {
            "status": "scheduled",
            "scheduled_for": existing_schedule,
        }

    requested_at = datetime.now(timezone.utc)
    scheduled_for = requested_at + timedelta(days=7)
    try:
        updated = _database_data(
            get_database_client()
            .table("profiles")
            .update({
                "account_deletion_requested_at": requested_at.isoformat(),
                "account_deletion_scheduled_for": scheduled_for.isoformat(),
            })
            .eq("id", profile["id"])
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail="Supabase database is not configured for account deletion",
        ) from exc
    if not updated:
        raise HTTPException(status_code=502, detail="Could not schedule account deletion")
    return {
        "status": "scheduled",
        "scheduled_for": scheduled_for.isoformat(),
    }


@app.post("/api/auth/account/deletion/cancel")
def cancel_account_deletion(
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    _, profile = user_and_profile
    scheduled_for = profile.get("account_deletion_scheduled_for")
    if not scheduled_for:
        raise HTTPException(status_code=409, detail="No account deletion is scheduled")
    _ensure_account_not_past_deletion(profile)
    updated = _database_data(
        get_database_client()
        .table("profiles")
        .update({
            "account_deletion_requested_at": None,
            "account_deletion_scheduled_for": None,
        })
        .eq("id", profile["id"])
    )
    if not updated:
        raise HTTPException(status_code=502, detail="Could not cancel account deletion")
    return {"status": "cancelled"}


@app.post("/api/internal/account-deletions/process")
def process_account_deletions(
    account_deletion_secret: Optional[str] = Header(
        default=None,
        alias="X-Account-Deletion-Secret",
    ),
):
    expected_secret = os.getenv("ACCOUNT_DELETION_CRON_SECRET")
    if not expected_secret:
        raise HTTPException(status_code=503, detail="Account deletion scheduler is not configured")
    if not account_deletion_secret or not hmac.compare_digest(
        account_deletion_secret.encode("utf-8"),
        expected_secret.encode("utf-8"),
    ):
        raise HTTPException(status_code=401, detail="Invalid scheduler credential")

    now = datetime.now(timezone.utc).isoformat()
    due_accounts = _database_data(
        get_database_client()
        .table("profiles")
        .select("id")
        .lte("account_deletion_scheduled_for", now)
        .limit(100)
    )
    deleted_count = 0
    for account in due_accounts:
        try:
            get_database_client().auth.admin.delete_user(str(account["id"]))
        except (AuthApiError, HTTPError) as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Could not delete scheduled Supabase account {account['id']}",
            ) from exc
        deleted_count += 1
    return {"deleted_count": deleted_count}


@app.get("/api/checkins")
def list_checkins(user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user)):
    _, profile = user_and_profile
    try:
        return _database_data(
            get_database_client()
            .table("daily_checkins")
            .select("*")
            .eq("user_id", profile["id"])
            .order("checkin_date", desc=True)
            .limit(90)
        )
    except (APIError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not load check-ins from Supabase") from exc


@app.post("/api/checkins")
def save_checkin(
    req: CheckinRequest,
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    _, profile = user_and_profile
    checkin = {**req.model_dump(mode="json"), "user_id": profile["id"]}
    try:
        result = _database_data(
            get_database_client()
            .table("daily_checkins")
            .upsert(checkin, on_conflict="user_id,checkin_date")
        )
    except (APIError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not save check-in to Supabase") from exc
    return result[0] if result else checkin


@app.get("/api/chat/messages")
def list_chat_messages(user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user)):
    _, profile = user_and_profile
    try:
        messages = _database_data(
            get_database_client()
            .table("chat_messages")
            .select("*")
            .eq("user_id", profile["id"])
            .order("created_at", desc=True)
            .limit(200)
        )
        messages.reverse()
        return messages
    except (APIError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not load chat history from Supabase") from exc


@app.post("/api/chat/messages")
def save_chat_messages(
    req: ChatMessagesRequest,
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    _, profile = user_and_profile
    if req.checkin_date and req.checkin_date != date.today():
        raise HTTPException(status_code=422, detail="Chat can only update today's check-in")

    rows = [
        {"user_id": profile["id"], "sender": "user", "content": req.user_message},
        {
            "user_id": profile["id"],
            "sender": "nara",
            "content": req.assistant_message,
            "updated_burnout": req.updated_burnout,
            "updated_depression": req.updated_depression,
        },
    ]
    try:
        client = get_database_client()
        messages = _database_data(client.table("chat_messages").insert(rows))
    except (APIError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not save chat messages to Supabase") from exc

    checkin = None
    if req.checkin_date:
        updated_scores = {
            "burnout_score": req.updated_burnout,
            "depression_score": req.updated_depression,
        }
        if req.updated_cognitive is not None:
            updated_scores["cognitive_score"] = req.updated_cognitive
        if req.updated_theta is not None:
            updated_scores["irt_theta"] = req.updated_theta
        try:
            updated_rows = _database_data(
                client.table("daily_checkins")
                .update(updated_scores)
                .eq("user_id", profile["id"])
                .eq("checkin_date", req.checkin_date.isoformat())
                .select("*")
            )
        except (APIError, HTTPError) as exc:
            raise HTTPException(
                status_code=502,
                detail="Chat messages were saved, but today's check-in scores could not be updated",
            ) from exc
        checkin = updated_rows[0] if updated_rows else None

    return {"messages": messages, "checkin": checkin}


@app.post("/api/irt/start")
def irt_start(req: IrtStartRequest):
    theta0 = compute_prior_theta(req.sleep_hours, req.focus_hours, req.micro_breaks, req.task_load, req.note_text)
    first_item = select_next_item(theta0, [], req.note_text)
    return {
        "theta": theta0,
        "se": 0.85,
        "step": 1,
        "min_items": 5,
        "max_items": 20,
        "se_threshold": 0.55,
        "item": first_item,
    }


@app.post("/api/irt/step")
def irt_step(req: IrtStepRequest):
    try:
        return update_theta_and_stop(
            theta=req.theta,
            se=req.se,
            step_count=req.step_count,
            item_id=req.item_id,
            response_0_to_4=req.response_0_to_4,
            asked_ids=req.asked_ids,
            response_history=req.response_history,
            note_text=req.note_text,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/predict")
def predict(req: PredictRequest):
    risks = predict_risk_scores(
        sleep_hours=req.sleep_hours,
        focus_hours=req.focus_hours,
        micro_breaks=req.micro_breaks,
        task_load=req.task_load,
        irt_theta=req.irt_theta,
    )
    cf = generate_counterfactuals(
        current_burnout=risks["burnout"],
        sleep_hours=req.sleep_hours,
        focus_hours=req.focus_hours,
        micro_breaks=req.micro_breaks,
        task_load=req.task_load,
        target_pct=req.target_burnout_pct,
    )
    return {**risks, "counterfactuals": cf}


@app.post("/api/chat/closed-loop")
def chat_closed_loop(req: ChatRequest):
    return closed_loop_chat_step(
        message=req.message,
        nickname=req.nickname,
        lang=req.lang,
        sleep_hours=req.sleep_hours,
        current_burnout=req.current_burnout,
        current_depression=req.current_depression,
        current_cognitive=req.current_cognitive,
        current_theta=req.current_theta,
    )


# Wrap FastAPI so CORS headers are also applied to unhandled error responses.
app = CORSMiddleware(
    app=app,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
