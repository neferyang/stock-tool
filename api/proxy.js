export default async function handler(req, res) {
  // CORS 設置
  res.setHeader('Access-Control-Allow-Credentials', 'true');
  res.setHeader('Access-Control-Allow-Origin', '*');
  // 這支代理只實作GET(+OPTIONS preflight)，不要對外宣稱支援PATCH/DELETE/POST/
  // PUT——宣稱了也用不到，純粹擴大不必要的攻擊面認知。
  res.setHeader('Access-Control-Allow-Methods', 'GET,OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'X-CSRF-Token, X-Requested-With, Accept, Accept-Version, Content-Length, Content-MD5, Content-Type, Date, X-Api-Version');

  if (req.method === 'OPTIONS') {
    res.status(200).end();
    return;
  }

  try {
    const { url } = req.query;

    if (!url) {
      return res.status(400).json({ error: '缺少 url 參數' });
    }

    // 只允許特定的安全 URL。www.tpex.org.tw/finnhub.io已經不再透過這支代理呼叫
    // (tpexFetch改走FinMind、finnhub改走專屬的/api/finnhub-metric)，從白名單
    // 移除，不留不必要的允許host。
    // 每個host額外限制path前綴，不是host允許了路徑就隨便打——照目前前端實際
    // 使用的端點清單列出，避免同網域下其他非預期路徑也能被當開放代理使用。
    const allowedPaths = {
      'openapi.twse.com.tw': [/^\/v1\//],
      'query1.finance.yahoo.com': [/^\/v8\/finance\/chart\//, /^\/v10\/finance\/quoteSummary\//],
      'query2.finance.yahoo.com': [/^\/v8\/finance\/chart\//, /^\/v10\/finance\/quoteSummary\//],
    };

    // 驗證跟實際fetch要用同一個urlObj，不能驗證解碼後的字串卻拿原始字串去打
    let urlObj;
    try {
      urlObj = new URL(decodeURIComponent(url));
    } catch (e) {
      return res.status(400).json({ error: 'url 參數格式錯誤' });
    }
    // 只允許https：白名單host都是用https提供服務，不需要相容http，少一個協定
    // 就少一種可能被降級攻擊(MITM)的途徑。
    if (urlObj.protocol !== 'https:') {
      return res.status(403).json({ error: '不允許的協定' });
    }

    const pathRules = allowedPaths[urlObj.hostname];
    if (!pathRules) {
      return res.status(403).json({ error: '不允許的域名' });
    }
    if (!pathRules.some(re => re.test(urlObj.pathname))) {
      return res.status(403).json({ error: '不允許的路徑' });
    }

    // redirect:'error'：避免上游3xx重導向到白名單外網域繞過hostname檢查(SSRF)
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 30000);

    const response = await fetch(urlObj.href, {
      method: 'GET',
      headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept': 'application/json',
      },
      redirect: 'error',
      signal: controller.signal
    });

    clearTimeout(timeout);

    if (!response.ok) {
      return res.status(response.status).json({
        error: `上游 API 返回 ${response.status}`,
        url: url
      });
    }

    const data = await response.json();

    res.setHeader('Content-Type', 'application/json');
    res.status(200).json(data);

  } catch (error) {
    console.error('代理錯誤:', error);
    res.status(500).json({
      error: '代理請求失敗',
      message: error.message
    });
  }
}
