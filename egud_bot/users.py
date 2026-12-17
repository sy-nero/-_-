"""
משתמשי המערכת: התחברות אישית, תפקידים והחלפת סיסמה.

שני תפקידים:
    admin  = מנהל. יוצר ומנהל משתמשים, ניגש לתיבות השליחה ולגיבוי.
    user   = משתמש רגיל. עובד עם הקמפיינים, הלקוחות והלידים.

אין הרשמה עצמית: רק מנהל יוצר משתמשים. המנהל קובע סיסמה זמנית, והמשתמש
נדרש להחליף אותה בכניסה הראשונה.

הסיסמאות נשמרות רק כ-hash (PBKDF2-SHA256 עם salt אקראי של werkzeug). אי אפשר
לשחזר סיסמה מהמסד, רק להחליף אותה.

הטבלה יושבת באותו מסד של הקמפיינים: Cloudflare D1 בענן, או data/campaigns.db
מקומית. השכבה ב-egud_bot/db.py מטפלת בהבדל.
"""
import re
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from egud_bot import db
from egud_bot.campaigns import DB_PATH

ROLE_ADMIN = "admin"
ROLE_USER = "user"
ROLES = {ROLE_ADMIN: "מנהל", ROLE_USER: "משתמש רגיל"}

MIN_PASSWORD_LEN = 10
#: אחרי כמה ניסיונות שגויים ברצף החשבון ננעל, ולכמה זמן
MAX_FAILED = 5
LOCK_MINUTES = 15

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    email                 TEXT NOT NULL UNIQUE,
    name                  TEXT,
    password_hash         TEXT NOT NULL,
    role                  TEXT NOT NULL DEFAULT 'user',
    active                INTEGER NOT NULL DEFAULT 1,
    must_change_password  INTEGER NOT NULL DEFAULT 0,
    failed_attempts       INTEGER NOT NULL DEFAULT 0,
    locked_until          TEXT,
    created_at            TEXT,
    last_login            TEXT
);
"""

# ניתוח דמה לחשבון שלא קיים: כך זמן התשובה לא מגלה אם האימייל רשום.
_DUMMY_HASH = generate_password_hash("not-a-real-password")


class UserError(ValueError):
    """
    שגיאה שמוצגת למשתמש כמו שהיא (בעברית). field אומר באיזה שדה בטופס היא
    תלויה, כדי להציג אותה ליד השדה עצמו ולא רק בראש העמוד.
    """

    def __init__(self, message: str, field: str | None = None):
        super().__init__(message)
        self.field = field


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _now() -> str:
    return _now_dt().isoformat()


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def password_problems(password: str) -> list[str]:
    """
    כל הדרישות שהסיסמה לא עומדת בהן, בעברית, כדי שהמשתמש יראה מה לתקן.
    רשימה ריקה = הסיסמה תקינה. אותן דרישות מופיעות גם בבדיקה החיה בדפדפן.
    """
    p = password or ""
    out = []
    if len(p) < MIN_PASSWORD_LEN:
        out.append(f"לפחות {MIN_PASSWORD_LEN} תווים (כרגע {len(p)})")
    if p != p.strip():
        out.append("בלי רווח בתחילת הסיסמה או בסופה")
    if not any(ch.isalpha() for ch in p):
        out.append("לפחות אות אחת")
    if not any(not ch.isalpha() for ch in p):
        out.append("לפחות ספרה או סימן אחד")
    return out


def validate_password(password: str, field: str | None = "password") -> None:
    problems = password_problems(password)
    if problems:
        raise UserError("הסיסמה צריכה: " + "; ".join(problems) + ".", field=field)


def email_problem(email: str) -> str | None:
    email = normalize_email(email)
    if not email:
        return "יש להקליד כתובת אימייל"
    if not _EMAIL_RE.match(email):
        return "כתובת האימייל לא תקינה (למשל name@company.com)"
    return None


def generate_temp_password() -> str:
    """סיסמה זמנית קריאה (בלי תווים מבלבלים), שעומדת בדרישות."""
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ"
    digits = "23456789"
    core = "".join(secrets.choice(alphabet) for _ in range(9))
    return f"{core[:3]}-{core[3:6]}-{core[6:]}{secrets.choice(digits)}{secrets.choice(digits)}"


class UserStore:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        conn = db.connect(self.db_path)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ---------- קריאה ----------
    def count(self) -> int:
        with self._conn() as conn:
            return int(conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"])

    def count_active_admins(self) -> int:
        with self._conn() as conn:
            return int(conn.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role=? AND active=1",
                (ROLE_ADMIN,)).fetchone()["n"])

    def all(self) -> list:
        with self._conn() as conn:
            return conn.execute(
                "SELECT id, email, name, role, active, must_change_password, "
                "locked_until, created_at, last_login FROM users "
                "ORDER BY role, name, email").fetchall()

    def get(self, user_id):
        if not str(user_id or "").strip().isdigit():
            return None
        with self._conn() as conn:
            return conn.execute("SELECT * FROM users WHERE id=?",
                                (int(user_id),)).fetchone()

    def get_by_email(self, email: str):
        with self._conn() as conn:
            return conn.execute("SELECT * FROM users WHERE email=?",
                                (normalize_email(email),)).fetchone()

    # ---------- יצירה ועדכון ----------
    def create(self, email: str, name: str, password: str, role: str = ROLE_USER,
               must_change: bool = True) -> int:
        email = normalize_email(email)
        problem = email_problem(email)
        if problem:
            raise UserError(problem, field="email")
        if role not in ROLES:
            raise UserError("תפקיד לא מוכר.", field="role")
        validate_password(password)
        if self.get_by_email(email):
            raise UserError("כבר קיים משתמש עם האימייל הזה.", field="email")
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO users (email, name, password_hash, role, active, "
                "must_change_password, created_at) VALUES (?,?,?,?,1,?,?)",
                (email, (name or "").strip(), generate_password_hash(password,
                 method="pbkdf2:sha256"), role, 1 if must_change else 0, _now()))
            return cur.lastrowid

    def set_password(self, user_id: int, password: str, must_change: bool = False,
                     field: str | None = "password") -> None:
        validate_password(password, field=field)
        with self._conn() as conn:
            conn.execute(
                "UPDATE users SET password_hash=?, must_change_password=?, "
                "failed_attempts=0, locked_until=NULL WHERE id=?",
                (generate_password_hash(password, method="pbkdf2:sha256"),
                 1 if must_change else 0, int(user_id)))

    def change_own_password(self, user_id: int, current, new: str) -> None:
        """
        current=None מדלג על בדיקת הסיסמה הנוכחית. זה נעשה רק בהחלפה הכפויה
        של סיסמה זמנית: המשתמש הזין אותה לפני רגע כדי להיכנס, ושדה נוסף רק
        גרם לדפדפנים למלא אוטומטית סיסמה שמורה אחרת ולחסום אותו.
        """
        row = self.get(user_id)
        if not row:
            raise UserError("המשתמש לא נמצא.")
        if current is not None and not check_password_hash(row["password_hash"], current):
            raise UserError("הסיסמה הנוכחית שגויה. אם הדפדפן מילא אותה אוטומטית, "
                            "מחקו והקלידו אותה מחדש.", field="current_password")
        if check_password_hash(row["password_hash"], new or ""):
            raise UserError("הסיסמה החדשה חייבת להיות שונה מהנוכחית.",
                            field="new_password")
        self.set_password(user_id, new, must_change=False, field="new_password")

    def update(self, user_id: int, name=None, role=None, active=None) -> None:
        """
        עדכון שם / תפקיד / פעיל. מונע להשאיר את המערכת בלי אף מנהל פעיל,
        כדי שלא יינעלו כולם בחוץ.
        """
        row = self.get(user_id)
        if not row:
            raise UserError("המשתמש לא נמצא.")
        sets, vals = [], []
        if name is not None:
            sets.append("name=?")
            vals.append(name.strip())
        if role is not None:
            if role not in ROLES:
                raise UserError("תפקיד לא מוכר.")
            sets.append("role=?")
            vals.append(role)
        if active is not None:
            sets.append("active=?")
            vals.append(1 if active else 0)
        new_role = role if role is not None else row["role"]
        new_active = (1 if active else 0) if active is not None else row["active"]
        was_active_admin = row["role"] == ROLE_ADMIN and row["active"]
        will_be_active_admin = new_role == ROLE_ADMIN and new_active
        if was_active_admin and not will_be_active_admin and self.count_active_admins() <= 1:
            raise UserError("אי אפשר להסיר או להשבית את המנהל הפעיל האחרון.")
        if not sets:
            return
        with self._conn() as conn:
            conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id=?",
                         (*vals, int(user_id)))

    def delete(self, user_id: int) -> None:
        row = self.get(user_id)
        if not row:
            return
        if row["role"] == ROLE_ADMIN and row["active"] and self.count_active_admins() <= 1:
            raise UserError("אי אפשר למחוק את המנהל הפעיל האחרון.")
        with self._conn() as conn:
            conn.execute("DELETE FROM users WHERE id=?", (int(user_id),))

    # ---------- התחברות ----------
    @staticmethod
    def _is_locked(locked_until) -> bool:
        if not locked_until:
            return False
        try:
            return datetime.fromisoformat(locked_until) > _now_dt()
        except ValueError:
            return False

    def authenticate(self, email: str, password: str):
        """
        מחזיר את שורת המשתמש כשהפרטים נכונים, אחרת מעלה UserError.
        ההודעה זהה לכל כישלון (אימייל לא קיים / סיסמה שגויה / חשבון מושבת),
        כדי לא לחשוף אילו כתובות רשומות.
        """
        generic = UserError("אימייל או סיסמה שגויים.")
        row = self.get_by_email(email)
        if not row:
            check_password_hash(_DUMMY_HASH, password or "")
            raise generic
        if self._is_locked(row["locked_until"]):
            raise UserError("יותר מדי ניסיונות. נסו שוב בעוד כמה דקות.")
        ok = check_password_hash(row["password_hash"], password or "")
        if not ok:
            attempts = int(row["failed_attempts"] or 0) + 1
            until = None
            if attempts >= MAX_FAILED:
                until = (_now_dt() + timedelta(minutes=LOCK_MINUTES)).isoformat()
                attempts = 0
            with self._conn() as conn:
                conn.execute("UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?",
                             (attempts, until, row["id"]))
            raise generic
        if not row["active"]:
            raise generic
        with self._conn() as conn:
            conn.execute("UPDATE users SET failed_attempts=0, locked_until=NULL, "
                         "last_login=? WHERE id=?", (_now(), row["id"]))
        return row
