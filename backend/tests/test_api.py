"""Comprehensive API tests covering all 10 features, signed QR passes, waitlist, roles, export, and feedback."""

import base64
import copy
import json
import unittest
from datetime import timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.firebase import _parse_credentials_json, get_firestore_db
from app.main import create_app
from app.models.enums import utcnow


class FakeSnapshot:
    def __init__(self, doc_ref, data: dict | None) -> None:
        self.id = doc_ref.id
        self.reference = doc_ref
        self._data = copy.deepcopy(data)

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> dict | None:
        return copy.deepcopy(self._data)


class FakeDocumentRef:
    def __init__(self, store: dict[str, dict], collection_name: str, doc_id: str) -> None:
        self._store = store
        self._collection = collection_name
        self.id = doc_id

    def get(self, transaction=None) -> FakeSnapshot:
        col = self._store.setdefault(self._collection, {})
        return FakeSnapshot(self, col.get(self.id))

    def set(self, data: dict) -> None:
        col = self._store.setdefault(self._collection, {})
        col[self.id] = copy.deepcopy(data)

    def update(self, updates: dict) -> None:
        col = self._store.setdefault(self._collection, {})
        if self.id not in col:
            raise KeyError(f"Document {self._collection}/{self.id} does not exist")
        col[self.id].update(copy.deepcopy(updates))

    def delete(self) -> None:
        col = self._store.setdefault(self._collection, {})
        col.pop(self.id, None)


class FakeQuery:
    def __init__(self, store: dict[str, dict], collection_name: str) -> None:
        self._store = store
        self._collection = collection_name
        self._filters: list[tuple[str, str, object]] = []
        self._order_by: tuple[str, bool] | None = None
        self._limit: int | None = None

    def where(self, *, filter) -> "FakeQuery":
        next_q = self._clone()
        next_q._filters.append((filter.field_path, filter.op_string, filter.value))
        return next_q

    def order_by(self, field_path: str, direction: str = "ASCENDING") -> "FakeQuery":
        next_q = self._clone()
        descending = str(direction).upper() == "DESCENDING"
        next_q._order_by = (field_path, descending)
        return next_q

    def limit(self, count: int) -> "FakeQuery":
        next_q = self._clone()
        next_q._limit = count
        return next_q

    def _clone(self) -> "FakeQuery":
        clone = FakeQuery(self._store, self._collection)
        clone._filters = list(self._filters)
        clone._order_by = self._order_by
        clone._limit = self._limit
        return clone

    def _matched(self) -> list[FakeSnapshot]:
        col = self._store.get(self._collection, {})
        results: list[FakeSnapshot] = []
        for doc_id, data in col.items():
            ok = True
            for field_path, op_string, expected in self._filters:
                actual = data.get(field_path)
                if op_string == "==" and actual != expected:
                    ok = False
                    break
            if ok:
                ref = FakeDocumentRef(self._store, self._collection, doc_id)
                results.append(FakeSnapshot(ref, data))

        if self._order_by is not None:
            field_path, descending = self._order_by
            results.sort(
                key=lambda snap: (snap.to_dict() or {}).get(field_path) or 0,
                reverse=descending,
            )

        if self._limit is not None:
            results = results[: self._limit]

        return results

    def get(self, transaction=None) -> list[FakeSnapshot]:
        return self._matched()

    def stream(self):
        return iter(self._matched())


class FakeCollectionRef(FakeQuery):
    def document(self, doc_id: str) -> FakeDocumentRef:
        return FakeDocumentRef(self._store, self._collection, doc_id)


class FakeTransaction:
    _max_attempts = 1
    _read_only = False
    _id = b"fake-txn"

    def __init__(self, store: dict[str, dict]) -> None:
        self._store = store
        self._ops: list[tuple[str, FakeDocumentRef, dict | None]] = []

    def _clean_up(self) -> None:
        self._ops.clear()

    def _begin(self, retry_id=None) -> None:
        pass

    def _commit(self) -> None:
        for op, ref, payload in self._ops:
            if op == "set":
                ref.set(payload)
            elif op == "update":
                ref.update(payload)
            elif op == "delete":
                ref.delete()

    def _rollback(self) -> None:
        self._ops.clear()

    def set(self, ref: FakeDocumentRef, data: dict) -> None:
        self._ops.append(("set", ref, copy.deepcopy(data)))

    def update(self, ref: FakeDocumentRef, updates: dict) -> None:
        self._ops.append(("update", ref, copy.deepcopy(updates)))

    def delete(self, ref: FakeDocumentRef) -> None:
        self._ops.append(("delete", ref, None))


