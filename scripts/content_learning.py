"""Learn conservative topic/format/time-slot scores from normalized publication outcomes."""
import json
import statistics
from pathlib import Path
from content_analytics import INPUT, analyse
ROOT=Path(__file__).resolve().parents[1]
ANALYTICS=ROOT/"reports"/"content-analytics.json"
OUTPUT=ROOT/"reports"/"content-learning.json"
MIN_SAMPLES=3
def median_metric(rows,key):
    vals=[r[key] for r in rows if r.get(key) is not None]
    return round(statistics.median(vals),3) if vals else None
def group_score(rows):
    # Multi-signal outcome score; normalize within the observed dataset, not against arbitrary internet benchmarks.
    metric_keys=("engagement_rate_pct","save_rate_pct","share_rate_pct","follow_rate_pct","profile_visit_rate_pct")
    available={k:[r[k] for r in rows if r.get(k) is not None] for k in metric_keys}
    medians={k:(statistics.median(v) if v else None) for k,v in available.items()}
    # A group's score is the mean of available metric medians; only comparable within this dataset.
    score=round(sum(v for v in medians.values() if v is not None)/max(1,sum(v is not None for v in medians.values())),3) if any(v is not None for v in medians.values()) else None
    n=len(rows); confidence=round(n/(n+MIN_SAMPLES),3)
    return {"sample_count":n,"confidence":confidence,"score":score,
            "median_metrics":{k:median_metric(rows,k) for k in ("reach","views","engagement_rate_pct","save_rate_pct","share_rate_pct","profile_visit_rate_pct","follow_rate_pct")},
            "status":"evidence" if n>=MIN_SAMPLES and score is not None else "insufficient_data"}
def learn(items):
    dimensions={"topic":{},"format":{},"time_slot":{}}
    for dim in dimensions:
        groups={}
        for row in items:
            value=row.get(dim)
            if value and value not in ("не определена","несколько тем","не указан"):
                groups.setdefault(value,[]).append(row)
        dimensions[dim]={k:group_score(v) for k,v in sorted(groups.items())}
    return {"publication_count":len(items),"minimum_samples":MIN_SAMPLES,"dimensions":dimensions,
            "interpretation":"Оценка — среднее доступных медианных относительных метрик; не прогноз и не причинный эффект. Доверие зависит от числа публикаций."}
def main():
    if not ANALYTICS.exists():
        if not INPUT.exists(): print("Нет Metricool CSV; обучение пропущено."); return
        data=analyse(list(__import__("csv").DictReader(INPUT.open(encoding="utf-8-sig",newline=""))))
        ANALYTICS.parent.mkdir(exist_ok=True); ANALYTICS.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    data=json.loads(ANALYTICS.read_text(encoding="utf-8"))
    learned=learn(data.get("items",[])); OUTPUT.write_text(json.dumps(learned,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"Обучающие наблюдения: {learned['publication_count']}")
if __name__=="__main__": main()
