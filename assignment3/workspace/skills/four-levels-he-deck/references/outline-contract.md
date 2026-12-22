# חוזה ה-outline

קובץ JSON יחיד: `{"title": str, "slides": [slide, ...]}`. שדות לא מוכרים נדחים.
המגבלות נגזרות ממה שנכנס לתבנית בגופן קריא.

## שדות משותפים לכל שקופית

| שדה | כלל |
|---|---|
| `id` | ייחודי, אותיות קטנות באנגלית, ספרות ומקפים, למשל `agent-code` |
| `title` | עד 55 תווים |
| `topic` | אחד מהערכים שבטבלת מבנה המצגת ב-SKILL.md |
| `kind` | `title`, `bullets`, `code`, `result`, `table`, `diagram`, `sources` |
| `notes` | 20-60 מילים בעברית. מותר ריק רק ב-`title` |
| `source_ids` | לפחות מזהה אחד שמותר ב-brief. מותר ריק רק ב-`title` |

## שדות לפי kind

- `title`: `subtitle` (עד 90 תווים)
- `bullets`: `bullets`, רשימה של 2-5 שורות, עד 95 תווים כל אחת
- `code`:
  - `code`: עד 14 שורות, עד 78 תווים בשורה, Python תקין, הזחה של 4 רווחים
  - `depends_on`: רשימת `id` של שקופיות קוד קודמות שהקוד נשען עליהן, `course_catalog` אם הוא משתמש בשמות מהקובץ `course_catalog.py`, או `[]`
  - `input`: הקלט, עד 85 תווים. ב-`input` וב-`expected_output` לא מערבבים עברית עם משפט באנגלית, כי סימן השאלה קופץ לצד הלא נכון. שני קלטים מפרידים ב-` | `
  - `expected_output`: עד 3 שורות, עד 85 תווים בשורה
  - `output_kind`: `measured` או `illustrative`. ב-`measured` הפלט של `print` חייב להיות זהה ל-`expected_output`
- `result`: ארבעה שדות טקסט, עד 150 תווים כל אחד: `outcome`, `limitation`, `use_case`, `developer_responsibility`
- `table`: `rows`, רשימת שורות. הראשונה כותרת, והעמודה הראשונה תוצג מימין. 3-6 שורות, 2-4 עמודות באורך אחיד, עד 45 תווים בתא
- `diagram`: `steps`, רשימה של 3-6 תיבות עוקבות, כל אחת `{"label": עד 24 תווים, "detail": עד 45 תווים}`
- `sources`: `note`, משפט אחד עד 100 תווים. רשימת המקורות עצמה נבנית אוטומטית מכל ה-`source_ids`

## קוד measured

הבודק מריץ את הקוד בתהליך נפרד, בלי רשת ובלי מפתחות. מותר לייבא רק מ-`langchain_core.tools`, `langgraph.graph`, `typing`, `typing_extensions` ו-`json`. שקופיות שהקוד תלוי בהן מורצות לפניו, ולכן גם הן צריכות לרוץ בלי מודל.

## דוגמה למבנה של שקופית code

```json
{
  "id": "example-code",
  "title": "דוגמה למבנה בלבד",
  "topic": "building_blocks",
  "kind": "code",
  "code": "print(course_lookup.invoke({\"code\": \"AI101\"}))",
  "depends_on": ["course_catalog"],
  "input": "code=\"AI101\"",
  "expected_output": "{'name': 'AI Engineering', 'prerequisite': 'Python'}",
  "output_kind": "measured",
  "notes": "כאן מפעילים את הכלי ישירות, בלי מודל, כדי לבדוק שהקטלוג מחזיר את הנתון הנכון לפני שמחברים את הכלי ללולאה של סוכן. אם הבדיקה נכשלת, הבעיה בנתונים ולא במודל.",
  "source_ids": ["lab1"]
}
```
