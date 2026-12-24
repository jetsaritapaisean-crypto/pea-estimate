import os
import csv
from functools import wraps
from datetime import date, datetime, timedelta, timezone

from flask import Flask, request, jsonify
from flask_cors import CORS
from werkzeug.security import check_password_hash
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
import jwt

app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": os.getenv("FRONTEND_ORIGIN", "*")}})

DATABASE_URL = os.environ.get("DATABASE_URL")
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD_HASH = os.environ.get("ADMIN_PASSWORD_HASH")
JWT_SECRET = os.environ.get("JWT_SECRET")


def json_safe(value):
    """Convert database values (including datetime) to JSON-safe values."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


def db():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not configured")
    return psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=10)


def init_db():
    with db() as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            id BIGSERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            data JSONB NOT NULL DEFAULT '{}'::jsonb,
            version INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TABLE IF NOT EXISTS audit_logs (
            id BIGSERIAL PRIMARY KEY,
            actor TEXT NOT NULL,
            client_id TEXT,
            action TEXT NOT NULL,
            object_type TEXT NOT NULL,
            object_id TEXT,
            before_data JSONB,
            after_data JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TABLE IF NOT EXISTS materials (
            code TEXT PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            unit TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS materials_name_idx ON materials (name);
        """)
    load_material_catalog()


def load_material_catalog():
    """Load the bundled catalog once; never touches project or audit data."""
    catalog_path = os.path.join(os.path.dirname(__file__), "materials.csv")
    if not os.path.exists(catalog_path):
        app.logger.warning("materials.csv not found; catalog import skipped")
        return
    with db() as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM materials").fetchone()["n"]
        if count:
            app.logger.info("Material catalog already contains %s rows; skipping import", count)
            return
        
        batch = []
        with open(catalog_path, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for item in reader:
                code = (item.get("code") or "").strip()
                if not code:
                    continue
                batch.append((
                    code,
                    (item.get("name") or "").strip(),
                    (item.get("description") or "").strip(),
                    (item.get("unit") or "").strip()
                ))

        if batch:
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO materials(code,name,description,unit) VALUES (%s,%s,%s,%s) ON CONFLICT(code) DO NOTHING",
                    batch
                )

            app.logger.info("Imported %s material catalog rows", len(batch))


