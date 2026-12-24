# עובדות על ארבע הרמות

חומר גלם, לא נוסח לשקופיות. נסחו מחדש לפי קהל היעד שב-brief.
הקוד נשען על `course_catalog.py`, ולכן `depends_on` כולל `course_catalog`. בדוגמאות עם מודל מגדירים `llm = ChatOpenAI(model=os.environ["OPENAI_MODEL"])`.

## 1. אבני בניין: `building_blocks`

מקורות: `lab1`, `lecture5`

- `llm.invoke(messages)` מקבל הודעות ומחזיר `AIMessage`, לא מחרוזת.
- `@tool` הופך פונקציה לכלי: השם, ה-docstring וטיפוסי הקלט הם החוזה שהמודל רואה.
- `llm.bind_tools([course_lookup])` מאפשר למודל לבקש פעולה. הבקשה נמצאת ב-`tool_calls`: שם, ארגומנטים ומזהה. ייתכנו אפס, אחת או כמה.
- המודל אינו מפעיל את הכלי. הקוד שלנו קורא ל-`course_lookup.invoke(call["args"])` ומחזיר `ToolMessage` עם אותו `tool_call_id`.
- זרימה: הקוד שלנו שולח הודעות למודל ומקבל `tool_calls`; הקוד שלנו מפעיל את `course_lookup` ומקבל תוצאה. המודל והכלי אינם מחוברים ישירות.
- מגבלה: כותבים ידנית את הלולאה, ההיסטוריה ותנאי העצירה.
- מתאים: קריאה בודדת, חילוץ מובנה, צעד אחד ידוע מראש.
- פלט מדוד, בלי מודל: `course_lookup.invoke({"code": "AI101"})` מחזיר `{'name': 'AI Engineering', 'prerequisite': 'Python'}`; קוד לא קיים מחזיר `{'error': 'Unknown course'}`.

## 2. תזמור: `orchestration`

מקורות: `lab2`, `lg_graph_api`, `lecture5`

- `StateGraph(LookupState)`: ה-State הוא חוזה משותף בין הצמתים, למשל `TypedDict` עם `course_code`, `facts`, `answer`. `TypedDict` אינו מאמת בזמן ריצה.
- צומת הוא פונקציה שמקבלת State ומחזירה עדכון חלקי. ללא reducer הערך מוחלף; `add_messages` משלב הודעות לפי מזהה.
- `add_edge` קובע מעבר קבוע, `add_conditional_edges` בוחר יעד לפי פונקציית ניתוב, `compile()` מחזיר גרף להרצה.
- אפשר לבנות גרף מקומי בלי מודל: `lookup` ואז `answer` או `unknown`.
- זרימה: `START`, `lookup`, ניתוב ל-`answer` או ל-`unknown`, ושניהם ל-`END`. אין כאן מודל.
- `recursion_limit` מגביל צעדי גרף, לא עלות. חריגה מעלה `GraphRecursionError`.
- מגבלה: יותר קוד חיבור, ותכנון State ומסלולים מראש.
- מתאים: מסלול ידוע, ענפים מפורשים, צורך בשליטה ובבדיקה של כל מעבר.
- פלט מדוד, בלי מודל: `AI101` מחזיר `AI Engineering: Python`; `ZZ999` מחזיר `Unknown course code`.

## 3. סוכן: `agent`

מקורות: `lab3`, `lc_agents`, `lecture5`

- `create_agent(model=, tools=, system_prompt=, middleware=, checkpointer=)` מחזיר גרף מוכן עם לולאת מודל וכלים. אין צורך ב-`compile()`.
- הלולאה מסתיימת כשתשובת המודל אינה מכילה `tool_calls`, או כשמגיעים למגבלה.
- זיכרון: `checkpointer=InMemorySaver()` יחד עם `thread_id`. שיחה עם מזהה אחר אינה רואה את ההקשר.
- Middleware: `wrap_tool_call` עוטף כל הפעלת כלי; `ModelCallLimitMiddleware(run_limit=8)` מגביל קריאות מודל להפעלה אחת.
- זרימה: `START` אל המודל; המודל והכלים הלוך ושוב; כשאין `tool_calls`, מהמודל אל `END`. את הלולאה מריץ הגרף ש-`create_agent` בנה.
- מגבלה: פחות שליטה במסלול; הבחירה בכלי נעשית בידי המודל ועשויה להשתנות.
- מתאים: שאלות פתוחות עם מספר קטן של כלים.
- כל פלט כאן הוא `illustrative`, למשל תשובה שדרישת הקדם של AI101 היא Python.

