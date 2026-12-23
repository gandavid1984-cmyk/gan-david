#!/usr/bin/env python3
"""שמירה בטוחה של תוצאות העיבוד (תרגום ושמע) ל-main, בלי התנגשויות.

המקרה: העיבוד רץ שעה, ובינתיים נדחף ל-main שינוי (ידיעות חדשות, או ריצה קודמת שהשלימה חלק מהעבודה).
במקום rebase שנכשל על התנגשות add/add — לוקחים את main העדכני כבסיס, ומוסיפים אליו רק מה שחסר בו:
  - קבצי audio/*.mp3: קובץ שכבר קיים ב-main נשאר כמו שהוא (השמות דטרמיניסטיים), רק חסרים מועתקים.
  - data/news.json: מ-main נשארים כל השדות; מהגרסה שלנו מועתקים רק תרגומים (tr) שחסרים ב-main,
    ושדות audio / audioTr מחושבים מחדש מהקבצים שקיימים בפועל.
מנסים עד 3 פעמים (fetch -> מיזוג -> push). לעולם לא מוחקים תרגום או שמע שכבר ב-main.
שימוש: python3 tools/merge_push.py            (מתוך שורש המאגר, אחרי שהעבודה נשמרה בקבצים ללא commit)
"""
import json, os, re, subprocess, sys, shutil, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
LEVELS = ("easy", "medium", "hard", "expert")

def sh(*cmd, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}: {r.stderr.strip() or r.stdout.strip()}")
    return r

def fill(dst, src):
    """משלים ב-dst רק מה שחסר/ריק, מתוך src (רקורסיבית לתרגומים). לא דורס ערך קיים."""
    for k, v in src.items():
        if isinstance(v, dict):
            if not isinstance(dst.get(k), dict):
                if k in dst and dst[k]: continue
                dst[k] = {}
            fill(dst[k], v)
        elif k not in dst or dst[k] in ("", None, [], {}):
            dst[k] = v

def recompute_audio(items):
    for it in items:
        have = [lv for lv in LEVELS if os.path.exists(f"audio/{it['id']}-{lv}.mp3")]
        if have: it["audio"] = have
        else: it.pop("audio", None)
        atr = {l: [lv for lv in LEVELS if os.path.exists(f"audio/{it['id']}-{lv}-{l}.mp3")] for l in ("en", "ru", "es")}
        atr = {l: v for l, v in atr.items() if v}
        if atr: it["audioTr"] = atr
        else: it.pop("audioTr", None)

def main():
    if not (sh("git", "status", "--porcelain", "data", "audio").stdout.strip()):
        print("אין שינויים לשמור."); return 0
    # 1) שומרים את מה שהופק בתיקייה זמנית
    tmp = tempfile.mkdtemp()
    ours = json.load(open("data/news.json", encoding="utf-8"))
    ours_audio = [f for f in os.listdir("audio") if f.endswith(".mp3")] if os.path.isdir("audio") else []
    shutil.copytree("audio", os.path.join(tmp, "audio"))
    print(f"נשמר מקומית: {len(ours['items'])} ידיעות, {len(ours_audio)} קבצי שמע")

    for attempt in range(1, 4):
        sh("git", "fetch", "-q", "origin", "main")
        # 2) בסיס חדש: main העדכני
        sh("git", "reset", "-q", "--hard", "origin/main")
        sh("git", "clean", "-fdq", "data", "audio")      # שאריות מקומיות (למשל יתומים) לא נכנסות
        theirs = json.load(open("data/news.json", encoding="utf-8"))
        by_id = {it["id"]: it for it in ours["items"]}
        added_tr = 0
        for it in theirs["items"]:
            src = by_id.get(it["id"])
            if src and src.get("tr"):
                before = json.dumps(it.get("tr") or {}, sort_keys=True)
                fill(it.setdefault("tr", {}), src["tr"])
                if json.dumps(it["tr"], sort_keys=True) != before: added_tr += 1
        ids = {it["id"] for it in theirs["items"]}
        os.makedirs("audio", exist_ok=True)
        added_audio = 0
        for f in os.listdir(os.path.join(tmp, "audio")):
            m = re.match(r"^(?P<id>.+)-(easy|medium|hard|expert)(-(en|ru|es))?\.mp3$", f)
            if not m or m.group("id") not in ids: continue          # ידיעה שנמחקה/נגזמה — לא מחזירים שמע שלה
            if not os.path.exists(os.path.join("audio", f)):
                shutil.copy2(os.path.join(tmp, "audio", f), os.path.join("audio", f)); added_audio += 1
        recompute_audio(theirs["items"])
        json.dump(theirs, open("data/news.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"ניסיון {attempt}: נוספו תרגומים ל-{added_tr} ידיעות ו-{added_audio} קבצי שמע על גבי main")
        sh("git", "add", "-A", "data", "audio")
        if sh("git", "diff", "--cached", "--quiet", check=False).returncode == 0:
            print("main כבר מכיל את הכול — אין מה לדחוף."); return 0
        sh("git", "commit", "-q", "-m", "עיבוד אוטומטי: תרגום ושמע [skip ci]")
        r = sh("git", "push", "origin", "HEAD:main", check=False)
        if r.returncode == 0:
            print("נדחף בהצלחה."); return 0
        print(f"דחיפה נדחתה ({r.stderr.strip()[-200:]}) — מנסה שוב"); time.sleep(5 * attempt)
    print("::error::לא הצלחתי לדחוף אחרי 3 ניסיונות — העיבוד לא נשמר; להריץ שוב את postprocess"); return 1

if __name__ == "__main__":
    sys.exit(main())
