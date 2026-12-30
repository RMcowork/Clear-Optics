"""Staff accounts and their login codes (R-54 to R-57).

    python3 -m app.users --new-admin-code     # the admin code is lost: issue a new one

Only a salted, slow hash of each code is stored, so a code is shown once, when it
is issued. Signing in takes a shop (or "admin") and a personal code.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import secrets
import sys
from pathlib import Path

from app import db, importer, review

ROLES = {"admin": "הנהלת הרשת", "manager": "מנהלת סניף", "seller": "מוכרת"}
ADMIN_LOGIN = "admin"           # the login form's value for the chain's management
ADMIN_NAME = "הנהלת הרשת"
MANAGER_NAME = "מנהלת הסניף"
CODE_DIGITS = 8


class UserError(Exception):
    """An account change was refused. `code` names the reason."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _hash(code: str, salt: str) -> str:
    return hashlib.scrypt(code.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()


def _matches(code: str, row) -> bool:
    return hmac.compare_digest(_hash(code, row["salt"]).encode(), row["code_hash"].encode())


def _new_code(conn, store_id: str) -> str:
    """A code no one else in the same shop has, since the code says who it is."""
    others = conn.execute("SELECT salt, code_hash FROM users WHERE store_id = ?",
                          (store_id,)).fetchall()
    while True:
        code = f"{secrets.randbelow(10 ** CODE_DIGITS):0{CODE_DIGITS}d}"
        if not any(_matches(code, row) for row in others):
            return code


def authenticate(conn, login: str, code: str):
    """The active user of this shop (or of "admin") with this code, or None."""
    store_id = "" if login == ADMIN_LOGIN else login
    role = "role = 'admin'" if login == ADMIN_LOGIN else "role <> 'admin'"
    rows = conn.execute(f"SELECT * FROM users WHERE store_id = ? AND {role} AND active = 1",
                        (store_id,)).fetchall()
    return next((row for row in rows if _matches(code, row)), None)


def get(conn, user_id: int):
    row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if not row:
        raise UserError("unknown")
    return row


def _describe(conn, name: str, role: str, store_id: str) -> str:
    """For the action log. Never the code."""
    store = conn.execute("SELECT name FROM stores WHERE store_id = ?", (store_id,)).fetchone()
    return ", ".join(part for part in (name, ROLES[role], store["name"] if store else "") if part)


def add(conn, actor: str, name: str, role: str, store_id: str) -> tuple:
    """Return (user_id, code). The code is not stored and cannot be read again."""
    try:
        name = importer.person_name({"name": name}, "name")
    except importer.Reject:
        raise UserError("bad_name") from None
    if role not in ROLES:
        raise UserError("bad_role")
    store_id = "" if role == "admin" else store_id
    if role != "admin" and not conn.execute(
            "SELECT 1 FROM stores WHERE store_id = ?", (store_id,)).fetchone():
        raise UserError("bad_store")
    with conn:
        if conn.execute("SELECT 1 FROM users WHERE store_id = ? AND name = ?",
                        (store_id, name)).fetchone():
            raise UserError("duplicate")
        code = _new_code(conn, store_id)
        salt = secrets.token_hex(16)
        user_id = conn.execute(
            "INSERT INTO users (name, role, store_id, salt, code_hash) VALUES (?, ?, ?, ?, ?)",
            (name, role, store_id, salt, _hash(code, salt))).lastrowid
        review.log(conn, actor, "", "", "user_added", _describe(conn, name, role, store_id))
    return user_id, code


def _set_code(conn, user_id: int, code: str) -> None:
    salt = secrets.token_hex(16)        # a new version ends the user's open sessions
    conn.execute("UPDATE users SET salt = ?, code_hash = ?, version = version + 1"
                 " WHERE user_id = ?", (salt, _hash(code, salt), user_id))


def reissue(conn, actor: str, user_id: int) -> tuple:
    """Return (name, new code). The old code and sessions stop working."""
    with conn:
        row = get(conn, user_id)
        code = _new_code(conn, row["store_id"])
        _set_code(conn, user_id, code)
        review.log(conn, actor, "", "", "user_code",
                   _describe(conn, row["name"], row["role"], row["store_id"]))
    return row["name"], code


def set_active(conn, actor: str, user_id: int, active: bool) -> None:
    conn.execute("BEGIN IMMEDIATE")     # two admins must not disable each other
    try:
        row = get(conn, user_id)
        if (not active and row["role"] == "admin" and row["active"] and conn.execute(
                "SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1").fetchone()[0] < 2):
            raise UserError("last_admin")
        if bool(row["active"]) != active:
            conn.execute("UPDATE users SET active = ?, version = version + 1 WHERE user_id = ?",
                         (int(active), user_id))
            review.log(conn, actor, "", "", "user_enabled" if active else "user_disabled",
                       _describe(conn, row["name"], row["role"], row["store_id"]))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def everyone(conn) -> list:
    return conn.execute(
        "SELECT u.*, s.name AS store_name FROM users u LEFT JOIN stores s USING (store_id)"
        " ORDER BY u.store_id, u.role, u.name").fetchall()


def ensure_admin(conn) -> str | None:
    """On a database with no admin, create one and return its code."""
    if conn.execute("SELECT 1 FROM users WHERE role = 'admin'").fetchone():
        return None
    return add(conn, "system", ADMIN_NAME, "admin", "")[1]


def recover_admin(conn) -> tuple:
    """Return (name, new code) for the first admin, enabled again."""
    row = conn.execute("SELECT * FROM users WHERE role = 'admin' ORDER BY user_id").fetchone()
    if not row:
        return ADMIN_NAME, ensure_admin(conn)
    set_active(conn, "system", row["user_id"], True)
    return reissue(conn, "system", row["user_id"])


def seed(conn, codes: dict) -> None:
    """For tests: {store_id: code} makes a manager, {"admin": code} an admin."""
    for login, code in codes.items():
        role = "admin" if login == ADMIN_LOGIN else "manager"
        store_id = "" if role == "admin" else login
        name = ADMIN_NAME if role == "admin" else MANAGER_NAME
        row = conn.execute("SELECT * FROM users WHERE store_id = ? AND name = ?",
                           (store_id, name)).fetchone()
        if row and _matches(code, row):
            continue
        with conn:
            user_id = row["user_id"] if row else conn.execute(
                "INSERT INTO users (name, role, store_id, salt, code_hash)"
                " VALUES (?, ?, ?, '', '')", (name, role, store_id)).lastrowid
            _set_code(conn, user_id, code)


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Recover the admin login.")
    parser.add_argument("--new-admin-code", action="store_true", required=True)
    parser.add_argument("--db", type=Path, default=Path("var/clear_optics.db"))
    args = parser.parse_args(argv)
    if not args.db.exists():
        print(f"No database at {args.db}. Start the app first.", file=sys.stderr)
        return 1
    conn = db.connect(args.db)
    try:
        name, code = recover_admin(conn)
    finally:
        conn.close()
    print(f"New code for {name} (shown once): {code}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
