import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.supabase_service import user_profile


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

    def execute(self):
        rows = self.client.inserted
        return SimpleNamespace(data=rows)


class FakeClient:
    def __init__(self):
        self.inserted = []

    def table(self, _name):
        return FakeQuery(self)


class UserProfileTests(unittest.TestCase):
    def test_creates_profile_when_no_row_exists(self):
        client = FakeClient()
        auth_user = SimpleNamespace(
            id="auth-user-id",
            email="new@example.com",
            user_metadata={"full_name": "New User", "nickname": "New"},
            app_metadata={},
        )

        with patch("app.supabase_service.get_database_client", return_value=client):
            profile = user_profile(auth_user)

        self.assertEqual(profile["id"], "auth-user-id")
        self.assertEqual(profile["email"], "new@example.com")
        self.assertEqual(profile["nickname"], "New")
        self.assertFalse(profile["account_verified"])
