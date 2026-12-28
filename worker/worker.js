// 분양성 분석 사이트용 Cloudflare Worker (무료 플랜)
//  - GET  /last           : 마지막으로 누군가 연 지역(시도·시군구·법정동)
//  - POST /e              : 이용 기록(visit 방문 / view 지역 선택 / dl 다운로드)
//  - GET  /stats          : 접속자 현황 (Authorization: Bearer <ADMIN_KEY> 필요, 관리자만)
// 바인딩: D1 데이터베이스를 변수명 DB 로, 비밀값 ADMIN_KEY 를 설정.
// IP·브라우저 정보는 저장하지 않음. 방문자는 브라우저에 만든 임의 ID(vid)로만 구분.

const CORS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET,POST,OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type,Authorization',
};
const json = (o, s = 200) => new Response(JSON.stringify(o), { status: s, headers: { ...CORS, 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' } });
const str = (v, n = 40) => (typeof v === 'string' ? v.slice(0, n) : null);
const kstDay = (t) => new Date(t + 9 * 3600e3).toISOString().slice(0, 10);
let ready = false;
async function init(db) {
  if (ready) return;
  await db.batch([
    db.prepare('CREATE TABLE IF NOT EXISTS ev (t INTEGER, day TEXT, vid TEXT, type TEXT, dev TEXT, site TEXT, sido TEXT, unit TEXT, dong TEXT, extra TEXT, owner INTEGER)'),
    db.prepare('CREATE INDEX IF NOT EXISTS ev_day ON ev(day)'),
    db.prepare('CREATE TABLE IF NOT EXISTS last (id INTEGER PRIMARY KEY, sido TEXT, unit TEXT, dong TEXT, t INTEGER)'),
  ]);
  ready = true;
}

export default {
  async fetch(req, env) {
    if (req.method === 'OPTIONS') return new Response(null, { headers: CORS });
    const url = new URL(req.url), db = env.DB;
    try {
      await init(db);
      if (url.pathname === '/last' && req.method === 'GET') {
        const r = await db.prepare('SELECT sido,unit,dong,t FROM last WHERE id=1').first();
        return json(r || {});
      }
      if (url.pathname === '/e' && req.method === 'POST') {
        const b = await req.json().catch(() => ({}));
        const type = ['visit', 'view', 'dl'].includes(b.type) ? b.type : null;
        if (!type) return json({ ok: false }, 400);
        const t = Date.now(), sido = str(b.sido, 10), unit = str(b.unit, 20), dong = str(b.dong, 30);
        const q = [db.prepare('INSERT INTO ev VALUES (?,?,?,?,?,?,?,?,?,?,?)').bind(t, kstDay(t), str(b.vid, 24), type, str(b.dev, 6), str(b.site, 10), sido, unit, dong, str(b.extra, 40), b.owner ? 1 : 0)];
        if (type === 'view' && sido && unit && dong)
          q.push(db.prepare('INSERT INTO last (id,sido,unit,dong,t) VALUES (1,?,?,?,?) ON CONFLICT(id) DO UPDATE SET sido=excluded.sido,unit=excluded.unit,dong=excluded.dong,t=excluded.t').bind(sido, unit, dong, t));
        await db.batch(q);
        return json({ ok: true });
      }
      if (url.pathname === '/stats' && req.method === 'GET') {
        if (!env.ADMIN_KEY || req.headers.get('Authorization') !== `Bearer ${env.ADMIN_KEY}`) return json({ error: 'unauthorized' }, 401);
        const own = url.searchParams.get('owner') === '1' ? '' : ' AND owner=0';
        const now = Date.now(), d0 = kstDay(now), d7 = kstDay(now - 6 * 864e5), d30 = kstDay(now - 29 * 864e5);
        const one = (sql, ...a) => db.prepare(sql).bind(...a).first();
        const all = async (sql, ...a) => (await db.prepare(sql).bind(...a).all()).results;
        const sum = async (from) => one(`SELECT SUM(type='visit') visits, COUNT(DISTINCT CASE WHEN type='visit' THEN vid END) users, SUM(type='view') views, SUM(type='dl') dls FROM ev WHERE day>=?${own}`, from);
        return json({
          today: await sum(d0), week: await sum(d7), month: await sum(d30),
          total: await one(`SELECT SUM(type='visit') visits, COUNT(DISTINCT CASE WHEN type='visit' THEN vid END) users, MIN(day) since FROM ev WHERE 1=1${own}`),
          daily: await all(`SELECT day, SUM(type='visit') visits, COUNT(DISTINCT CASE WHEN type='visit' THEN vid END) users, SUM(type='dl') dls FROM ev WHERE day>=?${own} GROUP BY day ORDER BY day`, d30),
          regions: await all(`SELECT sido,unit,dong, COUNT(*) n, COUNT(DISTINCT vid) users FROM ev WHERE type='view' AND day>=?${own} GROUP BY sido,unit,dong ORDER BY n DESC LIMIT 20`, d30),
          downloads: await all(`SELECT extra kind, COUNT(*) n FROM ev WHERE type='dl' AND day>=?${own} GROUP BY extra ORDER BY n DESC`, d30),
          devices: await all(`SELECT dev, site, COUNT(*) n FROM ev WHERE type='visit' AND day>=?${own} GROUP BY dev, site`, d30),
          recent: await all(`SELECT t, vid, type, dev, site, sido, unit, dong, extra FROM ev WHERE 1=1${own} ORDER BY t DESC LIMIT 40`),
          last: await one('SELECT sido,unit,dong,t FROM last WHERE id=1'),
        });
      }
      return json({ error: 'not found' }, 404);
    } catch (e) {
      return json({ error: String(e) }, 500);
    }
  },
};
