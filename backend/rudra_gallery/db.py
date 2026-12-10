"""SQLite (WAL) access through SQLAlchemy, plus versioned schema migrations."""
from __future__ import annotations

import json
import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection, Engine

MIGRATIONS: list[str] = [
    # ---- v1: initial schema -------------------------------------------------
    """
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

    CREATE TABLE users (
        id INTEGER PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        created_at REAL NOT NULL
    );

    CREATE TABLE sessions (
        id TEXT PRIMARY KEY,               -- sha256 of the session token
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        csrf TEXT NOT NULL,
        created_at REAL NOT NULL,
        expires_at REAL NOT NULL,
        last_seen REAL NOT NULL,
        ip TEXT, user_agent TEXT
    );
    CREATE INDEX ix_sessions_expires ON sessions(expires_at);

    CREATE TABLE folders (
        id INTEGER PRIMARY KEY,
        path TEXT NOT NULL UNIQUE,
        label TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        excluded TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'pending',   -- pending | online | offline | error
        last_scan_at REAL, last_error TEXT,
        image_count INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );

    CREATE TABLE images (
        id INTEGER PRIMARY KEY,
        folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
        rel_path TEXT NOT NULL,
        rel_dir TEXT NOT NULL,
        filename TEXT NOT NULL,
        ext TEXT NOT NULL,
        size INTEGER NOT NULL,
        mtime_ns INTEGER NOT NULL,
        sha256 TEXT,
        phash INTEGER,
        width INTEGER, height INTEGER,
        orientation INTEGER NOT NULL DEFAULT 1,
        taken_at REAL NOT NULL,
        taken_source TEXT NOT NULL DEFAULT 'mtime',
        camera_make TEXT, camera_model TEXT,
        exif_json TEXT,
        added_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        missing_since REAL,
        trashed_at REAL,
        user_rotation INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'ok',        -- ok | error
        error TEXT,
        face_status TEXT NOT NULL DEFAULT 'pending', -- pending | done | failed | skipped
        face_model TEXT,
        face_error TEXT,
        face_attempts INTEGER NOT NULL DEFAULT 0,
        face_count INTEGER NOT NULL DEFAULT 0,
        UNIQUE(folder_id, rel_path)
    );
    CREATE INDEX ix_images_taken ON images(taken_at DESC, id DESC);
    CREATE INDEX ix_images_added ON images(added_at DESC, id DESC);
    CREATE INDEX ix_images_sha ON images(sha256);
    CREATE INDEX ix_images_phash ON images(phash);
    CREATE INDEX ix_images_folder_dir ON images(folder_id, rel_dir);
    CREATE INDEX ix_images_face_status ON images(face_status);
    CREATE INDEX ix_images_filename ON images(filename);

    CREATE TABLE favorites (
        image_id INTEGER PRIMARY KEY REFERENCES images(id) ON DELETE CASCADE,
        created_at REAL NOT NULL
    );

    CREATE TABLE faces (
        id INTEGER PRIMARY KEY,
        image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
        model_id TEXT NOT NULL,
        x1 REAL NOT NULL, y1 REAL NOT NULL, x2 REAL NOT NULL, y2 REAL NOT NULL,
        det_score REAL NOT NULL,
        landmarks TEXT NOT NULL,
        quality REAL NOT NULL,
        blur REAL NOT NULL,
        yaw REAL NOT NULL, roll REAL NOT NULL,
        size_px REAL NOT NULL,
        cluster_id INTEGER,
        created_at REAL NOT NULL
    );
    CREATE INDEX ix_faces_image ON faces(image_id);
    CREATE INDEX ix_faces_cluster ON faces(cluster_id);

    CREATE TABLE face_embeddings (
        face_id INTEGER PRIMARY KEY REFERENCES faces(id) ON DELETE CASCADE,
        model_id TEXT NOT NULL,
        preprocess TEXT NOT NULL,
        dim INTEGER NOT NULL,
        vector BLOB NOT NULL
    );
    CREATE INDEX ix_emb_model ON face_embeddings(model_id);

    CREATE TABLE people (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        cover_face_id INTEGER REFERENCES faces(id) ON DELETE SET NULL,
        hidden INTEGER NOT NULL DEFAULT 0,
        notes TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );

    CREATE TABLE face_assignments (
        face_id INTEGER PRIMARY KEY REFERENCES faces(id) ON DELETE CASCADE,
        person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        state TEXT NOT NULL,           -- confirmed | auto | suggested
        score REAL, margin REAL,
        source TEXT NOT NULL,          -- user | recognizer
        updated_at REAL NOT NULL
    );
    CREATE INDEX ix_assign_person ON face_assignments(person_id, state);

    CREATE TABLE person_reference_faces (
        person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        face_id INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
        pinned INTEGER NOT NULL DEFAULT 0,
        added_at REAL NOT NULL,
        PRIMARY KEY (person_id, face_id)
    );

    CREATE TABLE rejected_matches (
        face_id INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
        person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        created_at REAL NOT NULL,
        PRIMARY KEY (face_id, person_id)
    );
    CREATE INDEX ix_rejected_person ON rejected_matches(person_id);

    CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE);
    CREATE TABLE image_tags (
        image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
        tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
        PRIMARY KEY (image_id, tag_id)
    );
    CREATE TABLE person_tags (
        person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
        PRIMARY KEY (person_id, tag_id)
    );

    CREATE TABLE albums (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        cover_image_id INTEGER REFERENCES images(id) ON DELETE SET NULL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE album_images (
        album_id INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
        image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
        added_at REAL NOT NULL,
        PRIMARY KEY (album_id, image_id)
    );
    CREATE INDEX ix_album_images_image ON album_images(image_id);

    CREATE TABLE processing_jobs (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,            -- scan | faces | cluster | recognize | thumbs | calibrate
        status TEXT NOT NULL,          -- queued | running | paused | done | failed | cancelled
        params TEXT NOT NULL DEFAULT '{}',
        done INTEGER NOT NULL DEFAULT 0,
        total INTEGER NOT NULL DEFAULT 0,
        failed INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        created_at REAL NOT NULL,
        started_at REAL, finished_at REAL,
        updated_at REAL NOT NULL
    );
    CREATE INDEX ix_jobs_status ON processing_jobs(status);

    CREATE TABLE audit_log (
        id INTEGER PRIMARY KEY,
        ts REAL NOT NULL,
        action TEXT NOT NULL,
        target TEXT,
        details TEXT,
        ip TEXT
    );
    """,
    # ---- v2: videos (reels) ------------------------------------------------------
    # Videos live in the images table so favourites, albums, trash, search and the timeline just work.
    # Existing rows are photos; videos never enter the face pipeline (face_status='skipped').
    """
    ALTER TABLE images ADD COLUMN media_kind TEXT NOT NULL DEFAULT 'image';  -- image | video
    ALTER TABLE images ADD COLUMN duration REAL;                             -- seconds (videos)
    ALTER TABLE images ADD COLUMN video_codec TEXT;
    ALTER TABLE images ADD COLUMN poster_status TEXT;                        -- ok | no_ffmpeg | failed (videos)
    CREATE INDEX ix_images_kind_taken ON images(media_kind, taken_at DESC, id DESC);
    """,
    # ---- v3: offline discovery ---------------------------------------------------
    """
    ALTER TABLE images ADD COLUMN latitude REAL GENERATED ALWAYS AS
        (CASE WHEN json_valid(exif_json) THEN json_extract(exif_json,'$.GPS[0]') END) VIRTUAL;
    ALTER TABLE images ADD COLUMN longitude REAL GENERATED ALWAYS AS
        (CASE WHEN json_valid(exif_json) THEN json_extract(exif_json,'$.GPS[1]') END) VIRTUAL;
    ALTER TABLE images ADD COLUMN place TEXT;
    ALTER TABLE faces ADD COLUMN smile INTEGER;
    CREATE INDEX ix_faces_smile_pending ON faces(id) WHERE smile IS NULL;
    CREATE INDEX ix_images_gps ON images(latitude, longitude) WHERE latitude IS NOT NULL;
    CREATE TABLE scene_embeddings (
        image_id INTEGER PRIMARY KEY REFERENCES images(id) ON DELETE CASCADE,
        sha256 TEXT NOT NULL,
        vector BLOB
    );
    """,
    # ---- v4: improve detector coverage and retry the old CoreML shape failures ----
    """
    ALTER TABLE images ADD COLUMN face_detection_version INTEGER NOT NULL DEFAULT 0;
    UPDATE images SET face_status='pending', face_attempts=0, face_error=NULL
    WHERE face_status='failed' AND instr(face_error,'GetStaticOutputShape')>0
      AND NOT EXISTS (SELECT 1 FROM faces WHERE faces.image_id=images.id);
    """,
]

