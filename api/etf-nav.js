// 台股ETF淨值/折溢價代理：TWSE MIS「ETF發行單位變動及淨值揭露專區」全市場單一檔案
// (mis.twse.com.tw/stock/data/all_etf.txt)，免API key、公開資料，但瀏覽器端直接打
// 會被CORS擋，用這支serverless function包一層轉發，跟同目錄fugle-quote.js同樣道理。
export default async function handler(req, res) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET,OPTIONS');
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.setHeader('Cache-Control', 'no-store'); // 預估淨值盤中約15秒更新一次，不快取

  if (req.method === 'OPTIONS') {
    res.status(200).end();
    return;
  }

  try {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 8000);

    const response = await fetch(
      'https://mis.twse.com.tw/stock/data/all_etf.txt',
      { headers: { 'User-Agent': 'Mozilla/5.0', 'Referer': 'https://mis.twse.com.tw/' }, signal: controller.signal }
    );
    clearTimeout(timeout);

    if (!response.ok) {
      return res.status(response.status).json({ error: `MIS ETF API 返回 ${response.status}` });
    }

    const data = await response.json();
    res.status(200).json(data);
  } catch (error) {
    res.status(500).json({ error: 'MIS ETF 淨值請求失敗', message: error.message });
  }
}
