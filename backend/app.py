import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

import jwt
from dotenv import load_dotenv
from flask import Flask, current_app, g, jsonify, request, send_from_directory, Response
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

load_dotenv()

db = SQLAlchemy()

DEFAULT_CATEGORIES = (
    "Kegiatan operasional",
    "Kerusakan mesin",
    "Kendala produksi",
    "Kebersihan dan lingkungan",
    "Keselamatan kerja (K3)",
    "Lainnya",
)
REPORT_STATUSES = ("Baru", "Sedang diproses", "Selesai", "Ditolak")
REPORT_PRIORITIES = ("Normal", "Tinggi", "Darurat")
ALLOWED_IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    name = db.Column(db.String(150), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="employee")
    title = db.Column(db.String(120), nullable=False, default="Karyawan")
    department = db.Column(db.String(120), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "name": self.name,
            "role": self.role,
            "title": self.title,
            "department": self.department,
            "initials": "".join(part[0] for part in self.name.split()[:2]).upper(),
        }


class ReportCategory(db.Model):
    __tablename__ = "report_categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class Report(db.Model):
    __tablename__ = "reports"

    id = db.Column(db.String(40), primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    reporter_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    department = db.Column(db.String(120), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey("report_categories.id"), nullable=False)
    location = db.Column(db.String(180), nullable=False)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    description = db.Column(db.Text, nullable=False)
    priority = db.Column(db.String(20), nullable=False, default="Normal")
    due_at = db.Column(db.DateTime(timezone=True), nullable=True)
    status = db.Column(db.String(30), nullable=False, default="Baru")
    admin_note = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    reporter = db.relationship("User", foreign_keys=[reporter_id])
    category = db.relationship("ReportCategory")
    photos = db.relationship("ReportPhoto", cascade="all, delete-orphan", order_by="ReportPhoto.created_at")
    history = db.relationship("ReportStatusHistory", cascade="all, delete-orphan", order_by="ReportStatusHistory.created_at")
    notifications = db.relationship("Notification", cascade="all, delete-orphan")

    def to_dict(self):
        initial_photo = next((photo for photo in self.photos if getattr(photo, "kind", "initial") == "initial"), None)
        completion_photo = next((photo for photo in self.photos if getattr(photo, "kind", "initial") == "completion"), None)
        comments = db.session.execute(
            select(ReportComment).where(ReportComment.report_id == self.id).order_by(ReportComment.created_at.asc())
        ).scalars()
        return {
            "id": self.id,
            "title": self.title,
            "reporter": self.reporter.name,
            "reporterId": self.reporter_id,
            "department": self.department,
            "category": self.category.name,
            "location": self.location,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "description": self.description,
            "priority": self.priority,
            "dueAt": isoformat(self.due_at) if self.due_at else "",
            "photo": initial_photo.url if initial_photo else "",
            "completionPhoto": completion_photo.url if completion_photo else "",
            "status": self.status,
            "adminNote": self.admin_note,
            "createdAt": isoformat(self.created_at),
            "history": [
                {"status": entry.status, "note": entry.note, "at": isoformat(entry.created_at)}
                for entry in self.history
            ],
            "comments": [
                {
                    "id": comment.id,
                    "actor": comment.actor.name,
                    "role": comment.actor.role,
                    "message": comment.message,
                    "createdAt": isoformat(comment.created_at),
                }
                for comment in comments
            ],
        }


class ReportPhoto(db.Model):
    __tablename__ = "report_photos"

    id = db.Column(db.Integer, primary_key=True)
    report_id = db.Column(db.String(40), db.ForeignKey("reports.id", ondelete="CASCADE"), nullable=False)
    file_name = db.Column(db.String(255), nullable=False)
    mime_type = db.Column(db.String(80), nullable=False)
    kind = db.Column(db.String(20), nullable=False, default="initial")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    @property
    def url(self):
        base_url = current_app.config["API_PUBLIC_URL"].rstrip("/")
        return f"{base_url}/uploads/{self.file_name}"


class ReportStatusHistory(db.Model):
    __tablename__ = "report_status_history"

    id = db.Column(db.Integer, primary_key=True)
    report_id = db.Column(db.String(40), db.ForeignKey("reports.id", ondelete="CASCADE"), nullable=False)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    status = db.Column(db.String(30), nullable=False)
    note = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class ReportComment(db.Model):
    __tablename__ = "report_comments"

    id = db.Column(db.Integer, primary_key=True)
    report_id = db.Column(db.String(40), db.ForeignKey("reports.id", ondelete="CASCADE"), nullable=False)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    actor = db.relationship("User", foreign_keys=[actor_id])


class PlantAsset(db.Model):
    __tablename__ = "plant_assets"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), unique=True, nullable=False)
    name = db.Column(db.String(150), nullable=False)
    location = db.Column(db.String(180), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "location": self.location,
            "active": self.is_active,
        }


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    action = db.Column(db.String(80), nullable=False)
    entity = db.Column(db.String(80), nullable=False)
    entity_id = db.Column(db.String(80), nullable=False)
    detail = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    actor = db.relationship("User", foreign_keys=[actor_id])


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    report_id = db.Column(db.String(40), db.ForeignKey("reports.id", ondelete="CASCADE"), nullable=False)
    message = db.Column(db.String(255), nullable=False)
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            "id": self.id,
            "reportId": self.report_id,
            "message": self.message,
            "read": self.is_read,
            "createdAt": isoformat(self.created_at),
        }