def audit(conn, actor, action, object_type, object_id=None, before=None, after=None):
    # JSONB adapter cannot serialize Python datetime objects; convert them first.
    safe_before = json_safe(before) if before is not None else None
    safe_after = json_safe(after) if after is not None else None
    conn.execute(
        """INSERT INTO audit_logs
        (actor, client_id, action, object_type, object_id, before_data, after_data)
        VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (actor, request.headers.get("X-Client-ID", "")[:100], action,
         object_type, str(object_id) if object_id is not None else None,
         Jsonb(safe_before) if safe_before is not None else None,
         Jsonb(safe_after) if safe_after is not None else None)
    )


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
            if payload.get("role") != "admin":
                raise ValueError("not admin")
        except Exception:
            return jsonify(error="ต้องเข้าสู่ระบบ Admin ก่อน"), 401
        return fn(*args, **kwargs)
    return wrapper


@app.get("/api/health")
def health():
    try:
        with db() as conn:
            conn.execute("SELECT 1")
        return jsonify(status="ok", database="connected")
    except Exception as exc:
        return jsonify(status="error", message=str(exc)), 503


@app.post("/api/admin/login")
def admin_login():
    if not ADMIN_PASSWORD_HASH or not JWT_SECRET:
        return jsonify(error="ยังไม่ได้ตั้งค่า ADMIN_PASSWORD_HASH หรือ JWT_SECRET"), 503
    body = request.get_json(silent=True) or {}
    if body.get("username") != ADMIN_USERNAME or not check_password_hash(
        ADMIN_PASSWORD_HASH, body.get("password", "")
    ):
        return jsonify(error="ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง"), 401
    token = jwt.encode(
        {"role": "admin", "sub": ADMIN_USERNAME,
         "exp": datetime.now(timezone.utc) + timedelta(hours=8)},
        JWT_SECRET, algorithm="HS256"
    )
    return jsonify(token=token, expires_in=28800)


@app.get("/api/materials")
def search_materials():
    q = str(request.args.get("q", "")).strip()[:100]
    if not q:
        return jsonify(error="กรุณาพิมพ์รหัสพัสดุหรือชื่อวัสดุ"), 400
    limit = min(max(int(request.args.get("limit", 30)), 1), 50)
    pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    prefix = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    with db() as conn:
        rows = conn.execute(
            """SELECT code,name,description,unit FROM materials
            WHERE code ILIKE %s OR name ILIKE %s OR description ILIKE %s
            ORDER BY CASE WHEN code=%s THEN 0 WHEN code ILIKE %s THEN 1 ELSE 2 END,
                     code
            LIMIT %s""",
            (pattern, pattern, pattern, q, prefix, limit)
        ).fetchall()
    return jsonify(json_safe(rows))


@app.get("/api/projects")
def list_projects():
    with db() as conn:
        rows = conn.execute(
            "SELECT id,name,description,version,created_at,updated_at FROM projects ORDER BY updated_at DESC"
        ).fetchall()
    return jsonify(json_safe(rows))


@app.post("/api/projects")
def create_project():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name", "")).strip()
    if not name:
        return jsonify(error="กรุณาระบุชื่อโครงการ"), 400
    with db() as conn:
        row = conn.execute(
            "INSERT INTO projects(name,description,data) VALUES (%s,%s,%s) RETURNING *",
            (name, str(body.get("description", "")), Jsonb(body.get("data", {})))
        ).fetchone()
        audit(conn, "anonymous", "create", "project", row["id"], after=row)
    return jsonify(json_safe(row)), 201


@app.get("/api/projects/<int:project_id>")
def get_project(project_id):
    with db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=%s", (project_id,)).fetchone()
    if not row:
        return jsonify(error="ไม่พบโครงการ"), 404
    return jsonify(json_safe(row))


@app.put("/api/projects/<int:project_id>")
def update_project(project_id):
    body = request.get_json(silent=True) or {}
    with db() as conn:
        old = conn.execute("SELECT * FROM projects WHERE id=%s", (project_id,)).fetchone()
        if not old:
            return jsonify(error="ไม่พบโครงการ"), 404
        expected = body.get("version")
        if expected is not None and int(expected) != old["version"]:
            return jsonify(error="ข้อมูลถูกแก้ไขโดยผู้ใช้อื่น กรุณาโหลดใหม่",
                           current_version=old["version"]), 409
        row = conn.execute(
            """UPDATE projects SET name=%s, description=%s, data=%s,
            version=version+1, updated_at=now() WHERE id=%s RETURNING *""",
            (str(body.get("name", old["name"])).strip(),
             str(body.get("description", old["description"])),
             Jsonb(body.get("data", old["data"])), project_id)
        ).fetchone()
        audit(conn, "anonymous", "update", "project", project_id, before=old, after=row)
    return jsonify(json_safe(row))


@app.delete("/api/projects/<int:project_id>")
def delete_project(project_id):
    with db() as conn:
        old = conn.execute("SELECT * FROM projects WHERE id=%s", (project_id,)).fetchone()
        if not old:
            return jsonify(error="ไม่พบโครงการ"), 404
        conn.execute("DELETE FROM projects WHERE id=%s", (project_id,))
        audit(conn, "anonymous", "delete", "project", project_id, before=old)
    return jsonify(status="deleted")


@app.get("/api/admin/audit")
@admin_required
def admin_audit():
    limit = min(max(int(request.args.get("limit", 100)), 1), 500)
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT %s", (limit,)
        ).fetchall()
    return jsonify(json_safe(rows))


@app.get("/")
def index():
    return jsonify(service="PEA Estimate API", status="running")


# Create the initial tables when the service starts (safe to run repeatedly).
if DATABASE_URL:
    init_db()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "10000")))
