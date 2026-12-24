# מטלה 3: מחולל מצגות עם Deep Agent ו-Skill

מערכת שמקבלת brief קצר ומפיקה ממנו מצגת PowerPoint בעברית על ארבע רמות ההפשטה: אבני בניין, תזמור, סוכן ומסגרת עבודה לסוכן.

    brief.json -> Deep Agent (קורא SKILL.md) -> outline.json -> validate_outline -> build_deck
               -> בדיקת הקובץ -> עד 2 סבבי תיקון -> סטטוס סופי ודוחות

**גרסת ההגשה:** התג `assignment-3-v2`. התג `assignment-3` מסמן גרסה קודמת ונשאר ללא שינוי; ההבדלים מתועדים ב-[changes.md](changes.md).

## מה לפתוח קודם

| קובץ | מה יש בו |
|---|---|
| [assignment_03.ipynb](assignment_03.ipynb) | התהליך המלא, עם הפלטים של הריצה שהוגשה |
| [final/four_levels.pptx](final/four_levels.pptx), [final/four_levels.pdf](final/four_levels.pdf) | המצגת הסופית, 22 שקופיות |
| [final/outline.json](final/outline.json) | ה-outline שהסוכן כתב |
| [final/report.json](final/report.json), [final/trace.jsonl](final/trace.jsonl) | דוח הריצה ולוג מצומצם |
| [reports/failure_demos.json](reports/failure_demos.json) | שלושת הכשלים היזומים |
| [reports/visual_review.md](reports/visual_review.md) | סקירת כל השקופיות אחרי רינדור |
| [changes.md](changes.md) | שינויים ידניים במערכת בין הריצות |

## התקנה

נבדק עם Python 3.12.12 על macOS. מתוך התיקייה `assignment3`:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

