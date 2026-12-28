"""검색으로 찾은 기사를 news.json에 추가한다.
사용: python3 news/add.py 추가목록.json
형식: [{"p":"사업장 id","d":"YYYY-MM-DD","c":"구분","t":"기사 제목","s":"언론사","u":"원문 주소","n":"한 줄 요약","k":1}]
k는 사업장 자체를 다룬 기사(직결)에만 1. 이미 있는 기사면 빈 요약과 직결 표시만 채운다."""
import json, sys, re
from datetime import datetime, timedelta
import collect as c

items = json.load(open(sys.argv[1], encoding="utf-8"))
data = json.loads(c.OUT.read_text("utf-8"))
ids = {s["id"]: s.get("skip", []) for s in json.loads((c.HERE / "sites.json").read_text("utf-8"))}
cats = {"분양·청약", "개발·인허가", "시장·금융"}
now = datetime.now(c.KST)
lo, hi = (now - timedelta(days=c.KEEP_DAYS)).strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d")
drop = c.dropped()
new = filled = 0
for i in items:
    direct = i.get("k") in (1, True, "1")
    i = {k: str(i.get(k, "")).strip() for k in "pdctsun"}
    if i["p"] not in ids or i["c"] not in cats or i["c"] in ids[i["p"]] or not re.fullmatch(r"\d{4}-\d\d-\d\d", i["d"]) or not lo <= i["d"] <= hi \
            or not re.match(r"https?://", i["u"]) or not i["t"] or not i["s"] or len(i["n"]) > 120 or (i["p"], c.key(i["u"])) in drop:
        print("제외", i["p"], i["d"], i["c"], i["t"][:40]); continue
    old = next((x for x in data["items"] if x["p"] == i["p"] and c.key(x["u"]) == c.key(i["u"])), None)
    if old:
        if i["n"] and not old.get("n"):
            old["n"] = i["n"]; filled += 1
        if direct:
            old["k"] = 1
        continue
    if direct:
        i["k"] = 1
    if not i["n"]:
        del i["n"]
    data["items"].append(i); new += 1
data["items"].sort(key=lambda x: x["d"], reverse=True)
data["checked"] = now.strftime("%Y-%m-%dT%H:%M+09:00")
c.OUT.write_text(json.dumps(data, ensure_ascii=False, indent=0), "utf-8")
print(f"신규 {new}건, 요약 보완 {filled}건, 전체 {len(data['items'])}건")
