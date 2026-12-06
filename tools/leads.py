#!/usr/bin/env python3
"""מועמדים לידיעות ("leads") מ-Gemini — בקשה אחת ביום, בלי לגעת בידיעות.

המטרה: לתת למשימה הלילית של Claude כיוונים לחיפוש (אנשים שנולדו בתאריך, אירועים בהיסטוריה, רעיונות לנושאי הסבב).
התשובה של Gemini אינה מקור ואינה מאומתת: Claude חייב לאמת כל מועמד מול מקור מאושר לפני שהוא כותב עליו.
התוצאה נשמרת ב-data/leads.json. בכל כשל (מכסה/רשת/פורמט) נכתב status שאינו "ok" — והמשימה הלילית מתריעה ליפית.
בקשה אחת בלבד לריצה (אין ניסיונות חוזרים על 429, כדי לא לשרוף מכסה); מודל שני רק אם הראשון נכשל בשגיאה שאינה מכסה.
"""
import json, os, sys, time, datetime, urllib.request, urllib.error

KEY = os.environ.get("GEMINI_API_KEY", "").strip()
MODELS = [m.strip() for m in os.environ.get("GEMINI_MODELS", "gemini-3.8-flash,gemini-3.5-flash-lite").split(",") if m.strip()]
GURL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "leads.json")
HEB_MONTHS = ["ינואר","פברואר","מרץ","אפריל","מאי","יוני","יולי","אוגוסט","ספטמבר","אוקטובר","נובמבר","דצמבר"]
ROT = {6: ["economy","nature","holidays","transport"],   # ראשון (weekday() של פייתון: שני=0 ... ראשון=6)
       0: ["health","science","tech","sport"],
       1: ["culture","food","community","history"],
       2: ["economy","nature","holidays","transport"],
       3: ["health","science","tech","sport"],
       4: ["culture","food","community","history"],
       5: ["health","science","tech","sport"]}

def israel_target_date():
    """התאריך שהמשימה הלילית תכתוב עליו: ריצה ב-23:00 (או 00:00 בקיץ) שעון ישראל — התאריך של 'עוד שלוש שעות'."""
    try:
        from zoneinfo import ZoneInfo
        now = datetime.datetime.now(ZoneInfo("Asia/Jerusalem"))
    except Exception:
        now = datetime.datetime.utcnow() + datetime.timedelta(hours=2)
    return (now + datetime.timedelta(hours=3)).date()

def build_prompt(d):
    topics = ROT[d.weekday()]
    return f"""You help a Hebrew news editor for elderly readers in Israeli nursing homes find LEADS (not facts) for tomorrow's items.
Target date: {d.day} {HEB_MONTHS[d.month-1]} ({d.isoformat()}).
Return ONLY a JSON object with exactly these keys:
- "birthdays": 6 people born on exactly {d.day} {HEB_MONTHS[d.month-1]} (any year 1880-1950 preferred) whom elderly Israelis may know (Israeli artists, actors, singers, leaders, scientists, writers, athletes first; then world-famous). Each: {{"name_he": Hebrew name, "name_en": English name, "year": birth year, "field": short Hebrew description}}. Include only people you are highly confident were born on that exact day; otherwise return fewer.
- "onthisday": 5 pleasant events on {d.day} {HEB_MONTHS[d.month-1]} (inventions, discoveries, culture, Jewish/Israeli history; no wars, disasters, deaths). Each: {{"year": year, "event_he": one Hebrew sentence, "search_en": an English search phrase}}. Only events you are highly confident about.
- "topics": an object with the keys {json.dumps(topics)}; for each key a list of 2 ideas for a recent (last 7 days) or interesting-fact item in Israel/world for that topic. Each: {{"idea_he": short Hebrew idea, "search_he": a Hebrew search phrase for Israeli news sites}}.
Do not invent. Everything you return is only a lead that a human will verify against sources."""

def call(model, prompt):
    gc = {"temperature": 0.3, "responseMimeType": "application/json", "maxOutputTokens": 4096}
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gc}).encode()
    req = urllib.request.Request(GURL.format(model), data=body, headers={"x-goog-api-key": KEY, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        j = json.loads(r.read().decode("utf-8"))
    return json.loads(j["candidates"][0]["content"]["parts"][0]["text"]), j.get("usageMetadata", {})

def save(obj):
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)

def main():
    d = israel_target_date()
    base = {"for_date": d.isoformat(), "generated_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "note": "מועמדים מ-Gemini — לא מקור ולא מאומתים. חובה לאמת כל מועמד מול מקור מאושר לפני כתיבה.",
            "requests": 0}
    if "--dry" in sys.argv:
        print(build_prompt(d)); return 0
    if not KEY:
        save({**base, "status": "error", "error": "אין GEMINI_API_KEY"}); print("אין מפתח"); return 1
    prompt = build_prompt(d)
    for model in MODELS:
        base["requests"] += 1
        try:
            data, usage = call(model, prompt)
        except urllib.error.HTTPError as e:
            msg = e.read()[:300].decode("utf-8", "replace")
            if e.code == 429 or "RESOURCE_EXHAUSTED" in msg:
                save({**base, "status": "quota", "error": f"HTTP {e.code} — מכסת Gemini נגמרה/הוגבלה ({model}): {msg}"})
                print(f"::error::מכסת Gemini: HTTP {e.code} {msg}"); return 2     # לא מנסים שוב ולא עוברים למודל אחר
            print(f"  {model}: HTTP {e.code} {msg}"); last = f"HTTP {e.code} {msg}"; continue
        except Exception as e:
            print(f"  {model}: {type(e).__name__}: {e}"); last = f"{type(e).__name__}: {e}"; continue
        if not isinstance(data, dict) or not all(k in data for k in ("birthdays", "onthisday", "topics")):
            last = "פורמט תשובה לא תקין"; continue
        save({**base, "status": "ok", "model": model,
              "tokens": {"prompt": usage.get("promptTokenCount"), "output": usage.get("candidatesTokenCount"), "total": usage.get("totalTokenCount")},
              **{k: data[k] for k in ("birthdays", "onthisday", "topics")}})
        print(f"נשמר data/leads.json ({model}; {usage.get('totalTokenCount')} טוקנים)"); return 0
    save({**base, "status": "error", "error": last})
    print(f"::error::leads נכשל: {last}"); return 1

if __name__ == "__main__":
    sys.exit(main())
