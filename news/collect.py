"""사업장 인근 뉴스 수집기: 언론사 공개 RSS → news/data/news.json (표준 라이브러리만 사용)
본문은 저장하지 않는다. RSS 요약문은 지역 판별에만 쓰고 제목·링크·발행일만 남긴다."""
import json, re, html, sys, urllib.request, pathlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

HERE = pathlib.Path(__file__).parent
OUT = HERE / "data" / "news.json"
KST = timezone(timedelta(hours=9))
KEEP_DAYS, MAX_PER_SITE = 365, 200

CATS = [
 ("분양·청약", r"분양|청약|견본주택|모델하우스|입주자모집|경쟁률|입주 ?(예정|물량|시작)|전세|할인분양"),
 ("개발·정비", r"재개발|재건축|정비사업|정비구역|정비계획|도시개발|착공|준공|복합개발|산업단지|산단|신도시|통합심의|시공사|조합|지구단위|스마트시티|국제업무지구|물류(센터|창고)|주상복합|지식산업센터|투자협약|수주|택지|그린벨트"),
 ("교통·인프라", r"GTX|KTX|지하철|철도|전철|트램|인동선|환승|역 신설|고속도로|지하화"),
 ("시장·금융", r"미분양|PF|리츠|매각|공매|경매|오피스|집값|아파트값|거래량|실거래|부동산|임대차|공실|규제지역|토지거래허가"),
]
NOISE = r"인사\]|부고|\[포토|화재|음주|살인|숨진|사망|교통사고|날씨|축제|공연|봉사|기탁|장학금|김장|동정|운세|로또"

def clean(s):
    s = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", s or "", flags=re.S)
    s = html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(s)))
    return re.sub(r"\s+", " ", s).strip()

def tag(block, name):
    m = re.search(rf"<{name}(?:\s[^>]*)?>(.*?)</{name}>", block, re.S)
    return m.group(1) if m else ""

def when(s):
    s = clean(s)
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)", s)
    if m:
        return "-".join(m.groups())
    try:
        d = parsedate_to_datetime(re.sub(r"^(\w{3}),(?=\S)", r"\1, ", s))
        return (d if d.tzinfo else d.replace(tzinfo=KST)).astimezone(KST).strftime("%Y-%m-%d")
    except Exception:
        return None

def fetch(line):
    src, url = line.split("|", 1)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; news-rss-reader)"})
        raw = urllib.request.urlopen(req, timeout=25).read()
        enc = re.search(rb'encoding=["\']([\w-]+)', raw[:200])
        text = raw.decode(enc.group(1).decode() if enc else "utf-8", "replace")
        out = []
        for b in re.findall(r"<item[ >].*?</item>", text, re.S):
            link = clean(tag(b, "link"))
            if re.match(r"https?://", link):
                out.append(dict(t=clean(tag(b, "title")), d=when(tag(b, "pubDate") or tag(b, "dc:date")),
                                u=link, s=src, x=clean(tag(b, "description"))[:600]))
        return url, out, None if out else "기사 없음"
    except Exception as e:
        return url, [], str(e)[:80]

def category(title):
    for name, rx in CATS:
        if re.search(rx, title, re.I):
            return name

def classify(a, site):
    """제목에 지명이 있거나, 요약 앞부분에 지명이 있으면서 제목이 부동산 주제일 때만 채택."""
    if re.search(NOISE, a["t"]) or (site.get("notopic") and re.search(site["notopic"], a["t"])):
        return None
    cat = category(a["t"])
    if not cat and site.get("topic") and re.search(site["topic"], a["t"]):
        cat = "시장·금융"
    if not cat:
        return None
    lead = a["t"] + " " + a["x"][:220]
    for words in site["match"]:
        # 조건어 전부가 제목+요약 앞부분에 있고, 핵심 지명(첫 단어)은 제목에 있거나 고유명일 것
        if all(w in lead for w in words) and (words[0] in a["t"] or len(words) == 1):
            return cat
    return None

def toks(t):
    t = re.sub(r"[^0-9A-Za-z가-힣]", "", t)
    return {t[i:i + 2] for i in range(len(t) - 1)}

def similar(a, b):
    x, y = toks(a["t"]), toks(b["t"])
    return bool(x and y) and len(x & y) / min(len(x), len(y)) >= 0.6 and \
        abs((datetime.fromisoformat(a["d"]) - datetime.fromisoformat(b["d"])).days) <= 7

def key(u):
    return re.sub(r"^https?://(www\.|m\.)?", "", u).rstrip("/")

def main():
    now = datetime.now(KST)
    cutoff = (now - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    today = now.strftime("%Y-%m-%d")
    sites = json.loads((HERE / "sites.json").read_text("utf-8"))
    data = json.loads(OUT.read_text("utf-8")) if OUT.exists() else {"items": []}
    items = [i for i in data["items"] if i["d"] >= cutoff]
    feeds = [l.strip() for l in (HERE / "feeds.txt").read_text("utf-8").splitlines() if "|" in l and not l.startswith("#")]
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(fetch, feeds))
    fails = [(u, e) for u, _, e in res if e]
    arts = sorted((a for _, l, _ in res for a in l if a["t"] and a["d"] and cutoff <= a["d"] <= today), key=lambda a: a["d"])
    added = 0
    for site in sites:
        mine = [i for i in items if i["p"] == site["id"]]
        seen = {key(u) for i in mine for u in [i["u"], *i.get("m", [])]}
        for a in arts:
            if key(a["u"]) in seen:
                continue
            cat = classify(a, site)
            if not cat:
                continue
            seen.add(key(a["u"]))
            dup = next((i for i in mine if similar(i, a)), None)
            if dup:                              # 같은 보도의 다른 매체 기사는 묶음으로 처리
                dup.setdefault("m", []).append(a["u"])
                continue
            it = dict(p=site["id"], d=a["d"], c=cat, t=a["t"], s=a["s"], u=a["u"])
            mine.append(it); items.append(it); added += 1
    items.sort(key=lambda i: i["d"], reverse=True)
    n, kept = {}, []
    for i in items:
        n[i["p"]] = n.get(i["p"], 0) + 1
        if n[i["p"]] <= MAX_PER_SITE:
            kept.append(i)
    if len(fails) == len(feeds):
        sys.exit("모든 RSS 수집 실패 — 기존 데이터를 유지합니다.")
    OUT.write_text(json.dumps({"checked": now.strftime("%Y-%m-%dT%H:%M+09:00"), "feeds": len(feeds), "ok": len(feeds) - len(fails),
                               "items": kept}, ensure_ascii=False, indent=0), "utf-8")
    print(f"기사 {len(arts)}건 확인, 신규 {added}건, 보관 {len(kept)}건, RSS {len(feeds)-len(fails)}/{len(feeds)}")
    for f in fails:
        print("실패", *f)

if __name__ == "__main__":
    main()
