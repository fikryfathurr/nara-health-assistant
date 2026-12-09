import asyncio
import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException, Request
from storage3.utils import StorageException

from app.main import (
    ChatMessagesRequest,
    EmailChangeRequest,
    EmailOtpVerificationRequest,
    AccountDeletionRequest,
    LoginRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    delete_account,
    cancel_account_deletion,
    change_account_email,
    login,
    register,
    request_email_verification_otp,
    process_account_deletions,
    save_chat_messages,
    username_availability,
    _validate_profile_avatar,
    upload_profile_avatar,
    update_profile,
    verify_email_otp,
    _current_user,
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
        self.return_representation = True
        return self

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def select(self, _columns):
        if self.updated_values is not None and self.client.reject_update_select:
            raise AttributeError("FakeQuery does not support selecting rows from an update builder")
        self.return_representation = True
        return self

    def limit(self, _count):
        return self

    def execute(self):
        if self.table_name == "profiles":
            rows = [
                row for row in self.client.profiles
                if all(row.get(key) == value for key, value in self.filters.items())
            ]
            if self.updated_values is not None:
                for row in rows:
                    row.update(self.updated_values)
                if not self.return_representation:
                    return SimpleNamespace(data=[])
            if not self.return_representation:
                return SimpleNamespace(data=[])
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
            "username": "old_user",
            "full_name": "Old Name",
            "nickname": "Old",
            "email": "user@example.com",
            "role_category": "Other",
            "phone_number": None,
            "age": None,
            "city": None,
            "email_verified_at": None,
            "email_change_verified_at": None,
            "pending_email": None,
            "account_deletion_requested_at": None,
            "account_deletion_scheduled_for": None,
        }
        self.profiles = [self.profile]
        self.checkin = checkin
        self.messages = []
        self.storage = FakeStorage()
        self.reject_update_select = False

    def table(self, table_name):
        return FakeQuery(self, table_name)


class FakeStorage:
    def __init__(self):
        self.uploaded = None
        self.upload_error = None

    def from_(self, bucket_name):
        self.bucket_name = bucket_name
        return self

    def upload(self, path, image_data, options):
        if self.upload_error:
            raise self.upload_error
        self.uploaded = (path, image_data, options)

    def create_signed_url(self, path, expires_in):
        self.signed_url_request = (path, expires_in)
        return {"signedURL": "https://example.test/avatar"}