SCHEMA_VERSION = len(MIGRATIONS)


def make_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
        pool_size=8,
        max_overflow=8,
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _):  # pragma: no cover - trivial
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.execute("PRAGMA temp_store=MEMORY")
        cur.execute("PRAGMA cache_size=-32000")
        cur.close()

    return engine


def current_version(conn: Connection) -> int:
    conn.execute(text("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)"))
    row = conn.execute(text("SELECT version FROM schema_version")).fetchone()
    return int(row[0]) if row else 0


def migrate(engine: Engine, db_path: Path, backups_dir: Path | None = None) -> int:
    """Apply pending migrations. Takes a consistent backup first if the DB already has data."""
    with engine.begin() as conn:
        ver = current_version(conn)
    if ver >= SCHEMA_VERSION:
        return ver
    if ver > 0 and backups_dir is not None:
        backup_sqlite(db_path, backups_dir / f"pre-migrate-v{ver}-{int(time.time())}.db")
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        for i in range(ver, SCHEMA_VERSION):
            cur.executescript("BEGIN;" + MIGRATIONS[i] + f"""
                DELETE FROM schema_version;
                INSERT INTO schema_version(version) VALUES ({i + 1});
                COMMIT;
            """)
    finally:
        raw.close()
    return SCHEMA_VERSION


