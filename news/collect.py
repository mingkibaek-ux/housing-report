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
 ("분양·청약", r"(?<!미)분양|청약|견본주택|모델하우스|입주자모집|경쟁률|입주 ?(예정|물량|시작)|전세|할인분양"),
 ("개발·정비", r"재개발|재건축|정비사업|정비구역|정비계획|도시개발|착공|준공|복합개발|산업단지|산단|신도시|통합심의|시공사|조합|지구단위|스마트시티|국제업무지구|물류(센터|창고)|주상복합|지식산업센터|투자협약|수주|택지|그린벨트"),
 ("교통·인프라", r"GTX|KTX|지하철|철도|전철|트램|인동선|환승|역 신설|고속도로|지하화"),
 ("시장·금융", r"미분양|PF|리츠|매각|공매|경매|오피스|집값|아파트값|거래량|실거래|부동산|임대차|공실|규제지역|토지거래허가"),
]
NOISE = r"인사\]|부고|\[포토|화재|음주|살인|숨진|사망|교통사고|날씨|축제|공연|봉사|기탁|장학금|김장|동정|운세|로또"

# 유의 신호: 미분양·청약 미달은 제목뿐 아니라 요약문에 있어도 잡고, 지역도 시군구·시도까지 넓게 본다.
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
    if "미분양" in title:
        return "시장·금융"
    for name, rx in CATS:
        if re.search(rx, title, re.I):
            return name

def classify(a, site):
    """제목에 지명이 있거나, 요약 앞부분에 지명이 있으면서 제목이 부동산 주제일 때만 채택."""
    if re.search(NOISE, a["t"]) or (site.get("notopic") and re.search(site["notopic"], a["t"])):
        return None
    r = risk(a["t"], a["x"])
    if r and (re.search(site["risk"], a["t"]) or (site["id"] != "all" and risk(a["t"]) and re.search(site["risk"], a["x"][:300]))):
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

def stats(sites):
    """같은 저장소의 청약홈·미분양 데이터(월 1회 갱신)에서 시군구 지표를 뽑는다."""
    src = HERE.parent / "data"
    try:
        U, C, T = (json.loads((src / f).read_text("utf-8")) for f in ("unsold.json", "complex.json", "types.json"))
    except Exception as e:
        print("지표 생략", e); return None
    types = {}
    for t in T:
        types.setdefault(t["HOUSE_MANAGE_NO"], []).append(t["경쟁률"])
    since = (datetime.now(KST) - timedelta(days=365)).strftime("%Y-%m-%d")
    out = {}
    for s in sites:
        if not s.get("stat"):
            continue
        sd, unit, sub = s["stat"]
        u = {r["기준월"]: r["미분양"] for r in U if r["시도"] == sd and r["단위"].startswith(unit)}
        if not u:
            continue
        m = max(u); y, mm = int(m[:4]), int(m[4:])
        prev, year = f"{y - (mm == 1)}{(mm - 2) % 12 + 1:02d}", f"{y - 1}{mm:02d}"
        name = next(r["단위"] for r in U if r["시도"] == sd and r["단위"].startswith(unit) and r["기준월"] == m)
        rows = []
        for c in C:
            if c["시도"] != sd or not (c["단위"] or "").startswith(unit) or c["모집공고일"] < since or c["1순위_평균경쟁률"] is None:
                continue
            if sub and not re.search(sub, f'{c["시군구"]} {c["법정동"]}'):
                continue
            tr = [x for x in types.get(c["HOUSE_MANAGE_NO"], []) if x is not None]
            rows.append(dict(d=c["모집공고일"], n=c["단지명"], b=c["법정동"] or "", h=c["총공급세대"], r=c["1순위_평균경쟁률"],
                             lo=sum(x < 1 for x in tr), k=len(tr), u=c["청약홈링크"]))
        out[s["id"]] = dict(a=name, m=m, v=u[m], p=u.get(prev), y=u.get(year), sub="동탄구" if sub else "",
                            c=sorted(rows, key=lambda r: r["d"], reverse=True))
    return out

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
    local = set()                                # 지역 기사로 잡힌 것은 전국·공통에 중복 게재하지 않는다
    for site in sites:
        mine = [i for i in items if i["p"] == site["id"]]
        seen = {key(u) for i in mine for u in [i["u"], *i.get("m", [])]}
        for a in arts:
            if key(a["u"]) in seen or (site["id"] == "all" and key(a["u"]) in local):
                continue
            cat = classify(a, site)
            if not cat:
                continue
            seen.add(key(a["u"])); local.add(key(a["u"]))
            r = risk(a["t"], a["x"])
            dup = next((i for i in mine if similar(i, a) and i.get("r") == r), None)
            if dup:                              # 같은 보도의 다른 매체 기사는 묶음으로 처리
                dup.setdefault("m", []).append(a["u"])
                continue
            it = dict(p=site["id"], d=a["d"], c=cat, t=a["t"], s=a["s"], u=a["u"])
            if r:
                it["r"] = r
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
                               "stats": stats(sites), "items": kept}, ensure_ascii=False, indent=0), "utf-8")
    print(f"기사 {len(arts)}건 확인, 신규 {added}건, 보관 {len(kept)}건, RSS {len(feeds)-len(fails)}/{len(feeds)}")
    for f in fails:
        print("실패", *f)

if __name__ == "__main__":
    main()