def isoformat(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def json_error(message, status_code):
    return jsonify({"message": message}), status_code


def parse_json():
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def add_audit(actor, action, entity, entity_id, detail=""):
    db.session.add(AuditLog(
        actor_id=actor.id,
        action=action,
        entity=entity,
        entity_id=str(entity_id),
        detail=detail,
    ))


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY", "local-dev-key-change-before-deploy"),
        SQLALCHEMY_DATABASE_URI=os.getenv(
            "DATABASE_URL",
            (
                "mysql+pymysql://sawitreport:"
                f"{os.getenv('DB_PASSWORD', 'sawitreport-local-db')}"
                "@127.0.0.1:3306/sawitreport?charset=utf8mb4"
            ),
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True},
        UPLOAD_FOLDER=os.getenv("UPLOAD_FOLDER", str(Path(__file__).parent / "uploads")),
        API_PUBLIC_URL=os.getenv("API_PUBLIC_URL", "http://localhost:5000"),
        MAX_CONTENT_LENGTH=6 * 1024 * 1024,
        AUTO_CREATE_DB=os.getenv("AUTO_CREATE_DB", "true").lower() == "true",
        SEED_DEMO_USERS=os.getenv("SEED_DEMO_USERS", "true").lower() == "true",
    )
    if test_config:
        app.config.update(test_config)
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    db.init_app(app)

    allowed_origins = os.getenv("CORS_ORIGINS", "*").split(",")
    CORS(app, resources={r"/api/*": {"origins": [origin.strip() for origin in allowed_origins]}})

    @app.errorhandler(413)
    def request_too_large(_error):
        return json_error("Ukuran permintaan terlalu besar. Foto maksimal 5 MB.", 413)

    @app.errorhandler(IntegrityError)
    def integrity_error(_error):
        db.session.rollback()
        return json_error("Data duplikat atau masih digunakan oleh laporan lain.", 409)

    @app.errorhandler(404)
    def not_found(_error):
        if request.path.startswith("/api/"):
            return json_error("Endpoint atau data tidak ditemukan.", 404)
        return _error

    @app.get("/api/health")
    def health():
        db.session.execute(select(1))
        return jsonify({"status": "ok", "service": "SAWITREPORT API"})

    @app.post("/api/auth/login")
    def login():
        payload = parse_json()
        username = str(payload.get("username", "")).strip()
        password = str(payload.get("password", ""))
        user = db.session.execute(select(User).where(User.username == username)).scalar_one_or_none()
        if user is None or not check_password_hash(user.password_hash, password):
            return json_error("Username atau kata sandi tidak sesuai.", 401)
        token = jwt.encode(
            {
                "sub": str(user.id),
                "exp": datetime.now(timezone.utc) + timedelta(hours=12),
                "iat": datetime.now(timezone.utc),
            },
            current_app.config["SECRET_KEY"],
            algorithm="HS256",
        )
        return jsonify({"token": token, "user": user.to_dict()})

    @app.post("/api/auth/register")
    def register():
        payload = parse_json()
        name = str(payload.get("name", "")).strip()
        username = str(payload.get("username", "")).strip().lower()
        department = str(payload.get("department", "")).strip()
        title = str(payload.get("title", "")).strip() or "Karyawan"
        password = str(payload.get("password", ""))

        if len(name) < 2 or len(name) > 150:
            return json_error("Nama lengkap wajib diisi (2–150 karakter).", 400)
        if not re.fullmatch(r"[a-z0-9._-]{3,32}", username):
            return json_error("Username 3–32 karakter: gunakan huruf kecil, angka, titik, garis bawah, atau tanda hubung.", 400)
        if len(department) < 2 or len(department) > 120:
            return json_error("Departemen/bagian wajib diisi (2–120 karakter).", 400)
        if len(title) > 120:
            return json_error("Jabatan maksimal 120 karakter.", 400)
        if len(password) < 8 or len(password) > 128:
            return json_error("Kata sandi harus terdiri dari 8–128 karakter.", 400)
        if db.session.execute(select(User.id).where(User.username == username)).first():
            return json_error("Username sudah digunakan. Pilih username yang lain.", 409)

        user = User(
            username=username,
            password_hash=generate_password_hash(password),
            name=name,
            role="employee",
            title=title,
            department=department,
        )
        db.session.add(user)
        db.session.flush()
        token = jwt.encode(
            {
                "sub": str(user.id),
                "exp": datetime.now(timezone.utc) + timedelta(hours=12),
                "iat": datetime.now(timezone.utc),
            },
            current_app.config["SECRET_KEY"],
            algorithm="HS256",
        )
        db.session.commit()
        return jsonify({"token": token, "user": user.to_dict()}), 201

    def authenticated(handler):
        @wraps(handler)
        def wrapped(*args, **kwargs):
            authorization = request.headers.get("Authorization", "")
            scheme, _, token = authorization.partition(" ")
            if scheme.lower() != "bearer" or not token:
                return json_error("Silakan masuk terlebih dahulu.", 401)
            try:
                claims = jwt.decode(token, current_app.config["SECRET_KEY"], algorithms=["HS256"])
                user = db.session.get(User, int(claims["sub"]))
            except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
                return json_error("Sesi tidak valid atau sudah berakhir. Silakan masuk kembali.", 401)
            if user is None:
                return json_error("Pengguna tidak ditemukan.", 401)
            g.current_user = user
            return handler(*args, **kwargs)

        return wrapped

    def admin_only(handler):
        @wraps(handler)
        @authenticated
        def wrapped(*args, **kwargs):
            if g.current_user.role != "admin":
                return json_error("Akses hanya untuk administrator.", 403)
            return handler(*args, **kwargs)

        return wrapped

    def get_report_or_error(report_id):
        report = db.session.get(Report, report_id)
        if report is None:
            return None, json_error("Laporan tidak ditemukan.", 404)
        if g.current_user.role != "admin" and report.reporter_id != g.current_user.id:
            return None, json_error("Anda tidak memiliki akses ke laporan ini.", 403)
        return report, None

    @app.get("/api/auth/me")
    @authenticated
    def current_profile():
        return jsonify(g.current_user.to_dict())

    @app.get("/api/notifications")
    @authenticated
    def notifications():
        records = db.session.execute(
            select(Notification)
            .where(Notification.user_id == g.current_user.id)
            .order_by(Notification.created_at.desc())
            .limit(40)
        ).scalars().all()
        unread_count = db.session.execute(
            select(func.count(Notification.id)).where(
                Notification.user_id == g.current_user.id,
                Notification.is_read.is_(False),
            )
        ).scalar_one()
        return jsonify({
            "notifications": [item.to_dict() for item in records],
            "unreadCount": unread_count,
        })

    @app.patch("/api/notifications/read")
    @authenticated
    def mark_notifications_read():
        records = db.session.execute(
            select(Notification).where(
                Notification.user_id == g.current_user.id,
                Notification.is_read.is_(False),
            )
        ).scalars()
        for item in records:
            item.is_read = True
        db.session.commit()
        return jsonify({"unreadCount": 0})

    @app.patch("/api/auth/me")
    @authenticated
    def update_current_profile():
        name = str(parse_json().get("name", "")).strip()
        if len(name) < 2 or len(name) > 150:
            return json_error("Nama lengkap harus terdiri dari 2–150 karakter.", 400)
        g.current_user.name = name
        db.session.commit()
        return jsonify(g.current_user.to_dict())

    @app.post("/api/auth/password")
    @authenticated
    def change_password():
        payload = parse_json()
        current_password = str(payload.get("currentPassword", ""))
        new_password = str(payload.get("newPassword", ""))
        if not check_password_hash(g.current_user.password_hash, current_password):
            return json_error("Kata sandi saat ini tidak sesuai.", 400)
        if len(new_password) < 8 or len(new_password) > 128:
            return json_error("Kata sandi baru harus terdiri dari 8–128 karakter.", 400)
        if check_password_hash(g.current_user.password_hash, new_password):
            return json_error("Kata sandi baru harus berbeda dari kata sandi saat ini.", 400)
        g.current_user.password_hash = generate_password_hash(new_password)
        db.session.commit()
        return jsonify({"message": "Kata sandi berhasil diubah."})

    @app.get("/api/users")
    @admin_only
    def users():
        records = db.session.execute(select(User).order_by(User.name)).scalars()
        return jsonify({"users": [user.to_dict() for user in records]})

    @app.get("/api/categories")
    @authenticated
    def categories():
        records = db.session.execute(
            select(ReportCategory).where(ReportCategory.is_active.is_(True)).order_by(ReportCategory.name)
        ).scalars()
        return jsonify({"categories": [{"id": item.id, "name": item.name} for item in records]})

    @app.post("/api/categories")
    @admin_only
    def add_category():
        name = str(parse_json().get("name", "")).strip()
        if not name or len(name) > 100:
            return json_error("Nama kategori wajib diisi (maksimal 100 karakter).", 400)
        db.session.add(ReportCategory(name=name))
        db.session.commit()
        return jsonify({"name": name}), 201

    @app.patch("/api/categories/<string:category_name>")
    @admin_only
    def rename_category(category_name):
        category = db.session.execute(select(ReportCategory).where(ReportCategory.name == category_name)).scalar_one_or_none()
        if category is None:
            return json_error("Kategori tidak ditemukan.", 404)
        name = str(parse_json().get("name", "")).strip()
        if not name or len(name) > 100:
            return json_error("Nama kategori wajib diisi (maksimal 100 karakter).", 400)
        category.name = name
        db.session.commit()
        return jsonify({"id": category.id, "name": category.name})

    @app.delete("/api/categories/<string:category_name>")
    @admin_only
    def delete_category(category_name):
        category = db.session.execute(select(ReportCategory).where(ReportCategory.name == category_name)).scalar_one_or_none()
        if category is None:
            return json_error("Kategori tidak ditemukan.", 404)
        if db.session.execute(select(Report.id).where(Report.category_id == category.id).limit(1)).first():
            return json_error("Kategori masih digunakan laporan dan tidak dapat dihapus.", 409)
        db.session.delete(category)
        db.session.commit()
        return "", 204

    @app.get("/api/reports")
    @authenticated
    def reports():
        statement = select(Report).order_by(Report.created_at.desc())
        if g.current_user.role != "admin":
            statement = statement.where(Report.reporter_id == g.current_user.id)
        records = db.session.execute(statement).scalars()
        return jsonify({"reports": [report.to_dict() for report in records]})

    @app.post("/api/reports")
    @authenticated
    def create_report():
        payload = request.form
        required = ("title", "department", "category", "location", "description")
        values = {key: payload.get(key, "").strip() for key in required}
        if any(not value for value in values.values()):
            return json_error("Lengkapi semua kolom wajib sebelum mengirim laporan.", 400)
        if len(values["description"]) < 15:
            return json_error("Deskripsi laporan minimal 15 karakter.", 400)
        category = db.session.execute(
            select(ReportCategory).where(
                ReportCategory.name == values["category"],
                ReportCategory.is_active.is_(True),
            )
        ).scalar_one_or_none()
        if category is None:
            return json_error("Kategori laporan tidak ditemukan.", 400)
        priority = payload.get("priority", "Normal").strip()
        if priority not in REPORT_PRIORITIES:
            return json_error("Prioritas laporan tidak valid.", 400)
        due_at = None
        due_at_text = payload.get("dueAt", "").strip()
        if due_at_text:
            try:
                due_at = datetime.fromisoformat(due_at_text.replace("Z", "+00:00"))
                if due_at.tzinfo is None:
                    due_at = due_at.replace(tzinfo=timezone.utc)
            except ValueError:
                return json_error("Batas waktu SLA tidak valid.", 400)
        latitude = None
        longitude = None
        try:
            if payload.get("latitude", "").strip():
                latitude = float(payload.get("latitude"))
            if payload.get("longitude", "").strip():
                longitude = float(payload.get("longitude"))
        except (TypeError, ValueError):
            return json_error("Koordinat GPS tidak valid.", 400)

        photo_file = request.files.get("photo")
        photo_name = None
        if photo_file and photo_file.filename:
            extension = ALLOWED_IMAGE_TYPES.get(photo_file.mimetype)
            if extension is None:
                return json_error("Foto harus berformat JPG, PNG, atau WebP.", 400)
            photo_name = f"{uuid.uuid4().hex}{extension}"
            photo_file.save(Path(current_app.config["UPLOAD_FOLDER"]) / photo_name)

        report = Report(
            id=f"RPT-{datetime.now(timezone.utc).year}-{uuid.uuid4().hex[:8].upper()}",
            title=values["title"][:150],
            reporter_id=g.current_user.id,
            department=values["department"][:120],
            category_id=category.id,
            location=values["location"][:180],
            latitude=latitude,
            longitude=longitude,
            description=values["description"],
            priority=priority,
            due_at=due_at,
            status="Baru",
        )
        db.session.add(report)
        db.session.flush()
        db.session.add(
            ReportStatusHistory(
                report_id=report.id,
                actor_id=g.current_user.id,
                status="Baru",
                note="Laporan dibuat.",
            )
        )
        if photo_name:
            db.session.add(
                ReportPhoto(
                    report_id=report.id,
                    file_name=photo_name,
                    mime_type=photo_file.mimetype,
                    kind="initial",
                )
            )
        add_audit(g.current_user, "CREATE", "report", report.id, "Laporan operasional dibuat.")
        db.session.commit()
        return jsonify(report.to_dict()), 201

    @app.get("/api/reports/<string:report_id>")
    @authenticated
    def report_detail(report_id):
        report, error = get_report_or_error(report_id)
        return error if error else jsonify(report.to_dict())

    @app.patch("/api/reports/<string:report_id>/status")
    @admin_only
    def update_status(report_id):
        report = db.session.get(Report, report_id)
        if report is None:
            return json_error("Laporan tidak ditemukan.", 404)
        payload = parse_json()
        status = str(payload.get("status", "")).strip()
        note = str(payload.get("note", "")).strip()
        if status not in REPORT_STATUSES:
            return json_error("Status laporan tidak valid.", 400)
        changed = report.status != status or report.admin_note != note
        report.status = status
        report.admin_note = note
        db.session.add(
            ReportStatusHistory(
                report_id=report.id,
                actor_id=g.current_user.id,
                status=status,
                note=note or f"Status diperbarui menjadi {status}.",
            )
        )
        if changed and report.reporter_id != g.current_user.id:
            db.session.add(
                Notification(
                    user_id=report.reporter_id,
                    report_id=report.id,
                    message=f"Tindak lanjut laporan {report.id} diperbarui. Status: {status}.",
                )
            )
        add_audit(g.current_user, "UPDATE_STATUS", "report", report.id, f"Status: {status}. {note}")
        db.session.commit()
        return jsonify(report.to_dict())

    @app.delete("/api/reports/<string:report_id>")
    @admin_only
    def delete_report(report_id):
        report = db.session.get(Report, report_id)
        if report is None:
            return json_error("Laporan tidak ditemukan.", 404)
        photo_names = [photo.file_name for photo in report.photos]
        db.session.delete(report)
        db.session.commit()
        for photo_name in photo_names:
            (Path(current_app.config["UPLOAD_FOLDER"]) / secure_filename(photo_name)).unlink(missing_ok=True)
        return "", 204

    @app.get("/uploads/<path:filename>")
    def uploaded_photo(filename):
        response = send_from_directory(current_app.config["UPLOAD_FOLDER"], filename)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/api/reports/<string:report_id>/comments")
    @authenticated
    def list_comments(report_id):
        report, error = get_report_or_error(report_id)
        if error:
            return error
        comments = db.session.execute(
            select(ReportComment).where(ReportComment.report_id == report_id).order_by(ReportComment.created_at.asc())
        ).scalars()
        return jsonify({"comments": [
            {
                "id": item.id,
                "actor": item.actor.name,
                "role": item.actor.role,
                "message": item.message,
                "createdAt": isoformat(item.created_at),
            }
            for item in comments
        ]})

    @app.post("/api/reports/<string:report_id>/comments")
    @authenticated
    def add_comment(report_id):
        report, error = get_report_or_error(report_id)
        if error:
            return error
        message = str(parse_json().get("message", "")).strip()
        if not message:
            return json_error("Pesan komentar wajib diisi.", 400)
        if len(message) > 1500:
            return json_error("Pesan komentar maksimal 1.500 karakter.", 400)
        comment = ReportComment(report_id=report_id, actor_id=g.current_user.id, message=message)
        db.session.add(comment)
        recipient_id = report.reporter_id if g.current_user.role == "admin" else (
            db.session.execute(select(User.id).where(User.role == "admin").limit(1)).scalar_one_or_none()
        )
        if recipient_id and recipient_id != g.current_user.id:
            db.session.add(Notification(
                user_id=recipient_id,
                report_id=report_id,
                message=f"Ada komentar baru pada laporan {report_id} dari {g.current_user.name}.",
            ))
        add_audit(g.current_user, "COMMENT", "report", report_id, message[:200])
        db.session.commit()
        return jsonify({"id": comment.id, "actor": g.current_user.name, "role": g.current_user.role, "message": message, "createdAt": isoformat(comment.created_at)}), 201

    @app.post("/api/reports/<string:report_id>/completion-photo")
    @admin_only
    def upload_completion_photo(report_id):
        report, error = get_report_or_error(report_id)
        if error:
            return error
        photo_file = request.files.get("photo")
        if not photo_file or not photo_file.filename:
            return json_error("Foto bukti penyelesaian wajib dipilih.", 400)
        extension = ALLOWED_IMAGE_TYPES.get(photo_file.mimetype)
        if extension is None:
            return json_error("Foto harus berformat JPG, PNG, atau WebP.", 400)
        for existing in report.photos:
            if existing.kind == "completion":
                (Path(current_app.config["UPLOAD_FOLDER"]) / secure_filename(existing.file_name)).unlink(missing_ok=True)
                db.session.delete(existing)
        photo_name = f"completion-{uuid.uuid4().hex}{extension}"
        photo_file.save(Path(current_app.config["UPLOAD_FOLDER"]) / photo_name)
        db.session.add(ReportPhoto(report_id=report_id, file_name=photo_name, mime_type=photo_file.mimetype, kind="completion"))
        add_audit(g.current_user, "UPLOAD_COMPLETION", "report", report_id, "Foto bukti penyelesaian diunggah.")
        db.session.commit()
        return jsonify(report.to_dict()), 201

    @app.get("/api/assets")
    @authenticated
    def list_assets():
        records = db.session.execute(select(PlantAsset).order_by(PlantAsset.name)).scalars()
        return jsonify({"assets": [item.to_dict() for item in records]})

    @app.post("/api/assets")
    @admin_only
    def add_asset():
        payload = parse_json()
        code = str(payload.get("code", "")).strip().upper()
        name = str(payload.get("name", "")).strip()
        location = str(payload.get("location", "")).strip()
        if not code or not name or not location:
            return json_error("Kode, nama, dan lokasi aset wajib diisi.", 400)
        if len(code) > 50:
            return json_error("Kode aset maksimal 50 karakter.", 400)
        if len(name) > 150:
            return json_error("Nama aset maksimal 150 karakter.", 400)
        if len(location) > 180:
            return json_error("Lokasi aset maksimal 180 karakter.", 400)
        if db.session.execute(select(PlantAsset.id).where(PlantAsset.code == code)).first():
            return json_error("Kode aset sudah digunakan. Gunakan kode aset lain.", 409)
        asset = PlantAsset(code=code[:50], name=name[:150], location=location[:180])
        db.session.add(asset)
        db.session.flush()
        add_audit(g.current_user, "CREATE", "asset", asset.id, f"{asset.code} - {asset.name}")
        db.session.commit()
        return jsonify(asset.to_dict()), 201

    @app.delete("/api/assets/<int:asset_id>")
    @admin_only
    def delete_asset(asset_id):
        asset = db.session.get(PlantAsset, asset_id)
        if asset is None:
            return json_error("Aset tidak ditemukan.", 404)
        db.session.delete(asset)
        add_audit(g.current_user, "DELETE", "asset", asset_id, f"{asset.code} - {asset.name}")
        db.session.commit()
        return "", 204

    @app.get("/api/audit")
    @admin_only
    def audit_logs():
        records = db.session.execute(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(200)).scalars()
        return jsonify({"logs": [
            {
                "id": item.id,
                "actor": item.actor.name,
                "action": item.action,
                "entity": item.entity,
                "entityId": item.entity_id,
                "detail": item.detail,
                "createdAt": isoformat(item.created_at),
            }
            for item in records
        ]})

    @app.get("/api/dashboard/sla")
    @admin_only
    def sla_dashboard():
        records = db.session.execute(select(Report).order_by(Report.created_at.desc())).scalars()
        now = datetime.now(timezone.utc)
        overdue = []
        due_today = []
        for report in records:
            if not report.due_at or report.status == "Selesai":
                continue
            due = report.due_at
            if due.tzinfo is None:
                due = due.replace(tzinfo=timezone.utc)
            item = {"id": report.id, "title": report.title, "priority": report.priority, "status": report.status, "dueAt": isoformat(due)}
            if due < now:
                overdue.append(item)
            elif due.date() == now.date():
                due_today.append(item)
        return jsonify({"overdue": overdue, "dueToday": due_today, "overdueCount": len(overdue), "dueTodayCount": len(due_today)})

    @app.get("/api/reports/<string:report_id>/pdf")
    @authenticated
    def report_pdf(report_id):
        report, error = get_report_or_error(report_id)
        if error:
            return error
        lines = [
            "SAWITREPORT",
            f"Nomor: {report.id}",
            f"Judul: {report.title}",
            f"Pelapor: {report.reporter.name}",
            f"Lokasi: {report.location}",
            f"Kategori: {report.category.name}",
            f"Prioritas: {report.priority}",
            f"Status: {report.status}",
            f"Catatan: {report.admin_note}",
            f"Dibuat: {isoformat(report.created_at)}",
        ]
        def pdf_escape(text):
            return str(text).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = "BT /F1 12 Tf 50 790 Td 16 TL "
        for index, line in enumerate(lines):
            stream += ("" if index == 0 else "T* ") + f"({pdf_escape(line[:120])}) Tj "
        stream += "ET"
        objects = [
            "<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
            f"<< /Length {len(stream.encode('latin-1', 'replace'))} >>\nstream\n{stream}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
        pdf = "%PDF-1.4\n"
        offsets = [0]
        for number, obj in enumerate(objects, start=1):
            offsets.append(len(pdf.encode("latin-1", "replace")))
            pdf += f"{number} 0 obj\n{obj}\nendobj\n"
        xref = len(pdf.encode("latin-1", "replace"))
        pdf += f"xref\n0 6\n0000000000 65535 f \n"
        for offset in offsets[1:]:
            pdf += f"{offset:010d} 00000 n \n"
        pdf += f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF"
        return Response(pdf, mimetype="application/pdf", headers={"Content-Disposition": f'inline; filename="{report_id}.pdf"'})

    with app.app_context():
        if app.config["AUTO_CREATE_DB"]:
            db.create_all()
            report_columns = {column["name"] for column in db.inspect(db.engine).get_columns("reports")}
            if "priority" not in report_columns:
                db.session.execute(db.text("ALTER TABLE reports ADD COLUMN priority VARCHAR(20) NOT NULL DEFAULT 'Normal'"))
            if "due_at" not in report_columns:
                db.session.execute(db.text("ALTER TABLE reports ADD COLUMN due_at DATETIME NULL"))
            if "latitude" not in report_columns:
                db.session.execute(db.text("ALTER TABLE reports ADD COLUMN latitude DOUBLE NULL"))
            if "longitude" not in report_columns:
                db.session.execute(db.text("ALTER TABLE reports ADD COLUMN longitude DOUBLE NULL"))
            photo_columns = {column["name"] for column in db.inspect(db.engine).get_columns("report_photos")}
            if "kind" not in photo_columns:
                db.session.execute(db.text("ALTER TABLE report_photos ADD COLUMN kind VARCHAR(20) NOT NULL DEFAULT 'initial'"))
            if ("priority" not in report_columns or "due_at" not in report_columns or
                    "latitude" not in report_columns or "longitude" not in report_columns or
                    "kind" not in photo_columns):
                db.session.commit()
            seed_database(app)

    return app


def seed_database(app):
    for name in DEFAULT_CATEGORIES:
        if db.session.execute(select(ReportCategory.id).where(ReportCategory.name == name)).first() is None:
            db.session.add(ReportCategory(name=name))

    if app.config["SEED_DEMO_USERS"]:
        demo_users = (
            ("admin", "admin123", "Rizky Pratama", "admin", "Administrator", "Administrasi"),
            ("karyawan", "karyawan123", "Andi Saputra", "employee", "Operator Produksi", "Produksi"),
            ("siti.rahma", "siti123", "Siti Rahma", "employee", "Teknisi", "Maintenance"),
            ("budi.hartono", "budi123", "Budi Hartono", "employee", "Operator", "Produksi"),
            ("dewi.lestari", "dewi123", "Dewi Lestari", "employee", "Petugas Lingkungan", "Lingkungan"),
        )
        demo_assets = (
            ("STM-001", "Boiler / Ketel Uap", "Stasiun Boiler"),
            ("STM-002", "Turbin Uap", "Rumah Turbin"),
            ("STM-003", "Screw Press", "Stasiun Press"),
            ("STM-004", "Genset", "Ruang Genset"),
        )
        for username, password, name, role, title, department in demo_users:
            if db.session.execute(select(User.id).where(User.username == username)).first() is None:
                db.session.add(
                    User(
                        username=username,
                        password_hash=generate_password_hash(password),
                        name=name,
                        role=role,
                        title=title,
                        department=department,
                    )
                )
        for code, name, location in demo_assets:
            if db.session.execute(select(PlantAsset.id).where(PlantAsset.code == code)).first() is None:
                db.session.add(PlantAsset(code=code, name=name, location=location))
    db.session.commit()


if __name__ == "__main__":
    application = create_app()
    application.run(host=os.getenv("FLASK_HOST", "0.0.0.0"), port=int(os.getenv("FLASK_PORT", "5000")))
