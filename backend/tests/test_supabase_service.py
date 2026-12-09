import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.supabase_service import create_auth_client, get_database_client, user_profile


class FakeQuery:
    def __init__(self, client):
        self.client = client

    def select(self, _columns):
        return self

    def eq(self, _column, _value):
        return self

    def limit(self, _count):
        return self

    def insert(self, row):
        self.client.inserted.append(row)
        return self

    def update(self, values):
        for row in self.client.inserted:
            row.update(values)
        return self

    def execute(self):
        rows = self.client.inserted
        return SimpleNamespace(data=rows)


class FakeClient:
    def __init__(self):
        self.inserted = []

    def table(self, _name):
        return FakeQuery(self)


class UserProfileTests(unittest.TestCase):
    def test_auth_client_accepts_legacy_anon_key_name(self):
        client = object()

        with (
            patch.dict(
                os.environ,
                {"SUPABASE_URL": "https://example.supabase.co", "SUPABASE_ANON_KEY": "anon-key"},
                clear=True,
            ),
            patch("app.supabase_service.create_client", return_value=client) as create_client,
        ):
            result = create_auth_client()

        self.assertIs(result, client)
        create_client.assert_called_once_with("https://example.supabase.co", "anon-key")

    def test_database_client_accepts_legacy_service_role_key_name(self):
        client = object()

        with (
            patch.dict(
                os.environ,
                {
                    "SUPABASE_URL": "https://example.supabase.co",
                    "SUPABASE_SERVICE_ROLE_KEY": "service-role-key",
                },
                clear=True,
            ),
            patch("app.supabase_service._database_client", None),
            patch("app.supabase_service.create_client", return_value=client) as create_client,
        ):
            result = get_database_client()

        self.assertIs(result, client)
        create_client.assert_called_once_with("https://example.supabase.co", "service-role-key")

    def test_creates_profile_when_no_row_exists(self):
        client = FakeClient()
        auth_user = SimpleNamespace(
            id="auth-user-id",
            email="new@example.com",
            user_metadata={"full_name": "New User", "nickname": "New", "username": "new_user"},
            app_metadata={},
        )

        with patch("app.supabase_service.get_database_client", return_value=client):
            profile = user_profile(auth_user)

        self.assertEqual(profile["id"], "auth-user-id")
        self.assertEqual(profile["email"], "new@example.com")
        self.assertEqual(profile["nickname"], "New")
        self.assertEqual(profile["username"], "new_user")
        self.assertFalse(profile["account_verified"])

    def test_confirms_pending_email_after_supabase_confirmation(self):
        client = FakeClient()
        client.inserted.append({
            "id": "auth-user-id",
            "email": "old@example.com",
            "pending_email": "new@example.com",
            "email_verified_at": None,
        })
        auth_user = SimpleNamespace(
            id="auth-user-id",
            email="new@example.com",
            new_email=None,
            user_metadata={},
            app_metadata={},
        )

        with patch("app.supabase_service.get_database_client", return_value=client):
            profile = user_profile(auth_user)

        self.assertEqual(profile["email"], "new@example.com")
        self.assertIsNone(profile["pending_email"])
        self.assertIsNotNone(profile["email_verified_at"])
        self.assertTrue(profile["account_verified"])
