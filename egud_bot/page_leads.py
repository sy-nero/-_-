"""
פניות מעמודי נחיתה של הלוח (למשל /xray).

מי שלוחץ על הסרטון במייל מגיע לעמוד עם המזהה של המייל שלו (t=...), וכך
הפנייה נרשמת יחד עם העסק והקמפיין שממנו הגיעה. בלי המזהה (מי שנכנס
לעמוד ישירות) הפנייה נשמרת בלי שיוך.
"""
from contextlib import contextmanager
from datetime import datetime, timezone

from egud_bot import db
from egud_bot.campaigns import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS page_leads (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    page         TEXT,
    campaign_id  TEXT,
    track_id     TEXT,
    business     TEXT,
    email        TEXT,
    name         TEXT,
    phone        TEXT,
    topic        TEXT,
    created_at   TEXT
);
"""

#: עמודות שנוספו אחרי שהטבלה כבר נוצרה (שאלות הסינון והדירוג)
EXTRA_COLUMNS = ("field", "years", "employees", "other_job", "score", "grade")


class PageLeadStore:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        with self._conn() as conn:
            conn.executescript(SCHEMA)
            for col in EXTRA_COLUMNS:
                try:
                    conn.execute(f"ALTER TABLE page_leads ADD COLUMN {col} TEXT")
                except Exception:  # noqa: BLE001 -- העמודה כבר קיימת
                    pass

    @contextmanager
    def _conn(self):
        conn = db.connect(self.db_path)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def add(self, **f) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO page_leads (page, campaign_id, track_id, business, email, "
                "name, phone, topic, field, years, employees, other_job, score, grade, "
                "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f.get("page", ""), f.get("campaign_id", ""), f.get("track_id", ""),
                 f.get("business", ""), f.get("email", ""), f.get("name", ""),
                 f.get("phone", ""), f.get("topic", ""), f.get("field", ""),
                 f.get("years", ""), f.get("employees", ""), f.get("other_job", ""),
                 str(f.get("score", "")), f.get("grade", ""),
                 datetime.now(timezone.utc).isoformat()))

    def all(self) -> list:
        with self._conn() as conn:
            return conn.execute("SELECT * FROM page_leads ORDER BY id DESC").fetchall()

    def tracks_for(self, campaign_id) -> set:
        """המזהים של מי שהשאיר פרטים מתוך קמפיין מסוים."""
        with self._conn() as conn:
            rows = conn.execute("SELECT track_id FROM page_leads WHERE campaign_id=? "
                                "AND track_id != ''", (str(campaign_id),)).fetchall()
        return {r["track_id"] for r in rows}
