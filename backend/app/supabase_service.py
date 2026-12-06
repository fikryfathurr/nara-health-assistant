import os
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
        key = os.getenv("SUPABASE_SECRET_KEY")
        if not url or not key:
            raise RuntimeError("SUPABASE_URL and SUPABASE_SECRET_KEY must be configured in backend/.env")
        _database_client = create_client(url, key)
    return _database_client


def get_auth_client() -> Client:
    global _auth_client
    if _auth_client is None:
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_PUBLISHABLE_KEY")
        if not url or not key:
            raise RuntimeError("SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY must be configured in backend/.env")
        _auth_client = create_client(url, key)
    return _auth_client


def user_profile(auth_user: Any) -> dict[str, Any]:
    user_id = str(auth_user.id)
    email = auth_user.email
    if not email:
        raise ValueError("Authenticated user has no email address")

    client = get_database_client()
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
    else:
        metadata = auth_user.user_metadata or {}
        full_name = metadata.get("full_name") or email.split("@", 1)[0]
        profile = {
            "id": user_id,
            "full_name": full_name,
            "nickname": metadata.get("nickname") or full_name.split()[0],
            "email": email,
            "role_category": metadata.get("role_category") or "Lainnya",
        }
        profile = client.table("profiles").insert(profile).execute().data[0]

    app_metadata = getattr(auth_user, "app_metadata", None) or {}
    return {**profile, "account_verified": bool(app_metadata.get("account_verified", False))}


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
