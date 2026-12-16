
#!/usr/bin/env python3
"""LAZERGRAM API server."""

import json
import os
import re
import secrets
import sqlite3
import time
import urllib.parse

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent

DB_PATH = os.environ.get(
    "LAZER_DB_PATH",
    str(ROOT / "lazergram.sqlite3")
)

PORT = int(os.environ.get("PORT", "8080"))
OTP_TTL = 600
VERSION = "lazergram-api-2"


def db():
    connection = sqlite3.connect(DB_PATH, timeout=20)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS codes (
            phone TEXT PRIMARY KEY,
            code TEXT NOT NULL,
            telegram_id TEXT NOT NULL,
            created REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            phone TEXT NOT NULL,
            created REAL NOT NULL,
            verified INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT UNIQUE NOT NULL,
            telegram_id TEXT NOT NULL,
            first_name TEXT NOT NULL,
            last_name TEXT NOT NULL DEFAULT '',
            username TEXT UNIQUE NOT NULL,
            avatar_url TEXT NOT NULL DEFAULT '',
            created REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS contacts (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            contact_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created REAL NOT NULL,
            PRIMARY KEY(user_id, contact_id)
        );

        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL REFERENCES users(id),
            recipient_id INTEGER NOT NULL REFERENCES users(id),
            body TEXT NOT NULL,
            created REAL NOT NULL,
            read INTEGER NOT NULL DEFAULT 0
        );

        CREATE INDEX IF NOT EXISTS messages_pair
        ON messages(sender_id, recipient_id, id);
        """)


def norm_phone(raw):
    digits = re.sub(r"\D", "", str(raw or ""))

    if digits.startswith("888"):
        digits = digits[3:]

    if not 4 <= len(digits) <= 15:
        return ""

    return "+888" + digits


class API(BaseHTTPRequestHandler):

    def send_json(self, status, obj):
        raw = json.dumps(
            obj,
            ensure_ascii=False
        ).encode("utf-8")

        self.send_response(status)
        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8"
        )
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, Authorization"
        )
        self.send_header(
            "Access-Control-Allow-Methods",
            "GET, POST, OPTIONS"
        )
        self.end_headers()

        self.wfile.write(raw)

    def body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))

            if length > 65536:
                return {}

            return json.loads(
                self.rfile.read(length) or b"{}"
            )

        except Exception:
            return {}

    def current_user(self, c):
        authorization = self.headers.get(
            "Authorization", ""
        )

        token = authorization.removeprefix(
            "Bearer "
        ).strip()

        return c.execute("""
            SELECT u.*
            FROM sessions s
            JOIN users u ON u.phone = s.phone
            WHERE s.token = ?
            AND s.verified = 1
            ORDER BY s.created DESC
            LIMIT 1
        """, (token,)).fetchone()

    def do_OPTIONS(self):
        self.send_json(200, {"ok": True})

    def do_GET(self):

        # Public health endpoint: no authorization required.
        route = urllib.parse.urlparse(self.path).path

        if route == "/":
            return self.send_json(200, {
                "ok": True,
                "service": "LAZERGRAM API",
                "version": VERSION
            })

        if route == "/health":
            return self.send_json(200, {
                "ok": True,
                "service": "LAZERGRAM API",
                "version": VERSION
            })

        with db() as c:
            me = self.current_user(c)

            if not me:
                return self.send_json(401, {
                    "ok": False,
                    "error": "unauthorized"
                })

            if route == "/me":
                return self.send_json(200, {
                    "ok": True,
                    "user": dict(me)
                })

            if route == "/contacts":
                rows = c.execute("""
                    SELECT u.id, u.first_name, u.last_name,
                           u.username, u.avatar_url
                    FROM contacts x
                    JOIN users u ON u.id = x.contact_id
                    WHERE x.user_id = ?
                    ORDER BY u.username
                """, (me["id"],)).fetchall()

                return self.send_json(200, {
                    "ok": True,
                    "contacts": [dict(row) for row in rows]
                })

            if route == "/messages":
                query = urllib.parse.parse_qs(
                    urllib.parse.urlparse(self.path).query
                )

                try:
                    other_id = int(
                        query.get("user_id", [""])[0]
                    )
                except (ValueError, TypeError):
                    return self.send_json(400, {
                        "ok": False,
                        "error": "user_id_required"
                    })

                rows = c.execute("""
                    SELECT id, sender_id, recipient_id, body, created
                    FROM messages
                    WHERE
                        (sender_id = ? AND recipient_id = ?)
                        OR
                        (sender_id = ? AND recipient_id = ?)
                    ORDER BY id
                    LIMIT 500
                """, (
                    me["id"], other_id,
                    other_id, me["id"]
                )).fetchall()

                return self.send_json(200, {
                    "ok": True,
                    "messages": [dict(row) for row in rows]
                })

        return self.send_json(404, {
            "ok": False,
            "error": "not_found"
        })

    def do_POST(self):
        body = self.body()
        route = urllib.parse.urlparse(self.path).path

        if route == "/request_code":
            phone = norm_phone(body.get("phone"))

            if not phone:
                return self.send_json(400, {
                    "ok": False,
                    "error": "invalid_phone"
                })

            with db() as c:
                row = c.execute(
                    "SELECT created FROM codes WHERE phone = ?",
                    (phone,)
                ).fetchone()

            valid = bool(
                row and time.time() - row["created"] <= OTP_TTL
            )

            return self.send_json(200, {
                "ok": valid,
                "message": "Запроси код у @LazergramAuthBot"
            })

        if route == "/verify":
            phone = norm_phone(body.get("phone"))
            code = str(body.get("code", "")).strip()

            if not phone or not re.fullmatch(r"\d{6}", code):
                return self.send_json(400, {
                    "ok": False,
                    "error": "invalid_input"
                })

            with db() as c:
                row = c.execute(
                    "SELECT * FROM codes WHERE phone = ?",
                    (phone,)
                ).fetchone()

                if not row:
                    return self.send_json(200, {
                        "ok": False,
                        "error": "no_code"
                    })

                if time.time() - row["created"] > OTP_TTL:
                    c.execute(
                        "DELETE FROM codes WHERE phone = ?",
                        (phone,)
                    )

                    return self.send_json(200, {
                        "ok": False,
                        "error": "expired"
                    })

                if not secrets.compare_digest(
                    row["code"], code
                ):
                    return self.send_json(200, {
                        "ok": False,
                        "error": "wrong_code"
                    })

                telegram_id = row["telegram_id"]

                c.execute(
                    "DELETE FROM codes WHERE phone = ?",
                    (phone,)
                )

                token = secrets.token_urlsafe(32)

                c.execute("""
                    INSERT INTO sessions
                    (token, phone, created, verified)
                    VALUES (?, ?, ?, 1)
                """, (token, phone, time.time()))

                registered = c.execute(
                    "SELECT 1 FROM users WHERE phone = ?",
                    (phone,)
                ).fetchone()

                return self.send_json(200, {
                    "ok": True,
                    "token": token,
                    "telegram_id": telegram_id,
                    "registered": bool(registered)
                })

        if route == "/register":
            token = str(body.get("token", ""))
            first = str(body.get("first_name", "")).strip()
            last = str(body.get("last_name", "")).strip()
            username = str(
                body.get("username", "")
            ).strip().lstrip("@")
            avatar = str(body.get("avatar_url", "")).strip()

            if not first or not re.fullmatch(
                r"[A-Za-z0-9_]{4,32}", username
            ):
                return self.send_json(400, {
                    "ok": False,
                    "error": "name_required_or_bad_username"
                })

            with db() as c:
                session = c.execute("""
                    SELECT * FROM sessions
                    WHERE token = ? AND verified = 1
                """, (token,)).fetchone()

                if not session:
                    return self.send_json(401, {
                        "ok": False,
                        "error": "invalid_session"
                    })

                code_info = c.execute("""
                    SELECT telegram_id FROM users
                    WHERE phone = ?
                """, (session["phone"],)).fetchone()

                try:
                    c.execute("""
                        INSERT INTO users
                        (phone, telegram_id, first_name,
                         last_name, username, avatar_url, created)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (
                        session["phone"],
                        str(body.get("telegram_id", "")),
                        first,
                        last,
                        username,
                        avatar,
                        time.time()
                    ))

                except sqlite3.IntegrityError:
                    return self.send_json(409, {
                        "ok": False,
                        "error": "phone_or_username_taken"
                    })

                user = c.execute(
                    "SELECT * FROM users WHERE phone = ?",
                    (session["phone"],)
                ).fetchone()

                return self.send_json(201, {
                    "ok": True,
                    "user": dict(user)
                })

        with db() as c:
            me = self.current_user(c)

            if not me:
                return self.send_json(401, {
                    "ok": False,
                    "error": "unauthorized"
                })

            if route == "/contacts/add":
                username = str(
                    body.get("username", "")
                ).strip().lstrip("@")

                other = c.execute(
                    "SELECT id FROM users WHERE username = ?",
                    (username,)
                ).fetchone()

                if not other:
                    return self.send_json(404, {
                        "ok": False,
                        "error": "user_not_found"
                    })

                if other["id"] == me["id"]:
                    return self.send_json(400, {
                        "ok": False,
                        "error": "cannot_add_self"
                    })

                c.execute("""
                    INSERT OR IGNORE INTO contacts
                    (user_id, contact_id, created)
                    VALUES (?, ?, ?)
                """, (me["id"], other["id"], time.time()))

                c.execute("""
                    INSERT OR IGNORE INTO contacts
                    (user_id, contact_id, created)
                    VALUES (?, ?, ?)
                """, (other["id"], me["id"], time.time()))

                return self.send_json(200, {
                    "ok": True,
                    "contact_id": other["id"]
                })

            if route == "/messages/send":
                try:
                    recipient_id = int(
                        body.get("recipient_id")
                    )
                except (ValueError, TypeError):
                    return self.send_json(400, {
                        "ok": False,
                        "error": "recipient_id_required"
                    })

                message = str(body.get("body", "")).strip()

                if not message or len(message) > 4000:
                    return self.send_json(400, {
                        "ok": False,
                        "error": "message_must_be_1_to_4000_chars"
                    })

                exists = c.execute(
                    "SELECT 1 FROM users WHERE id = ?",
                    (recipient_id,)
                ).fetchone()

                if not exists:
                    return self.send_json(404, {
                        "ok": False,
                        "error": "recipient_not_found"
                    })

                cursor = c.execute("""
                    INSERT INTO messages
                    (sender_id, recipient_id, body, created)
                    VALUES (?, ?, ?, ?)
                """, (
                    me["id"],
                    recipient_id,
                    message,
                    time.time()
                ))

                return self.send_json(201, {
                    "ok": True,
                    "message_id": cursor.lastrowid
                })

        return self.send_json(404, {
            "ok": False,
            "error": "not_found"
        })

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    init_db()

    print(
        f"LAZERGRAM API {VERSION} listening on 0.0.0.0:{PORT}",
        flush=True
    )

    ThreadingHTTPServer(
        ("0.0.0.0", PORT),
        API
    ).serve_forever()
