export default async function handler(req, res) {
  // CORS 設置
  res.setHeader('Access-Control-Allow-Credentials', 'true');
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET,OPTIONS,PATCH,DELETE,POST,PUT');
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

    // 只允許特定的安全 URL
    const allowedHosts = [
      'openapi.twse.com.tw',
      'query1.finance.yahoo.com',
      'query2.finance.yahoo.com',
      'www.tpex.org.tw',
      'finnhub.io'
    ];

    // 只允許http(s)，且驗證過的urlObj要實際拿去fetch，不能驗證一個字串
    // 卻拿另一個去打——原本驗證urlObj.hostname後，fetch()卻用原始的url
    // (未解碼)，驗證跟實際請求的字串可能不一致，是一種parse confusion。
    let urlObj;
    try {
      urlObj = new URL(decodeURIComponent(url));
    } catch (e) {
      return res.status(400).json({ error: 'url 參數格式錯誤' });
    }
    if (urlObj.protocol !== 'http:' && urlObj.protocol !== 'https:') {
      return res.status(403).json({ error: '不允許的協定' });
    }

    if (!allowedHosts.includes(urlObj.hostname)) {
      return res.status(403).json({ error: '不允許的域名' });
    }

    // 轉發請求到目標 API。redirect:'error'：上游若回3xx導到白名單外的網域，
    // fetch預設會自動跟隨重導向、繞過上面的hostname檢查(SSRF的常見手法)，
    // 改成遇到重導向直接視為錯誤，不自動跟隨。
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
