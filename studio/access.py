import hashlib
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .config import Problem

COOKIE = "euler_session"
LIFETIME = 14 * 86400
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()


class Access:
    def __init__(self, data):
        self.root = Path(data) / "guests"
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        with self.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS invites(
                    id TEXT PRIMARY KEY, code TEXT UNIQUE NOT NULL, created INTEGER NOT NULL,
                    seen INTEGER, revoked INTEGER
                );
                CREATE TABLE IF NOT EXISTS sessions(
                    token TEXT PRIMARY KEY, guest TEXT NOT NULL, expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS attempts(
                    actor TEXT PRIMARY KEY, tries INTEGER NOT NULL, until_time INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS authorizations(
                    session TEXT PRIMARY KEY, state TEXT NOT NULL, expires INTEGER NOT NULL
                );
            """)

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.root / "access.sqlite3", timeout=10)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def issue(self):
        code = "".join(secrets.choice(ALPHABET) for _ in range(20))
        uid = secrets.token_hex(6)
        with self.transaction() as db:
            db.execute(
                "INSERT INTO invites(id,code,created) VALUES(?,?,?)",
                (uid, fingerprint(code), int(time.time())),
            )
        return uid, "-".join(code[i : i + 5] for i in range(0, len(code), 5))

    def login(self, supplied, client):
        now = int(time.time())
        actor = fingerprint(client)
        code = supplied.strip().upper().replace("-", "").replace(" ", "")
        with self.transaction() as db:
            db.execute("DELETE FROM attempts WHERE until_time<=?", (now,))
            db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
            tries = db.execute("SELECT tries FROM attempts WHERE actor=?", (actor,)).fetchone()
            if tries and tries[0] >= 8:
                raise Problem("尝试次数过多，请在 10 分钟后重新输入", 429)
            found = db.execute(
                "SELECT id FROM invites WHERE code=? AND revoked IS NULL", (fingerprint(code),)
            ).fetchone()
            if found:
                uid = found[0]
                token = secrets.token_urlsafe(32)
                db.execute("DELETE FROM attempts WHERE actor=?", (actor,))
                db.execute("UPDATE invites SET seen=? WHERE id=?", (now, uid))
                db.execute("INSERT INTO sessions VALUES(?,?,?)", (fingerprint(token), uid, now + LIFETIME))
                return uid, token
            db.execute(
                """INSERT INTO attempts VALUES(?,1,?)
                          ON CONFLICT(actor) DO UPDATE SET tries=tries+1""",
                (actor, now + 600),
            )
        raise Problem("邀请码无效或已停用，请核对后重试", 401)

    def identify(self, token):
        if not token or len(token) > 80:
            return None
        with self.transaction() as db:
            row = db.execute(
                """SELECT i.id FROM sessions s JOIN invites i ON i.id=s.guest
                                WHERE s.token=? AND s.expires>? AND i.revoked IS NULL""",
                (fingerprint(token), int(time.time())),
            ).fetchone()
            return row[0] if row else None

    def logout(self, token):
        with self.transaction() as db:
            db.execute("DELETE FROM sessions WHERE token=?", (fingerprint(token),))
            db.execute("DELETE FROM authorizations WHERE session=?", (fingerprint(token),))

    def start_authorization(self, token):
        state = secrets.token_urlsafe(24)
        now = int(time.time())
        with self.transaction() as db:
            db.execute("DELETE FROM authorizations WHERE expires<=?", (now,))
            db.execute(
                "INSERT OR REPLACE INTO authorizations VALUES(?,?,?)",
                (fingerprint(token), fingerprint(state), now + 600),
            )
        return state

    def cancel_authorization(self, uid):
        with self.transaction() as db:
            db.execute(
                "DELETE FROM authorizations WHERE session IN (SELECT token FROM sessions WHERE guest=?)",
                (uid,),
            )

    def consume_authorization(self, token, state):
        with self.transaction() as db:
            return (
                db.execute(
                    "DELETE FROM authorizations WHERE session=? AND state=? AND expires>?",
                    (fingerprint(token), fingerprint(state), int(time.time())),
                ).rowcount
                == 1
            )

    def revoke(self, uid):
        with self.transaction() as db:
            if not db.execute(
                "UPDATE invites SET revoked=? WHERE id=? AND revoked IS NULL", (int(time.time()), uid)
            ).rowcount:
                raise Problem("找不到可停用的邀请码编号")
            db.execute(
                "DELETE FROM authorizations WHERE session IN (SELECT token FROM sessions WHERE guest=?)",
                (uid,),
            )
            db.execute("DELETE FROM sessions WHERE guest=?", (uid,))

    def guests(self):
        with self.transaction() as db:
            return db.execute("SELECT id,seen,revoked FROM invites ORDER BY created").fetchall()