def backup_sqlite(db_path: Path, dest: Path) -> Path:
    """Consistent online backup using SQLite's backup API (safe while the app is running)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(db_path), timeout=30)
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    dest.chmod(0o600)
    return dest


def restore_sqlite(backup: Path, db_path: Path) -> None:
    """Copy a backup over the live DB file via the backup API (caller must dispose the engine)."""
    src = sqlite3.connect(str(backup))
    try:
        ok = src.execute("PRAGMA integrity_check").fetchone()[0]
        if ok != "ok":
            raise ValueError(f"backup failed integrity check: {ok}")
        dst = sqlite3.connect(str(db_path), timeout=30)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


class DB:
    """Thin helper around an Engine with convenience query methods."""

    def __init__(self, engine: Engine):
        self.engine = engine

    @contextmanager
    def tx(self) -> Iterator[Connection]:
        with self.engine.begin() as conn:
            yield conn

    def all(self, sql: str, **params: Any) -> list[dict]:
        with self.engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(text(sql), params)]

    def one(self, sql: str, **params: Any) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(text(sql), params).fetchone()
            return dict(r._mapping) if r else None

    def scalar(self, sql: str, **params: Any) -> Any:
        with self.engine.connect() as conn:
            return conn.execute(text(sql), params).scalar()

    def exec(self, sql: str, **params: Any) -> Any:
        with self.engine.begin() as conn:
            return conn.execute(text(sql), params)

    # settings ---------------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        v = self.scalar("SELECT value FROM settings WHERE key=:k", k=key)
        return json.loads(v) if v is not None else default

    def set_setting(self, key: str, value: Any, conn: Connection | None = None) -> None:
        sql = text("INSERT INTO settings(key,value) VALUES(:k,:v) ON CONFLICT(key) DO UPDATE SET value=excluded.value")
        if conn is not None:
            conn.execute(sql, {"k": key, "v": json.dumps(value)})
        else:
            with self.tx() as c:
                c.execute(sql, {"k": key, "v": json.dumps(value)})

    def audit(self, action: str, target: str | None = None, details: Any = None, ip: str | None = None,
              conn: Connection | None = None) -> None:
        sql = text("INSERT INTO audit_log(ts,action,target,details,ip) VALUES(:ts,:a,:t,:d,:ip)")
        p = {"ts": time.time(), "a": action, "t": target, "d": json.dumps(details) if details is not None else None, "ip": ip}
        if conn is not None:
            conn.execute(sql, p)
        else:
            with self.tx() as c:
                c.execute(sql, p)


def copy_file_private(src: Path, dst: Path) -> None:
    shutil.copy2(src, dst)
    dst.chmod(0o600)
