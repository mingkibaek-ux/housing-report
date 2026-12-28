"""사업장 인근 뉴스 수집기: 언론사 공개 RSS → news/data/news.json (표준 라이브러리만 사용)
본문은 저장하지 않는다. RSS 요약문은 지역 판별에만 쓰고 제목·링크·발행일만 남긴다."""
import json, re, html, sys, urllib.request, pathlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

HERE = pathlib.Path(__file__).parent
OUT = HERE / "data" / "news.json"
DROP = HERE / "exclude.txt"          # 관련이 적어 뺀 기사: "사업장id 주소" 한 줄씩, 다시 수집하지 않는다
KST = timezone(timedelta(hours=9))
KEEP_DAYS, MAX_PER_SITE = 365, 200

# 구분은 3개. 위에서부터 먼저 맞는 것을 쓴다.
CATS = [
 ("시장·금융", r"공실|캠코|매입약정|매입임대|오피스(?!텔)|입주율|임대료|리츠|브릿지론|\bPF\b|PF ?(정상화|사업장|대출|시장)|리파이낸싱|공매(?!도)|유찰|매각|펀드|물류센터.*(거래|투자|시장|공급)"),
 ("분양·청약", r"분양|청약|견본주택|모델하우스|입주자모집|경쟁률|입주 ?(예정|물량|시작)|줍줍|미달"),
 ("개발·인허가", r"재개발|재건축|정비사업|정비구역|정비계획|모아타운|지역주택조합|지주택|도시개발|도시계획|착공|준공|복합개발|산업단지|산단|신도시|심의|시공사|시공권|조합|지구단위|스마트시티|국제업무지구|물류(센터|창고)|주상복합|지식산업센터|투자협약|수주|택지|그린벨트|개발제한|인허가|허가|사업승인|승인|고시|공람|용적률|토지거래허가|GTX|KTX|지하철|철도|전철|트램|인동선|환승|역 신설|고속도로|지하화|(?<!관광)(?<!산업)개발"),
 ("시장·금융", r"집값|아파트값|거래량|실거래|부동산|임대차|규제지역"),
]
NOISE = r"인사\]|부고|\[포토|화재|음주|살인|숨진|사망|교통사고|날씨|축제|공연|봉사|기탁|장학금|김장|동정|운세|로또|관심 물건|오늘의 "

# 놓치면 안 되는 신호: 미분양·청약 미달은 제목뿐 아니라 요약문에 있어도 잡고, 지역도 시군구·시도까지 넓게 본다.
RISK = [
 ("청약 부진·미달", r"미달|\b0\.\d+ ?대 ?1|경쟁률.{0,8}(급락|추락|저조|하락|뚝)|청약.{0,12}(한파|부진|찬바람|냉기|먹구름|외면|실패|참패)"),
 ("미분양", r"미분양|불 ?꺼진"),
 ("할인·잔여", r"할인 ?분양|무순위|줍줍|임의공급|잔여 ?(세대|가구|물량)|선착순|계약률|계약 ?(해지|포기|취소|조건|문턱)|마이너스 ?피|분양가 ?인하"),
 ("공매·부실", r"공매(?!도)|유찰|법정관리|회생|워크아웃|부도(?!심)|파산|공사 ?(중단|지연)|책임준공|시공사 ?(교체|이탈|철수)|사업 ?(무산|좌초|중단)|무산|연체|디폴트|기한이익|유동성 ?위기|부실"),
 ("공실", r"공실"),
]
CTX = r"청약|분양|특공|특별공급|단지|아파트|주택|PF|부동산|오피스|지식산업센터|물류|상가|건설|시행사|신탁|재건축|재개발"

def risk(t, x=""):
    for name, rx in RISK:
        if re.search(rx, t) and re.search(CTX, t + " " + x[:220]):
            return name
    for name, rx in RISK[:2]:                    # 요약문은 미달·미분양만 본다
        if re.search(rx, x[:300]) and re.search(CTX, t):
            return name
    return None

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
    cat = pick(a, site)
    return None if cat in site.get("skip", []) else cat

def pick(a, site):
    """제목에 지명이 있거나, 요약 앞부분에 지명이 있으면서 제목이 부동산 주제일 때만 채택."""
    if re.search(NOISE, a["t"]) or (site.get("notopic") and re.search(site["notopic"], a["t"])):
        return None
    if site.get("market") and re.search(site["market"], a["t"]):
        return category(a["t"]) or "시장·금융"
    if risk(a["t"], a["x"]) and (re.search(site["wide"], a["t"]) or (risk(a["t"]) and re.search(site["wide"], a["x"][:300]))):
        return category(a["t"]) or "시장·금융"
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

def dropped():
    rows = [l.split(None, 1) for l in DROP.read_text("utf-8").splitlines() if l.strip() and not l.startswith("#")] if DROP.exists() else []
    return {(p, key(u.strip())) for p, u in rows}

def is_direct(site, title, lead=""):
    """사업장 자체를 다룬 기사인지. 지번·건물명·구역명 등 고유 식별자(direct)가 있어야 하고,
    이름이 비슷한 다른 사업(other)이 함께 나오면 자동으로는 표시하지 않는다(매일 아침 본문 확인 후 표시)."""
    d, o = site.get("direct"), site.get("other")
    if not d:
        return False
    if re.search(d, title):
        return not (o and re.search(o, title))
    text = title + " " + (lead or "")
    return bool(re.search(d, text)) and not (o and re.search(o, text))

def main():
    now = datetime.now(KST)
    cutoff = (now - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    today = now.strftime("%Y-%m-%d")
    sites = json.loads((HERE / "sites.json").read_text("utf-8"))
    data = json.loads(OUT.read_text("utf-8")) if OUT.exists() else {"items": []}
    drop = dropped()
    items = [i for i in data["items"] if i["d"] >= cutoff and (i["p"], key(i["u"])) not in drop]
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
            if key(a["u"]) in seen or (site["id"], key(a["u"])) in drop:
                continue
            cat = classify(a, site)
            if not cat:
                continue
            seen.add(key(a["u"]))
            direct = is_direct(site, a["t"], a["x"])
            dup = next((i for i in mine if similar(i, a) and bool(risk(i["t"])) == bool(risk(a["t"]))), None)
            if dup:                              # 같은 보도의 다른 매체 기사는 묶음으로 처리
                dup.setdefault("m", []).append(a["u"])
                if direct:
                    dup["k"] = 1
                continue
            it = dict(p=site["id"], d=a["d"], c=cat, t=a["t"], s=a["s"], u=a["u"])
            if direct:
                it["k"] = 1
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
