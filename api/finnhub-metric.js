// Finnhub 美股估值指標 API 代理：FINNHUB_API_KEY 只存在 Vercel 環境變數，不進前端原始碼
// （原本index.html直接寫死金鑰在前端呼叫，等於公開金鑰，比照api/fugle-quote.js的做法包一層）
export default async function handler(req, res) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET,OPTIONS');
  res.setHeader('Content-Type', 'application/json; charset=utf-8');

  if (req.method === 'OPTIONS') {
    res.status(200).end();
    return;
  }

  const apiKey = process.env.FINNHUB_API_KEY;
  if (!apiKey) {
    return res.status(500).json({ error: 'FINNHUB_API_KEY 未設定' });
  }

  const { symbol } = req.query;
  if (!symbol || !/^[A-Za-z0-9.\-]{1,10}$/.test(symbol)) {
    return res.status(400).json({ error: '缺少或無效的 symbol 參數' });
  }

  try {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 8000);

    const response = await fetch(
      `https://finnhub.io/api/v1/stock/metric?symbol=${encodeURIComponent(symbol)}&metric=all&token=${apiKey}`,
      { signal: controller.signal }
    );
    clearTimeout(timeout);

    if (!response.ok) {
      return res.status(response.status).json({ error: `Finnhub API 返回 ${response.status}` });
    }

    const data = await response.json();
    res.status(200).json(data);
  } catch (error) {
    res.status(500).json({ error: 'Finnhub 請求失敗', message: error.message });
  }
}