class PersistenceRouteTests(unittest.TestCase):
    profile = {"id": "user-1"}

    def test_current_user_reports_missing_supabase_database_configuration(self):
        with (
            patch(
                "app.main.get_database_client",
                side_effect=RuntimeError("Supabase database is not configured"),
            ),
            self.assertRaises(HTTPException) as raised,
        ):
            _current_user("Bearer access-token")

        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("database is not configured", raised.exception.detail)

    def test_profile_update_returns_saved_profile(self):
        client = FakeClient()
        client.reject_update_select = True
        request = ProfileUpdateRequest(
            full_name="New Name",
            nickname="New",
            role_category="Student",
            username="new_user",
            phone_number="+62 812 3456 7890",
            age=25,
            city="Bandung",
        )

        with patch("app.main.get_database_client", return_value=client):
            profile = update_profile(request, (None, self.profile))

        self.assertEqual(profile["full_name"], "New Name")
        self.assertEqual(profile["nickname"], "New")
        self.assertEqual(profile["role_category"], "Student")
        self.assertEqual(profile["username"], "new_user")
        self.assertEqual(profile["phone_number"], "+62 812 3456 7890")
        self.assertEqual(profile["age"], 25)
        self.assertEqual(profile["city"], "Bandung")

    def test_profile_update_ignores_explicit_null_username(self):
        client = FakeClient()
        request = ProfileUpdateRequest(
            full_name="New Name",
            nickname="New",
            role_category="Student",
            username=None,
        )

        with patch("app.main.get_database_client", return_value=client):
            profile = update_profile(request, (None, self.profile))

        self.assertEqual(profile["username"], "old_user")

    def test_profile_update_rejects_username_used_by_another_account(self):
        client = FakeClient()
        client.profiles.append({"id": "user-2", "username": "taken_user"})
        request = ProfileUpdateRequest(
            full_name="New Name",
            nickname="New",
            role_category="Student",
            username="taken_user",
        )

        with patch("app.main.get_database_client", return_value=client):
            with self.assertRaises(HTTPException) as raised:
                update_profile(request, (None, self.profile))

        self.assertEqual(raised.exception.status_code, 409)

    def test_username_availability_allows_current_account_username(self):
        client = FakeClient()

        with (
            patch("app.main.get_database_client", return_value=client),
            patch("app.main._current_user", return_value=(None, client.profile)),
        ):
            result = username_availability("old_user", "Bearer token")

        self.assertTrue(result["available"])

    def test_username_availability_rejects_an_existing_username(self):
        client = FakeClient()

        with patch("app.main.get_database_client", return_value=client):
            result = username_availability("OLD_USER", None)

        self.assertFalse(result["available"])

    def test_profile_avatar_accepts_supported_image_signatures(self):
        _validate_profile_avatar("image/png", b"\x89PNG\r\n\x1a\nimage-data")

    def test_profile_avatar_rejects_mismatched_image_content(self):
        with self.assertRaises(HTTPException) as raised:
            _validate_profile_avatar("image/png", b"not-an-image")

        self.assertEqual(raised.exception.status_code, 400)

    def test_profile_avatar_upload_saves_private_image_path(self):
        client = FakeClient()
        client.reject_update_select = True
        image_data = b"\x89PNG\r\n\x1a\nprofile-image"
        request_sent = False

        async def receive():
            nonlocal request_sent
            if request_sent:
                return {"type": "http.disconnect"}
            request_sent = True
            return {"type": "http.request", "body": image_data, "more_body": False}

        request = Request({
            "type": "http",
            "method": "POST",
            "path": "/api/profile/avatar",
            "headers": [
                (b"content-type", b"image/png"),
                (b"content-length", str(len(image_data)).encode()),
            ],
        }, receive)

        with patch("app.main.get_database_client", return_value=client):
            result = asyncio.run(upload_profile_avatar(request, (None, self.profile)))

        self.assertEqual(client.storage.bucket_name, "profile-avatars")
        self.assertEqual(client.storage.uploaded[0], "user-1/avatar")
        self.assertEqual(client.profile["avatar_path"], "user-1/avatar")
        self.assertEqual(result["url"], "https://example.test/avatar")

    def test_profile_avatar_upload_reports_supabase_storage_error(self):
        client = FakeClient()
        client.storage.upload_error = StorageException("Bucket not found")
        image_data = b"\x89PNG\r\n\x1a\nprofile-image"
        request_sent = False

        async def receive():
            nonlocal request_sent
            if request_sent:
                return {"type": "http.disconnect"}
            request_sent = True
            return {"type": "http.request", "body": image_data, "more_body": False}

        request = Request({
            "type": "http",
            "method": "POST",
            "path": "/api/profile/avatar",
            "headers": [
                (b"content-type", b"image/png"),
                (b"content-length", str(len(image_data)).encode()),
            ],
        }, receive)

        with (
            patch("app.main.get_database_client", return_value=client),
            self.assertRaises(HTTPException) as raised,
        ):
            asyncio.run(upload_profile_avatar(request, (None, client.profile)))

        self.assertEqual(raised.exception.status_code, 502)
        self.assertIn("Bucket not found", raised.exception.detail)

    def test_profile_update_preserves_optional_fields_when_omitted(self):
        client = FakeClient()
        client.profile.update({
            "phone_number": "+62 812 3456 7890",
            "age": 25,
            "city": "Bandung",
        })
        request = ProfileUpdateRequest(
            full_name="New Name",
            nickname="New",
            role_category="Student",
        )

        with patch("app.main.get_database_client", return_value=client):
            profile = update_profile(request, (None, self.profile))

        self.assertEqual(profile["phone_number"], "+62 812 3456 7890")
        self.assertEqual(profile["age"], 25)
        self.assertEqual(profile["city"], "Bandung")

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
        query = Mock()
        query.select.return_value = query
        query.eq.return_value = query
        query.limit.return_value = query
        query.execute.return_value = SimpleNamespace(data=[])
        database_client = SimpleNamespace(
            table=Mock(return_value=query),
            auth=SimpleNamespace(admin=admin),
        )
        request = RegisterRequest(
            email="user@example.com",
            password="password123",
            username="test_user",
            full_name="Test User",
            nickname="Test",
            role_category="Student",
        )

        with patch("app.main.get_database_client", return_value=database_client):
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
        query = Mock()
        query.select.return_value = query
        query.eq.return_value = query
        query.limit.return_value = query
        query.execute.return_value = SimpleNamespace(data=[])
        database_client = SimpleNamespace(
            table=Mock(return_value=query),
            auth=SimpleNamespace(admin=admin),
        )
        request = RegisterRequest(
            email="user@example.com",
            password="password123",
            username="test_user",
            full_name="Test User",
            nickname="Test",
            role_category="Student",
        )

        with (
            patch("app.main.get_database_client", return_value=database_client),
            patch("app.main.get_auth_client", return_value=SimpleNamespace(auth=auth)),
            patch("app.main.user_profile", return_value=self.profile),
            patch("app.main.serialize_auth_session", return_value={"profile": self.profile}),
            patch("app.main._account_data", return_value={"checkins": [], "messages": []}),
        ):
            account = register(request)

        attributes = admin.create_user.call_args.args[0]
        self.assertTrue(attributes["email_confirm"])
        self.assertEqual(attributes["email"], request.email)
        self.assertEqual(attributes["user_metadata"]["username"], "test_user")
        self.assertEqual(account["checkins"], [])
        auth.sign_in_with_password.assert_called_once_with({
            "email": request.email,
            "password": request.password,
        })

    # def test_register_rejects_an_existing_username_before_creating_auth_user(self):
        query = Mock()
        query.select.return_value = query
        query.eq.return_value = query
        query.limit.return_value = query
        query.execute.return_value = SimpleNamespace(data=[{"id": "existing-user"}])
        admin = SimpleNamespace(create_user=Mock())
        database_client = SimpleNamespace(
            table=Mock(return_value=query),
            auth=SimpleNamespace(admin=admin),
        )
        request = RegisterRequest(
            email="new@example.com",
            password="password123",
            username="taken_user",
            full_name="New User",
            nickname="New",
            role_category="Student",
        )

        with patch("app.main.get_database_client", return_value=database_client):
            with self.assertRaises(HTTPException) as raised:
                register(request)

        self.assertEqual(raised.exception.status_code, 409)
        admin.create_user.assert_not_called()

    def test_login_resolves_username_to_email_before_supabase_auth(self):
        query = Mock()
        query.select.return_value = query
        query.eq.return_value = query
        query.limit.return_value = query
        query.execute.return_value = SimpleNamespace(data=[{"email": "user@example.com"}])
        database_client = SimpleNamespace(table=Mock(return_value=query))
        auth = SimpleNamespace(auth=SimpleNamespace(
            sign_in_with_password=Mock(return_value=SimpleNamespace(
                user=SimpleNamespace(id="user-1"),
                session=object(),
            ))
        ))
        request = LoginRequest(identifier=" Test_User ", password="password123")

        with (
            patch("app.main.get_database_client", return_value=database_client),
            patch("app.main.get_auth_client", return_value=auth),
            patch("app.main.user_profile", return_value=self.profile),
            patch("app.main._account_data", return_value={"checkins": [], "messages": []}),
            patch("app.main.serialize_auth_session", return_value={"profile": self.profile}),
        ):
            login(request)

        query.eq.assert_called_once_with("username", "test_user")
        auth.auth.sign_in_with_password.assert_called_once_with({
            "email": "user@example.com",
            "password": "password123",
        })

    def test_login_still_accepts_existing_email_request_body(self):
        auth = SimpleNamespace(auth=SimpleNamespace(
            sign_in_with_password=Mock(return_value=SimpleNamespace(
                user=SimpleNamespace(id="user-1"),
                session=object(),
            ))
        ))

        with (
            patch("app.main.get_auth_client", return_value=auth),
            patch("app.main.user_profile", return_value=self.profile),
            patch("app.main._account_data", return_value={"checkins": [], "messages": []}),
            patch("app.main.serialize_auth_session", return_value={"profile": self.profile}),
        ):
            login(LoginRequest(email="user@example.com", password="password123"))

        auth.auth.sign_in_with_password.assert_called_once_with({
            "email": "user@example.com",
            "password": "password123",
        })

    def test_login_rejects_unknown_username_with_generic_credentials_error(self):
        query = Mock()
        query.select.return_value = query
        query.eq.return_value = query
        query.limit.return_value = query
        query.execute.return_value = SimpleNamespace(data=[])
        database_client = SimpleNamespace(table=Mock(return_value=query))
        auth = SimpleNamespace(auth=SimpleNamespace(sign_in_with_password=Mock()))

        with (
            patch("app.main.get_database_client", return_value=database_client),
            patch("app.main.get_auth_client", return_value=auth),
        ):
            with self.assertRaises(HTTPException) as raised:
                login(LoginRequest(identifier="unknown_user", password="password123"))

        self.assertEqual(raised.exception.status_code, 401)
        self.assertEqual(raised.exception.detail, "Username/email or password is incorrect")
        auth.auth.sign_in_with_password.assert_not_called()

    def test_email_otp_verification_records_account_and_change_verification(self):
        client = FakeClient()
        user = SimpleNamespace(id="user-1")
        verify_otp = Mock(return_value=SimpleNamespace(user=user))
        auth_client = SimpleNamespace(auth=SimpleNamespace(verify_otp=verify_otp))
        request = EmailOtpVerificationRequest(token="123456", for_email_change=True)

        with (
            patch("app.main.get_database_client", return_value=client),
            patch("app.main.create_auth_client", return_value=auth_client),
        ):
            result = verify_email_otp(request, (user, client.profile))

        self.assertTrue(result["account_verified"])
        self.assertIsNotNone(client.profile["email_verified_at"])
        self.assertEqual(client.profile["email_change_verified_at"], client.profile["email_verified_at"])
        verify_otp.assert_called_once_with({
            "email": "user@example.com",
            "token": "123456",
            "type": "email",
        })

    def test_email_verification_request_sends_otp_to_current_account_email(self):
        client = FakeClient()
        sign_in_with_otp = Mock()
        auth_client = SimpleNamespace(auth=SimpleNamespace(sign_in_with_otp=sign_in_with_otp))

        with (
            patch("app.main.get_database_client", return_value=client),
            patch("app.main.create_auth_client", return_value=auth_client),
        ):
            result = request_email_verification_otp((SimpleNamespace(id="user-1"), client.profile))

        self.assertEqual(result, {"email": "user@example.com", "status": "otp_sent"})
        sign_in_with_otp.assert_called_once_with({
            "email": "user@example.com",
            "options": {"should_create_user": False},
        })

    def test_email_change_requires_recent_otp_and_sends_new_email_confirmation(self):
        client = FakeClient()
        client.profile["email_change_verified_at"] = datetime.now(timezone.utc).isoformat()
        user = SimpleNamespace(id="user-1")
        set_session = Mock()
        update_user = Mock(return_value=SimpleNamespace(user=SimpleNamespace(
            email="user@example.com",
            new_email="new@example.com",
        )))
        auth_client = SimpleNamespace(auth=SimpleNamespace(
            set_session=set_session,
            update_user=update_user,
        ))
        request = EmailChangeRequest(new_email="new@example.com", refresh_token="refresh-token")

        with (
            patch("app.main.get_database_client", return_value=client),
            patch("app.main.create_auth_client", return_value=auth_client),
        ):
            result = change_account_email(
                request,
                authorization="Bearer current-access-token",
                user_and_profile=(user, client.profile),
            )

        set_session.assert_called_once_with("current-access-token", "refresh-token")
        update_user.assert_called_once_with({"email": "new@example.com"})
        self.assertEqual(result["pending_email"], "new@example.com")
        self.assertEqual(client.profile["pending_email"], "new@example.com")
        self.assertIsNone(client.profile["email_change_verified_at"])

    def test_email_change_is_rejected_without_verified_otp(self):
        client = FakeClient()
        request = EmailChangeRequest(new_email="new@example.com", refresh_token="refresh-token")

        with self.assertRaises(HTTPException) as raised:
            change_account_email(
                request,
                authorization="Bearer current-access-token",
                user_and_profile=(SimpleNamespace(id="user-1"), client.profile),
            )

        self.assertEqual(raised.exception.status_code, 403)

    def test_account_deletion_requires_password_and_schedules_seven_days(self):
        client = FakeClient()
        client.reject_update_select = True
        user = SimpleNamespace(id="user-1", email="user@example.com")
        verify_password = Mock(return_value=SimpleNamespace(user=user))
        auth_client = SimpleNamespace(auth=SimpleNamespace(sign_in_with_password=verify_password))
        request = AccountDeletionRequest(current_password="correct-password")
        before_request = datetime.now(timezone.utc)

        with (
            patch("app.main.get_database_client", return_value=client),
            patch("app.main.create_auth_client", return_value=auth_client),
        ):
            result = delete_account(request, (user, client.profile))

        scheduled_for = datetime.fromisoformat(result["scheduled_for"])
        self.assertEqual(result["status"], "scheduled")
        self.assertGreaterEqual(scheduled_for, before_request + timedelta(days=7))
        self.assertLess(scheduled_for, before_request + timedelta(days=7, seconds=2))
        self.assertEqual(client.profile["account_deletion_scheduled_for"], result["scheduled_for"])
        verify_password.assert_called_once_with({
            "email": "user@example.com",
            "password": "correct-password",
        })

    def test_account_deletion_rejects_incorrect_password(self):
        client = FakeClient()
        user = SimpleNamespace(id="user-1", email="user@example.com")
        verify_password = Mock(side_effect=AuthApiError("Invalid login", 400, "invalid_credentials"))
        auth_client = SimpleNamespace(auth=SimpleNamespace(sign_in_with_password=verify_password))

        with (
            patch("app.main.get_database_client", return_value=client),
            patch("app.main.create_auth_client", return_value=auth_client),
            self.assertRaises(HTTPException) as raised,
        ):
            delete_account(
                AccountDeletionRequest(current_password="wrong-password"),
                (user, client.profile),
            )

        self.assertEqual(raised.exception.status_code, 401)
        self.assertIsNone(client.profile["account_deletion_scheduled_for"])

    def test_account_deletion_reports_missing_supabase_auth_configuration(self):
        user = SimpleNamespace(id="user-1", email="user@example.com")

        with (
            patch(
                "app.main.create_auth_client",
                side_effect=RuntimeError("Supabase authentication is not configured"),
            ),
            self.assertRaises(HTTPException) as raised,
        ):
            delete_account(
                AccountDeletionRequest(current_password="correct-password"),
                (user, FakeClient().profile),
            )

        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("authentication is not configured", raised.exception.detail)

    def test_account_deletion_can_be_cancelled_before_deadline(self):
        client = FakeClient()
        client.reject_update_select = True
        client.profile["account_deletion_scheduled_for"] = (
            datetime.now(timezone.utc) + timedelta(days=1)
        ).isoformat()

        with patch("app.main.get_database_client", return_value=client):
            result = cancel_account_deletion((None, client.profile))

        self.assertEqual(result, {"status": "cancelled"})
        self.assertIsNone(client.profile["account_deletion_requested_at"])
        self.assertIsNone(client.profile["account_deletion_scheduled_for"])

    def test_account_deletion_cannot_be_cancelled_after_deadline(self):
        client = FakeClient()
        client.profile["account_deletion_scheduled_for"] = (
            datetime.now(timezone.utc) - timedelta(seconds=1)
        ).isoformat()

        with (
            patch("app.main.get_database_client", return_value=client),
            self.assertRaises(HTTPException) as raised,
        ):
            cancel_account_deletion((None, client.profile))

        self.assertEqual(raised.exception.status_code, 403)
        self.assertIsNotNone(client.profile["account_deletion_scheduled_for"])

    def test_deletion_scheduler_removes_only_due_accounts_with_secret(self):
        due_accounts = [{"id": "due-user"}]

        class DueQuery:
            def select(self, _columns):
                return self

            def lte(self, _column, _value):
                return self

            def limit(self, _count):
                return self

            def execute(self):
                return SimpleNamespace(data=due_accounts)

        delete_user = Mock()
        client = SimpleNamespace(
            table=Mock(return_value=DueQuery()),
            auth=SimpleNamespace(admin=SimpleNamespace(delete_user=delete_user)),
        )

        with (
            patch("app.main.get_database_client", return_value=client),
            patch.dict("os.environ", {"ACCOUNT_DELETION_CRON_SECRET": "test-secret"}),
        ):
            result = process_account_deletions("test-secret")

        self.assertEqual(result, {"deleted_count": 1})
        delete_user.assert_called_once_with("due-user")

    def test_deletion_scheduler_rejects_invalid_secret(self):
        with (
            patch.dict("os.environ", {"ACCOUNT_DELETION_CRON_SECRET": "expected-secret"}),
            self.assertRaises(HTTPException) as raised,
        ):
            process_account_deletions("wrong-secret")

        self.assertEqual(raised.exception.status_code, 401)


if __name__ == "__main__":
    unittest.main()
