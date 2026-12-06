import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException

from app.main import (
    ChatMessagesRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    delete_account,
    mark_account_verified,
    register,
    save_chat_messages,
    update_profile,
)
from gotrue.errors import AuthApiError


class FakeQuery:
    def __init__(self, client, table_name):
        self.client = client
        self.table_name = table_name
        self.filters = {}
        self.updated_values = None
        self.return_representation = False

    def insert(self, rows):
        self.client.messages.extend(rows)
        return self

    def update(self, values):
        self.updated_values = values
        return self

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def select(self, _columns):
        self.return_representation = True
        return self

    def execute(self):
        if self.table_name == "profiles":
            self.client.profile.update(self.updated_values)
            rows = [self.client.profile] if self.return_representation else []
            return SimpleNamespace(data=rows)
        if self.table_name == "chat_messages":
            return SimpleNamespace(data=self.client.messages)
        if self.table_name == "daily_checkins":
            checkin = self.client.checkin
            matches = checkin and all(checkin.get(key) == value for key, value in self.filters.items())
            if matches:
                checkin.update(self.updated_values)
                return SimpleNamespace(data=[checkin])
            return SimpleNamespace(data=[])
        raise AssertionError(f"Unexpected table: {self.table_name}")


class FakeClient:
    def __init__(self, checkin=None):
        self.profile = {
            "id": "user-1",
            "full_name": "Old Name",
            "nickname": "Old",
            "email": "user@example.com",
            "role_category": "Other",
        }
        self.checkin = checkin
        self.messages = []

    def table(self, table_name):
        return FakeQuery(self, table_name)


class PersistenceRouteTests(unittest.TestCase):
    profile = {"id": "user-1"}

    def test_profile_update_returns_saved_profile(self):
        client = FakeClient()
        request = ProfileUpdateRequest(
            full_name="New Name",
            nickname="New",
            role_category="Student",
        )

        with patch("app.main.get_database_client", return_value=client):
            profile = update_profile(request, (None, self.profile))

        self.assertEqual(profile["full_name"], "New Name")
        self.assertEqual(profile["nickname"], "New")
        self.assertEqual(profile["role_category"], "Student")

    def test_chat_updates_todays_checkin_and_saves_messages(self):
        today = date.today()
        client = FakeClient(checkin={
            "user_id": "user-1",
            "checkin_date": today.isoformat(),
            "burnout_score": 70,
            "depression_score": 55,
            "cognitive_score": 68,
            "irt_theta": 0.8,
        })
        request = ChatMessagesRequest(
            user_message="Aku merasa lebih baik",
            assistant_message="Senang mendengarnya.",
            updated_burnout=63,
            updated_depression=49,
            updated_cognitive=61,
            updated_theta=0.4,
            checkin_date=today,
        )

        with patch("app.main.get_database_client", return_value=client):
            result = save_chat_messages(request, (None, self.profile))

        self.assertEqual(len(result["messages"]), 2)
        self.assertEqual(result["checkin"]["burnout_score"], 63)
        self.assertEqual(result["checkin"]["depression_score"], 49)
        self.assertEqual(result["checkin"]["cognitive_score"], 61)
        self.assertEqual(result["checkin"]["irt_theta"], 0.4)

    def test_chat_cannot_rewrite_a_past_checkin(self):
        client = FakeClient()
        request = ChatMessagesRequest(
            user_message="Aku merasa lebih baik",
            assistant_message="Senang mendengarnya.",
            updated_burnout=63,
            updated_depression=49,
            checkin_date=date.today() - timedelta(days=1),
        )

        with patch("app.main.get_database_client", return_value=client):
            with self.assertRaises(HTTPException) as raised:
                save_chat_messages(request, (None, self.profile))

        self.assertEqual(raised.exception.status_code, 422)
        self.assertEqual(client.messages, [])

    def test_register_explains_when_email_is_already_registered(self):
        admin = SimpleNamespace(
            create_user=lambda _payload: (_ for _ in ()).throw(
                AuthApiError("User already registered", 400, "email_exists")
            )
        )
        request = RegisterRequest(
            email="user@example.com",
            password="password123",
            full_name="Test User",
            nickname="Test",
            role_category="Student",
        )

        with patch("app.main.get_database_client", return_value=SimpleNamespace(auth=SimpleNamespace(admin=admin))):
            with self.assertRaises(HTTPException) as raised:
                register(request)

        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn("sudah terdaftar", raised.exception.detail)
        self.assertIn("lupa password", raised.exception.detail)

    def test_register_creates_confirmed_auth_user_without_signup_email(self):
        created_user = SimpleNamespace(
            id="user-1",
            email="user@example.com",
            user_metadata={},
            app_metadata={"account_verified": False},
        )
        response = SimpleNamespace(user=created_user, session=object())
        admin = SimpleNamespace(create_user=Mock(return_value=SimpleNamespace(user=created_user)))
        auth = SimpleNamespace(sign_in_with_password=Mock(return_value=response))
        request = RegisterRequest(
            email="user@example.com",
            password="password123",
            full_name="Test User",
            nickname="Test",
            role_category="Student",
        )

        with (
            patch("app.main.get_database_client", return_value=SimpleNamespace(auth=SimpleNamespace(admin=admin))),
            patch("app.main.get_auth_client", return_value=SimpleNamespace(auth=auth)),
            patch("app.main.user_profile", return_value=self.profile),
            patch("app.main.serialize_auth_session", return_value={"profile": self.profile}),
            patch("app.main._account_data", return_value={"checkins": [], "messages": []}),
        ):
            account = register(request)

        attributes = admin.create_user.call_args.args[0]
        self.assertTrue(attributes["email_confirm"])
        self.assertEqual(attributes["email"], request.email)
        self.assertEqual(account["checkins"], [])
        auth.sign_in_with_password.assert_called_once_with({
            "email": request.email,
            "password": request.password,
        })

    def test_manual_account_verification_updates_only_app_metadata(self):
        user = SimpleNamespace(id="user-1", app_metadata={"plan": "free"})
        profile = {"id": "user-1", "account_verified": False}
        update_user = Mock()
        client = SimpleNamespace(auth=SimpleNamespace(
            admin=SimpleNamespace(update_user_by_id=update_user)
        ))

        with patch("app.main.get_database_client", return_value=client):
            result = mark_account_verified((user, profile))

        self.assertEqual(result, {"account_verified": True})
        update_user.assert_called_once_with(
            "user-1",
            {"app_metadata": {"plan": "free", "account_verified": True}},
        )

    def test_delete_account_uses_authenticated_user_id(self):
        delete_user = Mock()
        client = SimpleNamespace(auth=SimpleNamespace(
            admin=SimpleNamespace(delete_user=delete_user)
        ))
        user = SimpleNamespace(id="user-1")

        with patch("app.main.get_database_client", return_value=client):
            result = delete_account((user, self.profile))

        self.assertEqual(result, {"status": "deleted"})
        delete_user.assert_called_once_with("user-1")


if __name__ == "__main__":
    unittest.main()
