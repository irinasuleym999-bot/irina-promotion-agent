"""Recommend next content slots from learned account history; never invent performance data."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
LEARNING=ROOT/"reports"/"content-learning.json"
OUTPUT=ROOT/"reports"/"content-plan.json"
TOPIC_IDEAS=("личные границы","чувство вины","быть удобной","предательство и разочарование","отношения","страх перемен","страх одиночества","самооценка","умение говорить нет","надо и хочу")
def plan(data,limit=5):
    dims=data.get("dimensions",{})
    topics=dims.get("topic",{}); formats=dims.get("format",{}); slots=dims.get("time_slot",{})
    known_topics=sorted(((k,v) for k,v in topics.items() if v.get("status")=="evidence" and v.get("score") is not None),key=lambda x:x[1]["score"],reverse=True)
    known_formats=sorted(((k,v) for k,v in formats.items() if v.get("status")=="evidence" and v.get("score") is not None),key=lambda x:x[1]["score"],reverse=True)
    known_slots=sorted(((k,v) for k,v in slots.items() if v.get("status")=="evidence" and v.get("score") is not None),key=lambda x:x[1]["score"],reverse=True)
    recs=[]
    if known_topics and known_formats and known_slots:
        for topic,t in known_topics[:limit]:
            fmt,f=known_formats[0]; slot,s=known_slots[0]
            recs.append({"topic":topic,"format":fmt,"time_slot_local":slot,"evidence":{"topic":t,"format":f,"time_slot":s},"reason":f"Выбрано по истории аккаунта: тема {t['sample_count']} публикаций, формат {f['sample_count']}, интервал {s['sample_count']}. Сравнивайте показатели и не трактуйте это как гарантию результата.","confidence":"medium" if min(t["sample_count"],f["sample_count"],s["sample_count"])>=6 else "low"})
    else:
        missing=[name for name,vals in (("темы",known_topics),("форматы",known_formats),("временные интервалы",known_slots)) if not vals]
        recs=[{"topic":t,"format":None,"time_slot_local":None,"evidence":None,"reason":"Исследовательская гипотеза: для этой комбинации пока недостаточно подтверждённых наблюдений. Не выдавать её за статистически лучшую.","confidence":"exploration"} for t in TOPIC_IDEAS[:limit]]
        return {"recommendations":recs,"status":"exploration_only","missing_evidence":missing}
    return {"recommendations":recs,"status":"evidence_based","missing_evidence":[]}
def main():
    if not LEARNING.exists(): print("Нет content-learning.json; планирование пропущено."); return
    result=plan(json.loads(LEARNING.read_text(encoding="utf-8")))
    OUTPUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"Рекомендаций подготовлено: {len(result['recommendations'])}; статус: {result['status']}")
if __name__=="__main__": main()
