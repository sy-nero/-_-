"""
דירוג פנייה מעמוד הרנטגן העסקי לפי ארבע שאלות הסינון.

ותק: יותר משנתיים = 2, שנה עד שנתיים = 1, פחות משנה = 0
מעסיקים עובדים: כן = 2
עיסוק נוסף מלבד העסק: לא = 1
תחום העסק: לידיעה בלבד, לא משפיע על הדירוג.

5 נקודות = חם, 3-4 = פושר, 0-2 = קר.
"""

YEARS = ("פחות משנה", "שנה עד שנתיים", "יותר משנתיים")
YES_NO = ("כן", "לא")

_YEARS_POINTS = {"פחות משנה": 0, "שנה עד שנתיים": 1, "יותר משנתיים": 2}

HOT, WARM, COLD = "חם", "פושר", "קר"
ICONS = {HOT: "🔥", WARM: "🙂", COLD: "❄️"}
#: לסדר בטבלה: חם קודם
ORDER = {HOT: 0, WARM: 1, COLD: 2, "": 3}


def score(years: str, employees: str, other_job: str) -> int:
    points = _YEARS_POINTS.get(years, 0)
    if employees == "כן":
        points += 2
    if other_job == "לא":
        points += 1
    return points


def grade(points: int) -> str:
    if points >= 5:
        return HOT
    if points >= 3:
        return WARM
    return COLD
