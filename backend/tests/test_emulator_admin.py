"""Firebase Emulator regression tests for Admin SDK + FastAPI endpoints (TESTS 7-10)."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from firebase_admin import firestore

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings, get_settings  # noqa: E402
from app.core.firebase import ensure_firebase_app, get_firestore_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.enums import RegistrationStatus, utcnow  # noqa: E402

EMULATOR_PROJECT_ID = "demo-campus-event"
COLLECTIONS = ("events", "registrations", "roll_numbers", "pass_codes", "feedback", "notifications")


@unittest.skipUnless(
    os.environ.get("FIRESTORE_EMULATOR_HOST"),
    "Requires FIRESTORE_EMULATOR_HOST (run via: npm run test:backend-emulator)",
)
class FirestoreEmulatorAdminRegressionTests(unittest.TestCase):
    """Verifies firebase-admin + FastAPI continue working against locked rules on Firestore Emulator."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.emulator_settings = Settings(
            _env_file=None,
            environment="test",
            firebase_project_id=EMULATOR_PROJECT_ID,
            organizer_emails="organizer@example.edu",
            allowed_email_domains="",
            session_https_only=False,
        )
        cls.firebase_app = ensure_firebase_app(cls.emulator_settings)
        cls.db = firestore.client(app=cls.firebase_app)

    def setUp(self) -> None:
        self._clear_emulator_collections()
        self.app = create_app(settings=self.emulator_settings)
        self.app.dependency_overrides[get_firestore_db] = lambda: self.db
        self.app.dependency_overrides[get_settings] = lambda: self.emulator_settings
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self._clear_emulator_collections()

    def _clear_emulator_collections(self) -> None:
        for collection_name in COLLECTIONS:
            for snap in self.db.collection(collection_name).stream():
                snap.reference.delete()

    def _mock_firebase_verify(self, claims_by_token: dict[str, dict]):
        def _verify_id_token(token: str, app=None, check_revoked=False):
            if token not in claims_by_token:
                raise ValueError("Invalid token")
            return claims_by_token[token]

        return patch(
            "app.core.security.firebase_auth.verify_id_token",
            side_effect=_verify_id_token,
        )

    def test_7_admin_sdk_can_create_dummy_registration(self) -> None:
        doc_ref = self.db.collection("registrations").document("dummy-uid-7")
        doc_ref.set(
            {
                "id": "dummy-uid-7",
                "uid": "dummy-uid-7",
                "email": "dummy7@example.edu",
                "name": "Dummy Seven",
                "roll_number": "22CS007",
                "branch": "CSE",
                "pass_code": "PASS-EMU00007",
                "status": RegistrationStatus.REGISTERED.value,
                "registered_at": utcnow(),
                "checked_in_at": None,
                "checked_in_by": None,
            }
        )
        snap = doc_ref.get()
        self.assertTrue(snap.exists)
        self.assertEqual((snap.to_dict() or {}).get("roll_number"), "22CS007")

    def test_8_admin_sdk_can_read_dummy_registration(self) -> None:
        doc_ref = self.db.collection("registrations").document("dummy-uid-8")
        doc_ref.set(
            {
                "id": "dummy-uid-8",
                "uid": "dummy-uid-8",
                "email": "dummy8@example.edu",
                "name": "Dummy Eight",
                "roll_number": "22CS008",
                "branch": "ECE",
                "pass_code": "PASS-EMU00008",
                "status": RegistrationStatus.REGISTERED.value,
                "registered_at": utcnow(),
            }
        )
        snap = doc_ref.get()
        self.assertTrue(snap.exists)
        data = snap.to_dict() or {}
        self.assertEqual(data["email"], "dummy8@example.edu")
        self.assertEqual(data["pass_code"], "PASS-EMU00008")

    def test_9_admin_sdk_can_update_dummy_registration(self) -> None:
        doc_ref = self.db.collection("registrations").document("dummy-uid-9")
        doc_ref.set(
            {
                "id": "dummy-uid-9",
                "uid": "dummy-uid-9",
                "email": "dummy9@example.edu",
                "name": "Dummy Nine",
                "roll_number": "22CS009",
                "branch": "IT",
                "pass_code": "PASS-EMU00009",
                "status": RegistrationStatus.REGISTERED.value,
                "registered_at": utcnow(),
                "checked_in_at": None,
                "checked_in_by": None,
            }
        )
        doc_ref.update(
            {
                "status": RegistrationStatus.CHECKED_IN.value,
                "checked_in_at": utcnow(),
                "checked_in_by": "organizer@example.edu",
            }
        )
        updated = doc_ref.get().to_dict() or {}
        self.assertEqual(updated["status"], RegistrationStatus.CHECKED_IN.value)
        self.assertEqual(updated["checked_in_by"], "organizer@example.edu")

    def test_10_fastapi_registration_and_organizer_api_with_emulator(self) -> None:
        claims_map = {
            "tok-student": {
                "uid": "emu-student-10",
                "email": "student10@example.edu",
                "name": "Emulator Student",
                "email_verified": True,
            },
            "tok-organizer": {
                "uid": "emu-organizer-10",
                "email": "organizer@example.edu",
                "name": "Emulator Organizer",
                "email_verified": True,
            },
        }
        student_headers = {"Authorization": "Bearer tok-student"}
        org_headers = {"Authorization": "Bearer tok-organizer"}

        with (
            patch("app.core.security.ensure_firebase_app", return_value=self.firebase_app),
            self._mock_firebase_verify(claims_map),
        ):
            # Student registers once via FastAPI -> Firestore Emulator transaction
            create_resp = self.client.post(
                "/api/registrations",
                headers=student_headers,
                json={
                    "name": "Emulator Student",
                    "roll_number": "22CS010",
                    "branch": "CSE",
                },
            )
            self.assertEqual(create_resp.status_code, 201)
            pass_code = create_resp.json()["pass_code"]
            self.assertEqual(create_resp.json()["status"], "REGISTERED")

            # Duplicate registration rejected
            dup_resp = self.client.post(
                "/api/registrations",
                headers=student_headers,
                json={
                    "name": "Emulator Student",
                    "roll_number": "22CS999",
                    "branch": "CSE",
                },
            )
            self.assertEqual(dup_resp.status_code, 409)

            # Student blocked from organizer endpoints
            self.assertEqual(
                self.client.get("/api/organizer/registrations", headers=student_headers).status_code,
                403,
            )

            # Organizer views and checks in student
            list_resp = self.client.get(
                "/api/organizer/registrations?q=22CS010",
                headers=org_headers,
            )
            self.assertEqual(list_resp.status_code, 200)
            self.assertEqual(list_resp.json()["total_matching"], 1)

            checkin_resp = self.client.post(
                "/api/organizer/check-in",
                headers=org_headers,
                json={"identifier": pass_code},
            )
            self.assertEqual(checkin_resp.status_code, 200)
            self.assertEqual(checkin_resp.json()["status"], "CHECKED_IN")

            # Student Digital Pass reflects live CHECKED_IN status
            me_resp = self.client.get("/api/registrations/me", headers=student_headers)
            self.assertEqual(me_resp.status_code, 200)
            self.assertEqual(me_resp.json()["status"], "CHECKED_IN")

            # Undo check-in works cleanly
            undo_resp = self.client.post(
                "/api/organizer/registrations/emu-student-10/undo-check-in",
                headers=org_headers,
            )
            self.assertEqual(undo_resp.status_code, 200)
            self.assertEqual(undo_resp.json()["status"], "REGISTERED")

    def test_11_waitlist_cancel_and_autopromote_on_emulator(self) -> None:
        from datetime import timedelta
        from app.core.config import Settings as AppSettings

        admin_settings = AppSettings(
            _env_file=None,
            environment="test",
            firebase_project_id=EMULATOR_PROJECT_ID,
            admin_emails="admin@example.edu",
            organizer_emails="organizer@example.edu",
            pass_signing_secret="emulator-test-secret-12345",
        )
        self.app.dependency_overrides[get_settings] = lambda: admin_settings

        claims_map = {
            "tok-admin": {
                "uid": "emu-admin",
                "email": "admin@example.edu",
                "name": "Admin",
                "email_verified": True,
            },
            "tok-s1": {
                "uid": "emu-s1",
                "email": "s1@example.edu",
                "name": "S1",
                "email_verified": True,
            },
            "tok-s2": {
                "uid": "emu-s2",
                "email": "s2@example.edu",
                "name": "S2",
                "email_verified": True,
            },
        }
        with (
            patch("app.core.security.ensure_firebase_app", return_value=self.firebase_app),
            self._mock_firebase_verify(claims_map),
        ):
            now = utcnow()
            ev = self.client.post(
                "/api/admin/events",
                headers={"Authorization": "Bearer tok-admin"},
                json={
                    "title": "Emulator Waitlist Event",
                    "starts_at": (now + timedelta(days=1)).isoformat(),
                    "ends_at": (now + timedelta(days=1, hours=2)).isoformat(),
                    "capacity": 1,
                    "organizer_emails": ["organizer@example.edu"],
                },
            )
            self.assertEqual(ev.status_code, 201)
            event_id = ev.json()["id"]

            r1 = self.client.post(
                f"/api/events/{event_id}/register",
                headers={"Authorization": "Bearer tok-s1"},
                json={"name": "Student 1", "roll_number": "22CS501", "branch": "CSE"},
            )
            self.assertEqual(r1.status_code, 201)
            self.assertEqual(r1.json()["status"], "REGISTERED")

            r2 = self.client.post(
                f"/api/events/{event_id}/register",
                headers={"Authorization": "Bearer tok-s2"},
                json={"name": "Student 2", "roll_number": "22CS502", "branch": "CSE"},
            )
            self.assertEqual(r2.status_code, 201)
            self.assertEqual(r2.json()["status"], "WAITLISTED")

            cancel = self.client.post(
                f"/api/events/{event_id}/cancel",
                headers={"Authorization": "Bearer tok-s1"},
            )
            self.assertEqual(cancel.status_code, 200)
            self.assertEqual(cancel.json()["promoted_uid"], "emu-s2")

            s2_pass = self.client.get(
                f"/api/events/{event_id}/my-pass",
                headers={"Authorization": "Bearer tok-s2"},
            )
            self.assertEqual(s2_pass.status_code, 200)
            self.assertEqual(s2_pass.json()["status"], "REGISTERED")
            self.assertTrue(s2_pass.json()["qr_token"].startswith("QPASS1."))


if __name__ == "__main__":
    unittest.main()
