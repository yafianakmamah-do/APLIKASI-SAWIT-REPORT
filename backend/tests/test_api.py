import io
import tempfile
import unittest

from backend.app import create_app


class SawitReportApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key-with-at-least-32-bytes",
                "SQLALCHEMY_DATABASE_URI": "sqlite://",
                "SQLALCHEMY_ENGINE_OPTIONS": {},
                "UPLOAD_FOLDER": self.temp_dir.name,
                "API_PUBLIC_URL": "http://localhost:5000",
                "AUTO_CREATE_DB": True,
                "SEED_DEMO_USERS": True,
            }
        )
        self.client = self.app.test_client()
        response = self.client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        self.admin_headers = {"Authorization": f"Bearer {response.json['token']}"}
        response = self.client.post("/api/auth/login", json={"username": "karyawan", "password": "karyawan123"})
        self.employee_headers = {"Authorization": f"Bearer {response.json['token']}"}

    def tearDown(self):
        self.temp_dir.cleanup()

    def create_report(self, headers=None, title="Tes laporan mesin"):
        return self.client.post(
            "/api/reports",
            data={
                "title": title,
                "department": "Produksi",
                "category": "Kerusakan mesin",
                "location": "Stasiun Klarifikasi",
                "description": "Mesin membutuhkan pemeriksaan teknis segera.",
                "priority": "Tinggi",
                "dueAt": "2026-12-05T12:00:00+00:00",
            },
            headers=headers or self.employee_headers,
        )

    def test_employee_creates_report_and_admin_updates_status(self):
        created = self.create_report()
        self.assertEqual(created.status_code, 201)
        report_id = created.json["id"]
        self.assertEqual(created.json["status"], "Baru")
        self.assertEqual(created.json["priority"], "Tinggi")
        self.assertTrue(created.json["dueAt"])
        self.assertEqual(len(created.json["history"]), 1)

        updated = self.client.patch(
            f"/api/reports/{report_id}/status",
            json={"status": "Selesai", "note": "Mesin telah diperbaiki."},
            headers=self.admin_headers,
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json["status"], "Selesai")
        self.assertEqual(updated.json["adminNote"], "Mesin telah diperbaiki.")
        self.assertEqual(len(updated.json["history"]), 2)

        employee_notifications = self.client.get("/api/notifications", headers=self.employee_headers)
        self.assertEqual(employee_notifications.status_code, 200)
        self.assertEqual(employee_notifications.json["unreadCount"], 1)
        self.assertEqual(employee_notifications.json["notifications"][0]["reportId"], report_id)
        self.assertIn("Selesai", employee_notifications.json["notifications"][0]["message"])
        self.assertEqual(
            self.client.get("/api/notifications", headers=self.admin_headers).json["unreadCount"],
            0,
        )
        repeated_update = self.client.patch(
            f"/api/reports/{report_id}/status",
            json={"status": "Selesai", "note": "Mesin telah diperbaiki."},
            headers=self.admin_headers,
        )
        self.assertEqual(repeated_update.status_code, 200)
        self.assertEqual(
            self.client.get("/api/notifications", headers=self.employee_headers).json["unreadCount"],
            1,
        )

        marked_read = self.client.patch("/api/notifications/read", headers=self.employee_headers)
        self.assertEqual(marked_read.status_code, 200)
        self.assertEqual(marked_read.json["unreadCount"], 0)
        refreshed = self.client.get("/api/notifications", headers=self.employee_headers)
        self.assertEqual(refreshed.json["notifications"][0]["read"], True)
        self.assertEqual(refreshed.json["unreadCount"], 0)

    def test_employee_cannot_change_report_status_or_list_users(self):
        created = self.create_report()
        report_id = created.json["id"]
        denied_status = self.client.patch(
            f"/api/reports/{report_id}/status",
            json={"status": "Selesai", "note": ""},
            headers=self.employee_headers,
        )
        denied_users = self.client.get("/api/users", headers=self.employee_headers)
        self.assertEqual(denied_status.status_code, 403)
        self.assertEqual(denied_users.status_code, 403)

    def test_report_requires_description_and_rejects_bad_credentials(self):
        response = self.client.post(
            "/api/auth/login",
            json={"username": "karyawan", "password": "salah"},
        )
        self.assertEqual(response.status_code, 401)

        invalid_report = self.client.post(
            "/api/reports",
            data={
                "title": "Laporan",
                "department": "Produksi",
                "category": "Kerusakan mesin",
                "location": "Area pabrik",
                "description": "pendek",
            },
            headers=self.employee_headers,
        )
        self.assertEqual(invalid_report.status_code, 400)

    def test_employee_registration_validates_fields_and_never_grants_admin(self):
        registration = self.client.post(
            "/api/auth/register",
            json={
                "name": "Karyawan Baru",
                "username": "karyawan.baru",
                "department": "Produksi",
                "title": "Operator",
                "password": "rahasia-aman-123",
                "role": "admin",
            },
        )
        self.assertEqual(registration.status_code, 201)
        self.assertEqual(registration.json["user"]["role"], "employee")
        self.assertEqual(registration.json["user"]["username"], "karyawan.baru")
        self.assertEqual(registration.json["user"]["name"], "Karyawan Baru")

        headers = {"Authorization": f"Bearer {registration.json['token']}"}
        self.assertEqual(self.client.get("/api/users", headers=headers).status_code, 403)
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"username": "karyawan.baru", "password": "rahasia-aman-123"},
            ).status_code,
            200,
        )
        duplicate = self.client.post(
            "/api/auth/register",
            json={
                "name": "Nama Lain",
                "username": "karyawan.baru",
                "department": "Produksi",
                "password": "rahasia-aman-123",
            },
        )
        self.assertEqual(duplicate.status_code, 409)

        invalid = self.client.post(
            "/api/auth/register",
            json={
                "name": "Karyawan Baru",
                "username": "ab",
                "department": "Produksi",
                "password": "pendek",
            },
        )
        self.assertEqual(invalid.status_code, 400)

    def test_user_can_update_own_name_and_report_uses_updated_name(self):
        created = self.create_report()
        updated = self.client.patch(
            "/api/auth/me",
            json={"name": "Nama Baru"},
            headers=self.employee_headers,
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json["name"], "Nama Baru")

        reports = self.client.get("/api/reports", headers=self.employee_headers)
        self.assertEqual(reports.json["reports"][0]["id"], created.json["id"])
        self.assertEqual(reports.json["reports"][0]["reporter"], "Nama Baru")

        invalid = self.client.patch(
            "/api/auth/me",
            json={"name": "A"},
            headers=self.employee_headers,
        )
        self.assertEqual(invalid.status_code, 400)

    def test_user_can_change_password_only_with_valid_current_password(self):
        unauthenticated = self.client.post(
            "/api/auth/password",
            json={"currentPassword": "karyawan123", "newPassword": "password-baru-123"},
        )
        self.assertEqual(unauthenticated.status_code, 401)

        wrong_current = self.client.post(
            "/api/auth/password",
            json={"currentPassword": "salah", "newPassword": "password-baru-123"},
            headers=self.employee_headers,
        )
        self.assertEqual(wrong_current.status_code, 400)

        short_password = self.client.post(
            "/api/auth/password",
            json={"currentPassword": "karyawan123", "newPassword": "pendek"},
            headers=self.employee_headers,
        )
        self.assertEqual(short_password.status_code, 400)

        changed = self.client.post(
            "/api/auth/password",
            json={"currentPassword": "karyawan123", "newPassword": "password-baru-123"},
            headers=self.employee_headers,
        )
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"username": "karyawan", "password": "karyawan123"},
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"username": "karyawan", "password": "password-baru-123"},
            ).status_code,
            200,
        )

    def test_admin_can_manage_assets_and_duplicate_code_is_rejected(self):
        missing = self.client.post(
            "/api/assets",
            json={"code": "", "name": "", "location": ""},
            headers=self.admin_headers,
        )
        self.assertEqual(missing.status_code, 400)

        created = self.client.post(
            "/api/assets",
            json={"code": "STM-TEST", "name": "Pompa Test", "location": "Stasiun Klarifikasi"},
            headers=self.admin_headers,
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json["code"], "STM-TEST")

        duplicate = self.client.post(
            "/api/assets",
            json={"code": "STM-TEST", "name": "Pompa Duplikat", "location": "Workshop"},
            headers=self.admin_headers,
        )
        self.assertEqual(duplicate.status_code, 409)

        listed = self.client.get("/api/assets", headers=self.admin_headers)
        self.assertEqual(listed.status_code, 200)
        listed_codes = {asset["code"] for asset in listed.json["assets"]}
        self.assertIn("STM-TEST", listed_codes)
        self.assertIn("STM-001", listed_codes)
        self.assertIn("STM-004", listed_codes)

    def test_admin_can_create_category_and_used_category_cannot_be_deleted(self):
        created = self.client.post(
            "/api/categories",
            json={"name": "Utilitas"},
            headers=self.admin_headers,
        )
        self.assertEqual(created.status_code, 201)

        deleted = self.client.delete("/api/categories/Utilitas", headers=self.admin_headers)
        self.assertEqual(deleted.status_code, 204)
        self.create_report()
        protected = self.client.delete("/api/categories/Kerusakan%20mesin", headers=self.admin_headers)
        self.assertEqual(protected.status_code, 409)

    def test_employee_uploads_photo_and_admin_deletes_report(self):
        created = self.client.post(
            "/api/reports",
            data={
                "title": "Bukti foto pompa",
                "department": "Produksi",
                "category": "Kerusakan mesin",
                "location": "Stasiun Klarifikasi",
                "description": "Foto mendukung pemeriksaan pompa yang dilaporkan.",
                "photo": (io.BytesIO(b"demo image"), "pompa.jpg", "image/jpeg"),
            },
            headers=self.employee_headers,
            content_type="multipart/form-data",
        )
        self.assertEqual(created.status_code, 201)
        self.assertIn("/uploads/", created.json["photo"])

        deleted = self.client.delete(f"/api/reports/{created.json['id']}", headers=self.admin_headers)
        self.assertEqual(deleted.status_code, 204)


if __name__ == "__main__":
    unittest.main()
