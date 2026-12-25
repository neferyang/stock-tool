// Server-side only. Best-effort bounded per-instance rate limit and cache:
// no external cache service or new paid API; cross-instance limiting is NOT guaranteed.
const PAGES_ORIGIN = 'https://neferyang.github.io';
const TTL_MS = 5 * 60 * 1000;
const LIMIT = 20; // deliberately conservative; shared across symbols per warm instance
const WINDOW_MS = 60 * 1000;
const CACHE_MAX = 256;
const cache = new Map();
const pending = new Map();
let recent = [];

function prune(now) {
  recent = recent.filter(t => now-t < WINDOW_MS);
  for (const [k,v] of cache) if (v.expires <= now) cache.delete(k);
  while (cache.size >= CACHE_MAX) cache.delete(cache.keys().next().value);
}

export default async function handler(req,res) {
  res.setHeader('Content-Type','application/json; charset=utf-8');
  res.setHeader('Cache-Control','no-store');
  // Cross-origin browsers may read public metrics only from this project's Pages site.
  // This is CORS, not authentication; non-browser traffic still needs provider quota limits.
  res.setHeader('Vary','Origin');
  const origin = req.headers?.origin;
  const ownOrigin = req.headers?.host ? `https://${req.headers.host}` : null;
  const allowedOrigin = origin === PAGES_ORIGIN || (origin && origin === ownOrigin);
  if (origin && !allowedOrigin) return res.status(403).json({error:'不允許的來源'});
  if (allowedOrigin) {
    res.setHeader('Access-Control-Allow-Origin',origin);
    res.setHeader('Access-Control-Allow-Methods','GET, OPTIONS');
  }
  if (req.method === 'OPTIONS' && allowedOrigin) return res.status(204).end();
  if (req.method !== 'GET') {
    res.setHeader('Allow','GET, OPTIONS');
    return res.status(405).json({error:'僅支援 GET'});
  }
  const raw = req.query?.symbol;
  if (typeof raw !== 'string' || !/^[A-Za-z0-9.\-]{1,10}$/.test(raw)) {
    return res.status(400).json({error:'缺少或無效的 symbol 參數'});
  }
  const apiKey = process.env.FINNHUB_API_KEY;
  if (!apiKey) return res.status(503).json({error:'估值資料服務未設定'});
  const symbol = raw.toUpperCase(), now=Date.now();
  prune(now);
  const send = data => {
    res.setHeader('Cache-Control','public, max-age=60, s-maxage=300');
    return res.status(200).json(data);
  };
  const hit=cache.get(symbol);
  if (hit) return send(hit.data);

  let work=pending.get(symbol);
  if (!work) {
    if (recent.length>=LIMIT) {
      res.setHeader('Retry-After','60');
      return res.status(429).json({error:'查詢頻率已達限制，請稍後再試'});
    }
    recent.push(now);
    work=(async()=>{
      const controller = new AbortController();
      const timer=setTimeout(()=>controller.abort(),8000);
      try {
        const response=await fetch(`https://finnhub.io/api/v1/stock/metric?symbol=${encodeURIComponent(symbol)}&metric=all`,
          {signal:controller.signal,headers:{'X-Finnhub-Token':apiKey},redirect:'error'});
        if (!response.ok) return {status:response.status===429?429:502};
        const data=await response.json();
        if (!data || typeof data.metric!=='object' || data.metric===null) return {status:502};
        // Return only numeric public valuation metrics consumed by frontend.
        const metric={};
        for(const key of ['peTTM','pb','pbAnnual','roeTTM','epsTTM','currentDividendYieldTTM','dividendPerShareTTM']){
          if(Number.isFinite(data.metric[key])) metric[key]=data.metric[key];
        }
        if (!Object.keys(metric).length) return {status:502};
        const result={metric};prune(Date.now());
        cache.set(symbol,{data:result,expires:Date.now()+TTL_MS});
        return {status:200,data:result};
      }catch{
        return {status:502};
      }finally{
        clearTimeout(timer);pending.delete(symbol);
      }
    })();
    pending.set(symbol,work);
  }
  const result=await work;
  if(result.status===200)return send(result.data);
  if(result.status===429)res.setHeader('Retry-After','60');
  return res.status(result.status).json({error:'估值資料暫不可用，請稍後再試'});
}