class FakeFirestoreDB:
    def __init__(self) -> None:
        self.store: dict[str, dict[str, dict]] = {}

    def collection(self, name: str) -> FakeCollectionRef:
        return FakeCollectionRef(self.store, name)

    def transaction(self) -> FakeTransaction:
        return FakeTransaction(self.store)


class FirebaseCampusEventAPITestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.fake_db = FakeFirestoreDB()
        self.test_settings = Settings(
            _env_file=None,
            environment="test",
            pass_signing_secret="unit-test-hmac-secret-key-1234567890",
            default_event_capacity=100,
            firebase_project_id="campus-event-test",
            firebase_api_key="AIzaSyFakeWebApiKey",
            firebase_auth_domain="campus-event-test.firebaseapp.com",
            firebase_app_id="1:123456:web:abcdef",
            admin_emails="admin@campus.edu",
            organizer_emails="organizer@campus.edu, lead.coord@campus.edu",
            allowed_email_domains="",
            session_https_only=False,
        )

        self.app = create_app(settings=self.test_settings)
        self.app.dependency_overrides[get_firestore_db] = lambda: self.fake_db
        self.app.dependency_overrides[get_settings] = lambda: self.test_settings

        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()

    def _auth_headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def _mock_firebase_verify(self, claims_by_token: dict[str, dict]):
        def _verify_id_token(token: str, app=None, check_revoked=False):
            if token not in claims_by_token:
                raise ValueError("Invalid token")
            return claims_by_token[token]

        return patch(
            "app.core.security.firebase_auth.verify_id_token",
            side_effect=_verify_id_token,
        )

    def test_health_and_public_firebase_config(self) -> None:
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"status": "ok", "backend": "firebase"})

        head_health = self.client.head("/api/health")
        self.assertEqual(head_health.status_code, 200)

        root_res = self.client.get("/")
        self.assertEqual(root_res.status_code, 200)
        self.assertEqual(root_res.json()["health"], "/api/health")
        self.assertEqual(root_res.json()["docs"], "/docs")

        render_settings = Settings(
            _env_file=None,
            render_external_url="https://campus-event-api.onrender.com/",
        )
        self.assertIn(
            "https://campus-event-api.onrender.com",
            render_settings.cors_origin_list,
        )

        payload = {"project_id": "demo-project", "type": "service_account"}
        encoded = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
        self.assertEqual(_parse_credentials_json(json.dumps(payload)), payload)
        self.assertEqual(_parse_credentials_json(encoded), payload)
        with self.assertRaises(RuntimeError):
            _parse_credentials_json("not-valid-base64!")

        cfg = self.client.get("/api/auth/config")
        self.assertEqual(cfg.status_code, 200)
        body = cfg.json()
        self.assertTrue(body["firebase_web_configured"])
        self.assertEqual(body["firebase"]["projectId"], "campus-event-test")

    def test_unauthenticated_access_blocked(self) -> None:
        me = self.client.get("/api/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(
            me.json(),
            {"authenticated": False, "user": None, "registration": None, "notifications": []},
        )

        self.assertEqual(
            self.client.post(
                "/api/registrations",
                json={"name": "Alice", "roll_number": "CS001", "branch": "CSE"},
            ).status_code,
            401,
        )
        self.assertEqual(self.client.get("/api/registrations/me").status_code, 401)
        self.assertEqual(self.client.get("/api/organizer/registrations").status_code, 401)
        self.assertEqual(self.client.get("/api/organizer/stats").status_code, 401)
        self.assertEqual(
            self.client.post("/api/organizer/check-in", json={"identifier": "CS001"}).status_code,
            401,
        )

    def test_firebase_session_cookie_login_and_logout(self) -> None:
        claims_map = {
            "tok-student": {
                "uid": "uid-alice",
                "email": "alice@campus.edu",
                "name": "Alice",
                "email_verified": True,
                "picture": "https://example.com/alice.png",
            }
        }
        with (
            patch("app.core.security.ensure_firebase_app", return_value=None),
            self._mock_firebase_verify(claims_map),
            patch(
                "app.core.security.firebase_auth.create_session_cookie",
                return_value="signed-firebase-session-cookie",
            ),
            patch(
                "app.core.security.firebase_auth.verify_session_cookie",
                return_value=claims_map["tok-student"],
            ),
        ):
            session_resp = self.client.post(
                "/api/auth/session",
                json={"id_token": "tok-student"},
            )
            self.assertEqual(session_resp.status_code, 200)
            self.assertTrue(session_resp.json()["authenticated"])
            self.assertEqual(session_resp.json()["user"]["role"], "student")
            self.assertIn("__session", session_resp.cookies)

            me = self.client.get("/api/auth/me")
            self.assertTrue(me.json()["authenticated"])

            logout = self.client.post("/api/auth/logout")
            self.assertEqual(logout.status_code, 200)
            self.assertEqual(logout.json(), {"ok": True})

            me_after = self.client.get("/api/auth/me")
            self.assertFalse(me_after.json()["authenticated"])

    def test_unverified_email_and_domain_restriction(self) -> None:
        self.test_settings.allowed_email_domains = "msit.edu.in"
        claims_map = {
            "tok-unverified": {
                "uid": "uid-1",
                "email": "bob@msit.edu.in",
                "email_verified": False,
            },
            "tok-outsider": {
                "uid": "uid-2",
                "email": "outsider@gmail.com",
                "email_verified": True,
            },
            "tok-campus": {
                "uid": "uid-3",
                "email": "student@msit.edu.in",
                "email_verified": True,
            },
            "tok-org": {
                "uid": "uid-4",
                "email": "organizer@campus.edu",
                "email_verified": True,
            },
        }
        with (
            patch("app.core.security.ensure_firebase_app", return_value=None),
            self._mock_firebase_verify(claims_map),
        ):
            self.assertEqual(
                self.client.get("/api/auth/me", headers=self._auth_headers("tok-unverified")).status_code,
                403,
            )
            self.assertEqual(
                self.client.get("/api/auth/me", headers=self._auth_headers("tok-outsider")).status_code,
                403,
            )
            self.assertEqual(
                self.client.get("/api/auth/me", headers=self._auth_headers("tok-campus")).status_code,
                200,
            )
            org_me = self.client.get("/api/auth/me", headers=self._auth_headers("tok-org"))
            self.assertEqual(org_me.status_code, 200)
            self.assertTrue(org_me.json()["user"]["is_organizer"])

    def test_signed_qr_pass_forged_rejection_and_duplicate_scan_message(self) -> None:
        claims_map = {
            "tok-alice": {
                "uid": "uid-alice",
                "email": "alice@msit.edu.in",
                "name": "Alice",
                "email_verified": True,
            },
            "tok-org": {
                "uid": "uid-org",
                "email": "organizer@campus.edu",
                "name": "Organizer",
                "email_verified": True,
            },
        }
        with (
            patch("app.core.security.ensure_firebase_app", return_value=None),
            self._mock_firebase_verify(claims_map),
        ):
            reg = self.client.post(
                "/api/registrations",
                headers=self._auth_headers("tok-alice"),
                json={"name": "Alice", "roll_number": "22CS101", "branch": "CSE"},
            )
            self.assertEqual(reg.status_code, 201)
            qr_token = reg.json()["qr_token"]
            self.assertTrue(qr_token.startswith("QPASS1."))

            # Tampered / forged QR signature must be rejected
            forged = qr_token[:-4] + "ZZZZ"
            forged_resp = self.client.post(
                "/api/organizer/check-in",
                headers=self._auth_headers("tok-org"),
                json={"identifier": forged},
            )
            self.assertEqual(forged_resp.status_code, 400)
            self.assertIn("signature", forged_resp.json()["detail"].lower())

            # Valid signed QR token checks in
            ok_resp = self.client.post(
                "/api/organizer/check-in",
                headers=self._auth_headers("tok-org"),
                json={"identifier": qr_token},
            )
            self.assertEqual(ok_resp.status_code, 200)
            self.assertEqual(ok_resp.json()["status"], "CHECKED_IN")

            # Duplicate scan shows timestamp message
            dup_resp = self.client.post(
                "/api/organizer/check-in",
                headers=self._auth_headers("tok-org"),
                json={"identifier": qr_token},
            )
            self.assertEqual(dup_resp.status_code, 409)
            self.assertTrue(dup_resp.json()["detail"].startswith("Already checked in at "))

    def test_capacity_waitlist_cancel_autopromote_and_feedback(self) -> None:
        claims_map = {
            "tok-admin": {
                "uid": "uid-admin",
                "email": "admin@campus.edu",
                "name": "Admin",
                "email_verified": True,
            },
            "tok-org1": {
                "uid": "uid-org1",
                "email": "organizer@campus.edu",
                "name": "Org 1",
                "email_verified": True,
            },
            "tok-org2": {
                "uid": "uid-org2",
                "email": "lead.coord@campus.edu",
                "name": "Org 2",
                "email_verified": True,
            },
            "tok-s1": {
                "uid": "uid-s1",
                "email": "s1@msit.edu.in",
                "name": "Student One",
                "email_verified": True,
            },
            "tok-s2": {
                "uid": "uid-s2",
                "email": "s2@msit.edu.in",
                "name": "Student Two",
                "email_verified": True,
            },
        }
        with (
            patch("app.core.security.ensure_firebase_app", return_value=None),
            self._mock_firebase_verify(claims_map),
        ):
            now = utcnow()
            # Student cannot create an event
            self.assertEqual(
                self.client.post(
                    "/api/admin/events",
                    headers=self._auth_headers("tok-s1"),
                    json={
                        "title": "Blocked Event",
                        "starts_at": (now + timedelta(days=1)).isoformat(),
                        "ends_at": (now + timedelta(days=1, hours=2)).isoformat(),
                        "capacity": 1,
                    },
                ).status_code,
                403,
            )

            # Admin creates a 1-seat event assigned ONLY to organizer@campus.edu
            ev_resp = self.client.post(
                "/api/admin/events",
                headers=self._auth_headers("tok-admin"),
                json={
                    "title": "AI Workshop",
                    "venue": "Lab 101",
                    "starts_at": (now + timedelta(days=2)).isoformat(),
                    "ends_at": (now + timedelta(days=2, hours=3)).isoformat(),
                    "capacity": 1,
                    "organizer_emails": ["organizer@campus.edu"],
                },
            )
            self.assertEqual(ev_resp.status_code, 201)
            event_id = ev_resp.json()["id"]

            # Unassigned organizer (lead.coord) cannot manage AI Workshop
            self.assertEqual(
                self.client.get(
                    f"/api/organizer/events/{event_id}/registrations",
                    headers=self._auth_headers("tok-org2"),
                ).status_code,
                403,
            )

            # Student 1 takes the 1 available seat
            r1 = self.client.post(
                f"/api/events/{event_id}/register",
                headers=self._auth_headers("tok-s1"),
                json={"name": "=EvilFormula", "roll_number": "22CS001", "branch": "CSE"},
            )
            self.assertEqual(r1.status_code, 201)
            self.assertEqual(r1.json()["status"], "REGISTERED")
            s1_qr = r1.json()["qr_token"]

            # Student 2 goes onto the waitlist at #1 (no QR token yet)
            r2 = self.client.post(
                f"/api/events/{event_id}/register",
                headers=self._auth_headers("tok-s2"),
                json={"name": "Student Two", "roll_number": "22CS002", "branch": "ECE"},
            )
            self.assertEqual(r2.status_code, 201)
            self.assertEqual(r2.json()["status"], "WAITLISTED")
            self.assertEqual(r2.json()["waitlist_position"], 1)
            self.assertIsNone(r2.json()["qr_token"])

            # Student 1 cancels -> Student 2 auto-promoted & Student 1's QR invalidated
            cancel_resp = self.client.post(
                f"/api/events/{event_id}/cancel",
                headers=self._auth_headers("tok-s1"),
            )
            self.assertEqual(cancel_resp.status_code, 200)
            self.assertEqual(cancel_resp.json()["promoted_uid"], "uid-s2")

            # Student 1's old QR pass fails check-in
            cancelled_scan = self.client.post(
                f"/api/organizer/events/{event_id}/check-in",
                headers=self._auth_headers("tok-org1"),
                json={"identifier": s1_qr},
            )
            self.assertEqual(cancelled_scan.status_code, 409)

            # Student 2 now holds an active REGISTERED pass with a signed QR token
            s2_pass = self.client.get(
                f"/api/events/{event_id}/my-pass",
                headers=self._auth_headers("tok-s2"),
            )
            self.assertEqual(s2_pass.status_code, 200)
            self.assertEqual(s2_pass.json()["status"], "REGISTERED")
            self.assertIsNotNone(s2_pass.json()["qr_token"])

            # Feedback blocked BEFORE check-in
            self.assertEqual(
                self.client.post(
                    f"/api/events/{event_id}/feedback",
                    headers=self._auth_headers("tok-s2"),
                    json={"rating": 5, "comment": "Too early"},
                ).status_code,
                403,
            )

            # Offline batch sync checks in Student 2
            batch = self.client.post(
                f"/api/organizer/events/{event_id}/check-in/batch",
                headers=self._auth_headers("tok-org1"),
                json={
                    "scans": [
                        {
                            "client_scan_id": "scan-1",
                            "identifier": s2_pass.json()["qr_token"],
                        }
                    ]
                },
            )
            self.assertEqual(batch.status_code, 200)
            self.assertEqual(batch.json()["synced_count"], 1)

            # Feedback succeeds AFTER check-in, and blocks duplicates
            fb = self.client.post(
                f"/api/events/{event_id}/feedback",
                headers=self._auth_headers("tok-s2"),
                json={"rating": 5, "comment": "Great workshop!"},
            )
            self.assertEqual(fb.status_code, 201)
            self.assertEqual(
                self.client.post(
                    f"/api/events/{event_id}/feedback",
                    headers=self._auth_headers("tok-s2"),
                    json={"rating": 4, "comment": "Duplicate"},
                ).status_code,
                409,
            )

            # CSV export works and sanitizes formula-injection prefix '='
            csv_resp = self.client.get(
                f"/api/organizer/events/{event_id}/export.csv",
                headers=self._auth_headers("tok-org1"),
            )
            self.assertEqual(csv_resp.status_code, 200)
            self.assertIn("'=EvilFormula", csv_resp.text)
            self.assertIn("Student Two", csv_resp.text)

            # Analytics overview reflects attendance and rating
            analytics = self.client.get(
                "/api/organizer/analytics",
                headers=self._auth_headers("tok-org1"),
            )
            self.assertEqual(analytics.status_code, 200)
            ai_stats = next(e for e in analytics.json()["events"] if e["event_id"] == event_id)
            self.assertEqual(ai_stats["checked_in"], 1)
            self.assertEqual(ai_stats["cancelled"], 1)
            self.assertEqual(ai_stats["feedback_count"], 1)
            self.assertEqual(ai_stats["average_rating"], 5.0)

    def test_student_registration_once_and_digital_pass(self) -> None:
        claims_map = {
            "tok-alice": {
                "uid": "uid-alice",
                "email": "alice@msit.edu.in",
                "name": "Alice",
                "email_verified": True,
            },
            "tok-charlie": {
                "uid": "uid-charlie",
                "email": "charlie@msit.edu.in",
                "name": "Charlie",
                "email_verified": True,
            },
        }
        with (
            patch("app.core.security.ensure_firebase_app", return_value=None),
            self._mock_firebase_verify(claims_map),
        ):
            mismatch = self.client.post(
                "/api/registrations",
                headers=self._auth_headers("tok-alice"),
                json={
                    "name": "Alice",
                    "roll_number": "22CS/101",
                    "branch": "CSE",
                    "email": "other@msit.edu.in",
                },
            )
            self.assertEqual(mismatch.status_code, 400)

            created = self.client.post(
                "/api/registrations",
                headers=self._auth_headers("tok-alice"),
                json={
                    "name": "Alice Verma",
                    "roll_number": "22cs/101",
                    "branch": "CSE",
                    "phone": "9876543210",
                    "year": "3rd Year",
                },
            )
            self.assertEqual(created.status_code, 201)
            pass_data = created.json()
            self.assertEqual(pass_data["id"], "uid-alice")
            self.assertTrue(pass_data["pass_code"].startswith("PASS-"))
            self.assertEqual(pass_data["roll_number"], "22CS/101")
            self.assertEqual(pass_data["status"], "REGISTERED")

            dup_user = self.client.post(
                "/api/registrations",
                headers=self._auth_headers("tok-alice"),
                json={
                    "name": "Alice Verma",
                    "roll_number": "22CS/999",
                    "branch": "CSE",
                },
            )
            self.assertEqual(dup_user.status_code, 409)

            my_pass = self.client.get("/api/registrations/me", headers=self._auth_headers("tok-alice"))
            self.assertEqual(my_pass.status_code, 200)
            self.assertEqual(my_pass.json()["pass_code"], pass_data["pass_code"])

            dup_roll = self.client.post(
                "/api/registrations",
                headers=self._auth_headers("tok-charlie"),
                json={
                    "name": "Charlie",
                    "roll_number": "22CS/101",
                    "branch": "ECE",
                },
            )
            self.assertEqual(dup_roll.status_code, 409)


if __name__ == "__main__":
    unittest.main()
