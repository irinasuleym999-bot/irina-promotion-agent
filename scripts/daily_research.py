import asyncio,csv
from datetime import datetime,timezone
from pathlib import Path
from playwright.async_api import async_playwright

ROOT=Path(__file__).resolve().parents[1]
targets=list(csv.DictReader((ROOT/"config/targets.csv").open(encoding="utf-8")))
out=ROOT/"reports"; out.mkdir(exist_ok=True)
day=datetime.now(timezone.utc).strftime("%Y-%m-%d")

async def main():
    checked=[]
    async with async_playwright() as p:
        browser=await p.chromium.launch()
        page=await browser.new_page()
        for t in targets:
            if t.get("verification_status")=="owned": continue
            try:
                response=await page.goto(t["url"],wait_until="domcontentloaded",timeout=20000)
                status=str(response.status) if response else "no response"
                title=(await page.title())[:120]
                note="URL responds; audience activity and promotion rules still require human review."
            except Exception as e:
                status="error"; title=""; note=f"Could not verify automatically: {type(e).__name__}"
            checked.append({**t,"http_status":status,"page_title":title,"checked_at_utc":day,"finding":note})
        await browser.close()
    with (out/f"targets-{day}.csv").open("w",newline="",encoding="utf-8-sig") as f:
        fields=list(checked[0]) if checked else ["url","finding"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(checked)
    lines=[f"# Daily report — {day}","","## KPI: subscriber growth","","- VK: no verified data; community statistics required.","- Telegram: no verified data; channel statistics required.","- MAX: no verified data; channel statistics required.","- Attribution/conversion: no verified data unless platform analytics or tagged links are available.","","## Public page checks","","| Platform | Name | URL | HTTP status |","|---|---|---|---:|"]
    lines += [f'| {x["platform"]} | {x["name"]} | {x["url"]} | {x["http_status"]} |' for x in checked]
    lines += ["","## Actions and next steps","","This run only checks public URLs. It does not join groups, post comments, message users, scrape personal data, or claim subscribers. Review each community's rules and prepare any outreach for Irina's approval."]
    (out/f"report-{day}.md").write_text("\n".join(lines),encoding="utf-8")
if __name__=="__main__": asyncio.run(main())
