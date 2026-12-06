from datetime import date
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from gotrue.errors import AuthApiError
from httpx import HTTPError
from postgrest.exceptions import APIError
from pydantic import BaseModel, Field
from typing import List, Optional

from .irt_engine import compute_prior_theta, select_next_item, update_theta_and_stop
from .ml_engine import predict_risk_scores, generate_counterfactuals, closed_loop_chat_step
from .supabase_service import (
    get_auth_client,
    get_database_client,
    serialize_auth_session,
    user_profile,
)

app = FastAPI(title="NARA Cognitive Health API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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
    asked_ids: List[str] = []


class PredictRequest(BaseModel):
    sleep_hours: float
    focus_hours: float
    micro_breaks: int
    task_load: int
    irt_theta: float
    target_burnout_pct: Optional[int] = None


class ChatRequest(BaseModel):
    message: str
    nickname: str = "Fikry"
    lang: str = "id"
    sleep_hours: float = 6.0
    current_burnout: int = 70
    current_depression: int = 55
    current_cognitive: int = 68
    current_theta: float = 0.8


class AuthRequest(BaseModel):
    email: str
    password: str


class RegisterRequest(AuthRequest):
    password: str = Field(min_length=8)
    full_name: str
    nickname: str
    role_category: str


class ProfileUpdateRequest(BaseModel):
    full_name: str
    nickname: str
    role_category: str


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


def _current_user(authorization: str = Header(...)) -> tuple[Any, dict[str, Any]]:
    scheme, _, access_token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not access_token:
        raise HTTPException(status_code=401, detail="Bearer access token is required")
    try:
        response = get_database_client().auth.get_user(access_token)
    except AuthApiError as exc:
        raise HTTPException(status_code=401, detail="Supabase session is invalid or expired") from exc
    except HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not verify Supabase session") from exc
    if not response.user:
        raise HTTPException(status_code=401, detail="Supabase session is invalid")
    try:
        profile = user_profile(response.user)
    except (APIError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not load Supabase profile") from exc
    return response.user, profile


def _account_data(profile: dict[str, Any]) -> dict[str, Any]:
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
def login(req: AuthRequest):
    try:
        response = get_auth_client().auth.sign_in_with_password(
            {"email": req.email, "password": req.password}
        )
    except AuthApiError as exc:
        raise HTTPException(status_code=401, detail="Email or password is incorrect") from exc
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


@app.post("/api/auth/register")
def register(req: RegisterRequest):
    try:
        created = get_database_client().auth.admin.create_user({
            "email": req.email,
            "password": req.password,
            "email_confirm": True,
            "user_metadata": {
                "full_name": req.full_name,
                "nickname": req.nickname,
                "role_category": req.role_category,
            },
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
        result = _database_data(
            get_database_client()
            .table("profiles")
            .update(req.model_dump())
            .eq("id", profile["id"])
            .select("*")
        )
    except (APIError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not update Supabase profile") from exc
    updated_profile = result[0] if result else profile
    return {
        **updated_profile,
        "account_verified": profile.get("account_verified", False),
    }


@app.post("/api/profile/verify")
def mark_account_verified(
    user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user),
):
    user, profile = user_and_profile
    if profile.get("account_verified"):
        return {"account_verified": True}

    app_metadata = dict(getattr(user, "app_metadata", None) or {})
    app_metadata["account_verified"] = True
    try:
        get_database_client().auth.admin.update_user_by_id(
            str(user.id),
            {"app_metadata": app_metadata},
        )
    except (AuthApiError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not update account verification status") from exc
    return {"account_verified": True}


@app.delete("/api/auth/account")
def delete_account(user_and_profile: tuple[Any, dict[str, Any]] = Depends(_current_user)):
    user, _ = user_and_profile
    try:
        get_database_client().auth.admin.delete_user(str(user.id))
    except (AuthApiError, HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Could not delete Supabase account") from exc
    return {"status": "deleted"}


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
    first_item = select_next_item(theta0, [])
    return {"theta": theta0, "se": 0.85, "step": 1, "max_items": 20, "item": first_item}


@app.post("/api/irt/step")
def irt_step(req: IrtStepRequest):
    return update_theta_and_stop(
        theta=req.theta,
        se=req.se,
        step_count=req.step_count,
        item_id=req.item_id,
        response_0_to_4=req.response_0_to_4,
        asked_ids=req.asked_ids,
    )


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