## 4. מסגרת עבודה לסוכן: `harness`

מקורות: `lab4`, `da_skills`, `da_backends`, `lecture5`

- `create_deep_agent(model=, tools=, backend=, skills=, subagents=, system_prompt=)` מוסיף מעל הסוכן תכנון (todo), מערכת קבצים, Skills והאצלה לסוכני משנה.
- `FilesystemBackend(root_dir=..., virtual_mode=True)`: הסוכן רואה את תיקיית העבודה כ-`/`. ההגבלה חלה על כלי הקבצים של ה-backend, לא על כלי Python מותאמים אישית.
- Skill: בהתחלה נטענים רק `name` ו-`description`. את `SKILL.md` המלא הסוכן קורא עם `read_file` כשהוא רלוונטי.
- סוכן משנה מותאם אינו יורש את ה-Skills של הראשי; מגדירים לו `skills` משלו.
- זרימה: המודל שבתוך `create_deep_agent` פונה לתכנון, לקבצים, ל-Skills, לסוכני משנה ול-`course_lookup`; התוצר הוא `study_guide.md`, והקוד שלנו בודק אותו.
- הרחבת התרחיש: הסוכן קורא את הקטלוג עם `course_lookup` וכותב מדריך לימוד לקובץ `/study_guide.md`.
- מגבלה: יותר קריאות, עלות ושונות. תשובה "שמרתי את הקובץ" אינה ראיה; בודקים את הקובץ.
- בדוגמת הקוד בדקו גם קיום וגם תוכן, למשל שהמדריך מזכיר את `Python` ואת `SQL`, והדפיסו שורה לכל בדיקה. קובץ קיים יכול להיות ריק או שגוי, ופלט של `True` בלבד לא מלמד זאת.
- מתאים: משימה רב-שלבית שמפיקה תוצרים.
- כל פלט כאן הוא `illustrative`.

## השוואה

| רמה | API מרכזי | מה המפתח מגדיר | מה נחסך |
|---|---|---|---|
| אבני בניין | `ChatOpenAI`, `@tool` | הודעות, סכמות, הלולאה כולה | פרוטוקול מול הספק |
| תזמור | `StateGraph` | מצב, צמתים, ניתוב, עצירה | ניהול מצב והרצה |
| סוכן | `create_agent` | מודל, כלים, הנחיה, Middleware | לולאת מודל וכלים |
| מסגרת עבודה לסוכן | `create_deep_agent` | הרשאות, Skills, האצלה, ראיות | תכנון וקבצים |

הרמות משלימות זו את זו: `create_agent` בנוי על LangGraph, ו-`create_deep_agent` בנוי מעליו. בוחרים את הרמה הפשוטה ביותר שמספיקה למשימה. בכל רמה נשארים באחריות המפתח הרשאות, גבולות, בדיקות וראיות.

## על תהליך היצירה, לשקופיות `process`

מקורות: `lab4`, `slide_kit`, `fleet_skill`, `da_skills`

- רצף: brief, outline, בדיקת סכימה, `build_deck`, בדיקת קובץ, עד שני סבבי תיקון, סטטוס סופי.
- הקוד מנהל את גבולות הלולאה; הסוכן כותב תוכן ומתקן ליקויים.
- הבדיקות דטרמיניסטיות: כיסוי, שלמות, התאמת הקובץ ל-outline ופריסה. חוות דעת של מודל אינה מחליפה אותן.
- הכלי `build_slide` המקורי יוצר שקופית אחת וקובץ חדש בכל קריאה; `build_deck` יוצר מצגת אחת ושומר פעם אחת.
