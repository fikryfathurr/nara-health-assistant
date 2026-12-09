import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from supabase import Client, create_client

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

_database_client: Client | None = None
_auth_client: Client | None = None


def get_database_client() -> Client:
    global _database_client
    if _database_client is None:
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_SECRET_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        if not url or not key:
            raise RuntimeError(
                "SUPABASE_URL and SUPABASE_SECRET_KEY (or SUPABASE_SERVICE_ROLE_KEY) "
                "must be configured in backend/.env"
            )
        _database_client = create_client(url, key)
    return _database_client


def get_auth_client() -> Client:
    global _auth_client
    if _auth_client is None:
        _auth_client = create_auth_client()
    return _auth_client


def create_auth_client() -> Client:
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_PUBLISHABLE_KEY") or os.getenv("SUPABASE_ANON_KEY")
    if not url or not key:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY (or SUPABASE_ANON_KEY) "
            "must be configured in backend/.env"
        )
    return create_client(url, key)


def _fallback_username(email: str, user_id: str) -> str:
    email_name = re.sub(r"[^a-z0-9_]+", "_", email.split("@", 1)[0].lower()).strip("_")
    user_suffix = re.sub(r"[^a-z0-9]", "", user_id.lower())[:16] or "account"
    return f"{(email_name or 'user')[:13]}_{user_suffix}"


def user_profile(auth_user: Any) -> dict[str, Any]:
    user_id = str(auth_user.id)
    email = auth_user.email
    if not email:
        raise ValueError("Authenticated user has no email address")

    client = get_database_client()
    existing_rows = (
        client.table("profiles")
        .select("*")
        .eq("id", user_id)
        .limit(1)
        .execute()
        .data
    )
    if not existing_rows:
        existing_rows = (
            client.table("profiles")
            .select("*")
            .eq("email", email)
            .limit(1)
            .execute()
            .data
        )
    if existing_rows:
        profile = existing_rows[0]
        if (
            profile.get("pending_email") == email
            and not getattr(auth_user, "new_email", None)
        ):
            profile = (
                client.table("profiles")
                .update({
                    "email": email,
                    "pending_email": None,
                    "email_verified_at": datetime.now(timezone.utc).isoformat(),
                    "email_change_verified_at": None,
                })
                .eq("id", user_id)
                .select("*")
                .execute()
                .data[0]
            )
    else:
        metadata = auth_user.user_metadata or {}
        full_name = metadata.get("full_name") or email.split("@", 1)[0]
        username = str(metadata.get("username") or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9_]{3,30}", username):
            username = _fallback_username(email, user_id)
        profile = {
            "id": user_id,
            "full_name": full_name,
            "nickname": metadata.get("nickname") or full_name.split()[0],
            "username": username,
            "email": email,
            "role_category": metadata.get("role_category") or "Lainnya",
        }
        profile = client.table("profiles").insert(profile).execute().data[0]

    return {**profile, "account_verified": bool(profile.get("email_verified_at"))}


def serialize_auth_session(response: Any, profile: dict[str, Any]) -> dict[str, Any]:
    session = response.session
    if not session:
        return {
            "email_confirmation_required": True,
            "profile": profile,
        }
    return {
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "profile": profile,
        "email_confirmation_required": False,
    }