ייצוא PDF דורש גם [LibreOffice](https://www.libreoffice.org/) (נבדק עם 26.8.3). שאר הפעולות עובדות בלעדיו.

## דרך 1: בדיקה ובנייה מקומית, בלי מודל ובלי עלות

אין צורך במפתח או בקובץ `.env`.

בדיקת המצגת שהוגשה מול ה-outline שלה:

```bash
python deck_checks.py final/four_levels.pptx final/outline.json
```

בנייה מחדש מה-outline הקיים:

```bash
mkdir -p workspace/runs/rebuild
cp final/outline.json workspace/runs/rebuild/
python deck_builder.py /runs/rebuild/outline.json rebuilt.pptx
```

המצגת נשמרת ב-`workspace/runs/rebuild/rebuilt.pptx`. הכלי אינו דורס קבצים, ולכן לבנייה נוספת צריך שם חדש.

הבדיקות האוטומטיות, ושלושת הכשלים היזומים:

```bash
python -m unittest discover -s tests
python failure_demos.py
```

גם המחברת רצה כברירת מחדל בלי מודל:

```bash
jupyter nbconvert --to notebook --execute assignment_03.ipynb --output-dir /tmp
```

## דרך 2: תהליך הסוכן המלא

דורש מפתח של Anthropic. הריצות המתועדות ארכו 67-126 שניות, ועלות ריצה מוערכת בכ-0.20-0.35 דולר.

```bash
cp .env.example .env
```

| משתנה | תפקיד |
|---|---|
| `ANTHROPIC_API_KEY` | מפתח API. נשמר רק ב-`.env`, שאינו נכנס ל-Git |
| `ANTHROPIC_MODEL` | שם המודל. הריצות נעשו עם `claude-sonnet-5-6` |
| `LANGSMITH_TRACING` | `false`; הלוג נשמר מקומית |
| `ASSIGNMENT3_RUN_AGENT` | `1` מפעיל את הסוכן מתוך המחברת. מוגדר ב-shell, לא ב-`.env` |

אחרי מילוי המפתח:

```bash
python deck_agent.py
```

כל ריצה נשמרת בתיקייה חדשה ב-`workspace/runs/<run_id>/`. להעתקת ריצה שעברה ל-`final/` ולייצוא PDF:

```bash
python export_deck.py <run_id>
```

הפקודה מחליפה את התוצרים שב-`final/`. כך עושה גם הרצת הסוכן מתוך המחברת:

```bash
ASSIGNMENT3_RUN_AGENT=1 jupyter nbconvert --to notebook --execute assignment_03.ipynb --output-dir /tmp
```

## איך זה בנוי

| קובץ | תפקיד |
|---|---|
| `workspace/brief.json`, `workspace/sources.json` | הקלט והמקורות המותרים |
| `workspace/skills/four-levels-he-deck/` | ה-Skill, חומרי הייחוס וקוד התרחיש |
| `outline_schema.py` | חוזה ה-outline, ובדיקות כיסוי, שלמות וקוד לפני בנייה |
| `deck_kit.py` | פריסות, צבעים, מחברים, צביעת קוד וכיווניות מעל `python-pptx` |
| `deck_builder.py` | `add_slide`, הכלי `build_deck` ואכיפת הנתיבים |
| `deck_checks.py` | פתיחת ה-PPTX מחדש ובדיקתו |
| `deck_agent.py` | הסוכן, לולאת התיקון, המגבלות והלוג |

במעבדה המקורית `build_slide` יוצרת קובץ חדש לכל שקופית. כאן `build_deck` יוצר מצגת אחת, מוסיף אליה את כל השקופיות עם `add_slide`, ושומר פעם אחת.

**מגבלות הריצה:** בנייה ראשונית ועד 2 סבבי תיקון, 30 קריאות מודל לסבב ו-60 בסך הכול, ו-30 דקות. הזמן נבדק לפני כל קריאה למודל. אין מודל בודק: כל בדיקות הקבלה הן קוד, ולכן מספר קריאות הבדיקה הוא 0.

**הרשאות:** הסוכן כותב רק ל-`outline.json` של הריצה שלו, ואין לו shell. `build_deck` מקבל שם קובץ בלבד ודוחה נתיב מוחלט ו-`..`.

**הצלחה** נקבעת לפי הקבצים בדיסק והלוג, ולא לפי הודעת הסוכן.

## מגבלות ידועות

- התצוגה נבדקה ב-LibreOffice וב-PowerPoint. ב-Quick Look של macOS עברית מעורבת באנגלית מוצגת בסדר שגוי.
- בדיקת החיתוך מבוססת על הערכת רוחב הטקסט, ולכן נדרשת גם סקירה חזותית.
- הבדיקות אינן מוכיחות שההסברים נכונים. התוכן נקרא ונבדק מול `references/levels.md`.
- לולאת התיקון עדיין לא הושלמה בהצלחה עם מודל אמיתי. בריצה `20261223-105820` סבב התיקון הראשון נדחה על ידי ה-API; הסיבות תוקנו ומכוסות בבדיקה עם מודל מדומה, אבל בריצה שאחריה לא נדרש תיקון. פירוט ב-`changes.md`.
- פלט המודל משתנה בין ריצות, ולכן ריצה חדשה תיצור מצגת בניסוח שונה.
- דוגמאות הקוד שדורשות מודל נבדקו תחבירית בלבד, והפלט שלהן מסומן "להמחשה". הדוגמאות המקומיות הורצו.
- המצגת מלמדת `ChatOpenAI`, כנדרש במטלה, אבל המערכת עצמה רצה עם Claude.

## ייחוס

- צבעים ודפוס תיבות הטקסט ב-`deck_kit.py` הותאמו מ-`slide_kit.py` של [ed-donner/agents](https://github.com/ed-donner/agents), ברישיון MIT. הרישיון מצורף ב-[LICENSE-ed-donner-agents.txt](LICENSE-ed-donner-agents.txt).
- תרחיש עוזר הקורס מבוסס על הרצאה 5. רשימת המקורות המלאה נמצאת ב-`workspace/sources.json`.
- הקוד פותח בעזרת Claude Code.
