"""Normalize publication history and attach topic, format, local-time and outcome metrics.

Input: reports/metricool-content.csv. Missing values stay None; no synthetic outcomes.
"""
import csv
import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "reports" / "metricool-content.csv"
TZ_NAME = "Asia/Yekaterinburg"
TOPICS = {
    "личные границы": ("границ", "личное пространство"),
    "чувство вины": ("вина", "виноват", "стыдно"),
    "быть удобной": ("удобн", "угожд", "не хочу обидеть"),
    "предательство и разочарование": ("предател", "измен", "обман", "разочар"),
    "отношения": ("отношен", "партнёр", "партнер", "муж", "любимый"),
    "страх перемен": ("страх перемен", "боюсь менять", "страшно уйти"),
    "страх одиночества": ("одиночеств", "боюсь остаться одна"),
    "самооценка": ("самооцен", "ценность себя", "неуверен"),
    "умение говорить нет": ("сказать нет", "отказать", "не умею отказывать"),
    "надо и хочу": ("надо и хочу", "между надо", "хочу, но"),
}
ALIASES = {
    "title": ("post", "title", "text", "caption", "публикация", "название", "текст"),
    "date": ("date", "published", "publication date", "дата", "дата публикации"),
    "format": ("type", "format", "content type", "тип", "формат"),
    "topic": ("topic", "тема", "рубрика"),
    "reach": ("reach", "accounts reached", "охват"),
    "views": ("views", "plays", "video views", "просмотры", "воспроизведения"),
    "likes": ("likes", "лайки"),
    "comments": ("comments", "комментарии"),
    "saves": ("saves", "saved", "сохранения"),
    "shares": ("shares", "репосты", "поделились"),
    "interactions": ("interactions", "engagements", "взаимодействия"),
    "profile_visits": ("profile visits", "profile activity", "посещения профиля"),
    "follows": ("follows", "follows from post", "подписки", "подписки с публикации"),
    "watch_time": ("watch time", "average watch time", "время просмотра"),
    "retention": ("retention", "average retention", "удержание"),
}
NUMERIC = ("reach", "views", "likes", "comments", "saves", "shares", "interactions", "profile_visits", "follows", "watch_time", "retention")
def key(v):
    return " ".join(str(v or "").strip().lower().replace("_", " ").split())
def number(v):
    if v is None or str(v).strip() == "": return None
    try: return float(str(v).strip().replace("\u00a0","").replace(" ","").replace(",",".").replace("%",""))
    except ValueError: return None
def parse_date(value):
    if not value: return None
    raw=str(value).strip()
    try: dt=datetime.fromisoformat(raw.replace("Z","+00:00"))
    except ValueError:
        dt=None
        for fmt in ("%Y-%m-%d %H:%M:%S","%Y-%m-%d %H:%M","%d.%m.%Y %H:%M","%d.%m.%Y","%Y-%m-%d"):
            try: dt=datetime.strptime(raw,fmt); break
            except ValueError: pass
    if dt is None: return None
    if dt.tzinfo is None: dt=dt.replace(tzinfo=ZoneInfo(TZ_NAME))
    return dt.astimezone(ZoneInfo(TZ_NAME))
def infer_topic(text):
    t=(text or "").lower()
    hits=[name for name, terms in TOPICS.items() if any(term in t for term in terms)]
    return hits[0] if len(hits)==1 else ("несколько тем" if hits else "не определена")
def normalize(row):
    fields={key(k):v for k,v in row.items()}
    item={}
    for field, aliases in ALIASES.items():
        item[field]=next((fields[key(a)] for a in aliases if key(a) in fields),None)
    item["title"]=str(item["title"] or "").strip()
    item["topic"]=str(item["topic"] or "").strip() or infer_topic(item["title"])
    item["format"]=str(item["format"] or "не указан").strip().lower()
    for f in NUMERIC: item[f]=number(item.get(f))
    dt=parse_date(item["date"])
    item["published_local"]=dt.isoformat() if dt else None
    item["weekday"]=dt.strftime("%A") if dt else None
    item["hour"]=dt.hour if dt else None
    item["time_slot"]=f"{dt.hour:02d}:00-{(dt.hour+2)%24:02d}:00" if dt else None
    if item["interactions"] is None:
        parts=[item[x] for x in ("likes","comments","saves","shares")]
        item["interactions"]=sum(parts) if all(x is not None for x in parts) else None
    def rate(n,d): return round(100*n/d,3) if n is not None and d is not None and d>0 else None
    item["engagement_rate_pct"]=rate(item["interactions"],item["reach"])
    item["save_rate_pct"]=rate(item["saves"],item["reach"])
    item["share_rate_pct"]=rate(item["shares"],item["reach"])
    item["follow_rate_pct"]=rate(item["follows"],item["reach"])
    item["profile_visit_rate_pct"]=rate(item["profile_visits"],item["reach"])
    item["missing_metrics"]=[x for x in ("reach","views","likes","comments","saves","shares","profile_visits","follows","watch_time","retention") if item[x] is None]
    return item
def analyse(rows):
    items=[normalize(r) for r in rows]
    return {"timezone":TZ_NAME,"publication_count":len(items),"items":items,
            "limitations":[
              "Тема определяется по явной колонке или словарю; неоднозначные/неопределённые темы требуют разметки.",
              "Для временного анализа используются только строки с распознанной датой и временем.",
              "Сравнение описательное и не доказывает причинность; отсутствующие метрики не заменяются нулями."
            ]}
def main():
    if not INPUT.exists():
        print(f"CSV отсутствует: {INPUT.relative_to(ROOT)}; аналитика не построена."); return
    with INPUT.open(encoding="utf-8-sig",newline="") as f: rows=list(csv.DictReader(f))
    data=analyse(rows); out=ROOT/"reports"; out.mkdir(exist_ok=True)
    (out/"content-analytics.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"Публикаций проанализировано: {len(data['items'])}")
if __name__=="__main__": main()
