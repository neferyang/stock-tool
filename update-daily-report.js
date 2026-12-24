#!/usr/bin/env node
/**
 * 每日財金報告自動更新腳本
 * 執行時機：GitHub Actions 每日 UTC 22:00 (台北時間 06:00)
 * 數據來源：fetch-market-data.py 產出的 market-data.json
 */

const fs = require('fs');
const path = require('path');

const weekDayChars = ['日', '一', '二', '三', '四', '五', '六'];

function formatDate(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  const weekday = weekDayChars[date.getDay()];
  return `${year}年${month}月${day}日（星期${weekday}）`;
}

function getPreviousTradingDay(date) {
  const day = date.getDay();
  let offset;
  if (day === 0) offset = 2;       // 週日 → 週五
  else if (day === 1) offset = 3;  // 週一 → 週五
  else offset = 1;
  return new Date(date.getTime() - offset * 24 * 60 * 60 * 1000);
}

function loadMarketData() {
  const p = path.join(__dirname, 'market-data.json');
  if (!fs.existsSync(p)) {
    console.warn('⚠️ market-data.json 不存在，跳過市場數據更新');
    return null;
  }
  try {
    const raw = JSON.parse(fs.readFileSync(p, 'utf8'));
    console.log(`✅ 讀取 market-data.json (${raw.count} 個指數，更新於 ${raw.updatedAt})`);
    return raw.indices || {};
  } catch (e) {
    console.warn(`⚠️ 讀取 market-data.json 失敗: ${e.message}`);
    return null;
  }
}

function loadHotStocks() {
  const p = path.join(__dirname, 'market-data.json');
  if (!fs.existsSync(p)) return null;
  try {
    const raw = JSON.parse(fs.readFileSync(p, 'utf8'));
    return raw.hotStocks || null;
  } catch (e) {
    return null;
  }
}

function loadMarketOverviewRaw() {
  const p = path.join(__dirname, 'market-data.json');
  if (!fs.existsSync(p)) return null;
  try {
    const raw = JSON.parse(fs.readFileSync(p, 'utf8'));
    return raw.marketOverview || null;
  } catch (e) {
    return null;
  }
}

function loadMacroIndicators() {
  const p = path.join(__dirname, 'market-data.json');
  if (!fs.existsSync(p)) return null;
  try {
    const raw = JSON.parse(fs.readFileSync(p, 'utf8'));
    return raw.macroIndicators || null;
  } catch (e) {
    return null;
  }
}

function loadAnalysisData() {
  const p = path.join(__dirname, 'market-analysis.json');
  if (!fs.existsSync(p)) {
    console.warn('⚠️ market-analysis.json 不存在，跳過分析文字更新');
    return null;
  }
  try {
    const raw = JSON.parse(fs.readFileSync(p, 'utf8'));
    console.log(`✅ 讀取 market-analysis.json (${Object.keys(raw.markets || {}).length} 個市場)`);
    return raw.markets || {};
  } catch (e) {
    console.warn(`⚠️ 讀取 market-analysis.json 失敗: ${e.message}`);
    return null;
  }
}

function loadNewsHighlights() {
  const p = path.join(__dirname, 'news-highlights.json');
  if (!fs.existsSync(p)) {
    console.warn('⚠️ news-highlights.json 不存在，跳過新聞更新');
    return null;
  }
  try {
    const raw = JSON.parse(fs.readFileSync(p, 'utf8'));
    console.log(`✅ 讀取 news-highlights.json (${raw.news?.length || 0} 則新聞，${raw.observations?.length || 0} 個觀察)`);
    return raw;
  } catch (e) {
    console.warn(`⚠️ 讀取 news-highlights.json 失敗: ${e.message}`);
    return null;
  }
}

// 根據市場 name，從 market-data.json 的 indices 中找到對應資料
function findIndexData(indices, groupOrNameHints) {
  for (const [symbol, data] of Object.entries(indices)) {
    for (const hint of groupOrNameHints) {
      if (data.name.includes(hint) || (data.group && data.group === hint)) {
        return data;
      }
    }
  }
  return null;
}

function buildDisplayStr(data) {
  if (!data) return null;
  const { price, arrow, changePct, date } = data;
  const priceStr = price >= 1000 ? price.toLocaleString('en-US', {maximumFractionDigits: 0}) : price.toFixed(2);
  return `${priceStr}（${date}，${arrow}${Math.abs(changePct).toFixed(2)}%）`;
}

// 從既有 items 文字中解析出資料日期（格式如「道瓊：52,508（07/14，▲0.02%）」→ 07/14）
function extractExistingDate(items) {
  if (!items || !items.length) return null;
  const m = String(items[0]).match(/（(\d{2}\/\d{2})，/);
  return m ? m[1] : null;
}

// MM/DD 比較（同年度內足夠；跨年時 12/31 -> 01/01 會誤判為退步，
// 故僅在月份接近時才比較，跨年直接放行）
function isOlderThan(newDate, oldDate) {
  if (!newDate || !oldDate) return false;
  const [nm, nd] = newDate.split('/').map(Number);
  const [om, od] = oldDate.split('/').map(Number);
  if (Math.abs(nm - om) > 6) return false;  // 跨年，放行
  return (nm < om) || (nm === om && nd < od);
}

// 防資料退步：yfinance 的 Yahoo 資料源不穩定，同一筆資料時有時無
// （實測 ^DJI 的 07/14 收盤在 UTC 08:04 有值 52,508，但數小時後同一筆變成 NaN，
//   經 dropna 濾除後只會取到 07/13，導致早報上已正確的資料被較舊的覆蓋）
function shouldUpdate(market, newItems) {
  const newDate = extractExistingDate(newItems);
  const oldDate = extractExistingDate(market.items);
  if (isOlderThan(newDate, oldDate)) {
    console.log(`⏭️  ${market.name} 跳過：新資料(${newDate})比現有(${oldDate})舊，保留原值`);
    return false;
  }
  return true;
}

// 排行長條圖用的結構化數字列(跟items文字並存，不取代)：{name, price, changePct, arrow, date}
function toRow(label, d) {
  return d ? { name: label, price: d.price, changePct: d.changePct, arrow: d.arrow, date: d.date } : null;
}

function updateMarkets(markets, indices) {
  if (!markets || !Array.isArray(markets)) return;

  for (const market of markets) {
    const name = market.name || '';

    // 美國股市
    if (name.includes('美國') || name.includes('美股')) {
      const dji = findIndexData(indices, ['道瓊', 'DJI']);
      const sp = findIndexData(indices, ['S&P', 'GSPC']);
      const nasdaq = findIndexData(indices, ['那斯達克', 'IXIC']);
      const sox = findIndexData(indices, ['費城半導體', 'SOX']);
      const items = [];
      if (dji) items.push(`道瓊：${buildDisplayStr(dji)}`);
      if (sp) items.push(`S&P 500：${buildDisplayStr(sp)}`);
      if (nasdaq) items.push(`那斯達克：${buildDisplayStr(nasdaq)}`);
      if (sox) items.push(`費城半導體指數：${buildDisplayStr(sox)}`);
      if (items.length > 0 && shouldUpdate(market, items)) {
        market.items = items;
        market.rows = [toRow('道瓊', dji), toRow('標普500', sp), toRow('那斯達克', nasdaq), toRow('費半', sox)].filter(Boolean);
        console.log(`✅ 美國股市更新 (${items.length} 項)`);
      }
    }

    // 日本
    if (name.includes('日經') || name.includes('日本')) {
      const d = findIndexData(indices, ['日經', 'N225', 'JP']);
      if (d) {
        const items = [`日經225：${buildDisplayStr(d)}`];
        if (shouldUpdate(market, items)) { market.items = items; market.rows = [toRow('日經225', d)]; console.log('✅ 日經225 更新'); }
      }
    }

    // 南韓
    if (name.includes('韓') || name.includes('KOSPI')) {
      const d = findIndexData(indices, ['KOSPI', 'KR']);
      if (d) {
        const items = [`KOSPI：${buildDisplayStr(d)}`];
        if (shouldUpdate(market, items)) { market.items = items; market.rows = [toRow('KOSPI', d)]; console.log('✅ 南韓 KOSPI 更新'); }
      }
    }

    // 台灣
    if (name.includes('台灣') || name.includes('台股')) {
      const d = findIndexData(indices, ['台灣加權', 'TWII', 'TW']);
      if (d) {
        const items = [`台灣加權指數：${buildDisplayStr(d)}`];
        if (shouldUpdate(market, items)) { market.items = items; market.rows = [toRow('加權指數', d)]; console.log('✅ 台灣加權指數更新'); }
      }
    }

    // 匯率商品(黃金/美元指數/美元兌新台幣/布蘭特/WTI原油)：原本只有黃金，擴充進
    // 美元指數/匯率/原油，比照Grok版參考報告把這幾項放同一區塊。
    if (name.includes('黃金') || name.includes('商品') || name.includes('匯率')) {
      const gold = findIndexData(indices, ['黃金', 'GOLD', 'GC=F']);
      const dxy = findIndexData(indices, ['美元指數', 'DX-Y']);
      const twd = findIndexData(indices, ['新台幣', 'TWD']);
      const brent = findIndexData(indices, ['布蘭特', 'BZ=F']);
      const wti = findIndexData(indices, ['WTI', 'CL=F']);
      const items = [];
      if (gold) items.push(`黃金：${buildDisplayStr(gold)}`);
      if (dxy) items.push(`美元指數：${buildDisplayStr(dxy)}`);
      if (twd) items.push(`美元兌新台幣：${buildDisplayStr(twd)}`);
      if (brent) items.push(`布蘭特原油：${buildDisplayStr(brent)}`);
      if (wti) items.push(`WTI原油：${buildDisplayStr(wti)}`);
      if (items.length > 0 && shouldUpdate(market, items)) {
        market.items = items;
        market.rows = [toRow('黃金', gold), toRow('美元指數', dxy), toRow('美元兌新台幣', twd), toRow('布蘭特原油', brent), toRow('WTI原油', wti)].filter(Boolean);
        console.log(`✅ 匯率商品更新 (${items.length} 項)`);
      }
    }

    // 印度
    if (name.includes('印度') || name.includes('新興')) {
      const sensex = findIndexData(indices, ['SENSEX', 'IN']);
      const nifty = findIndexData(indices, ['NIFTY', 'NSEI']);
      const items = [];
      if (sensex) items.push(`SENSEX：${buildDisplayStr(sensex)}`);
      if (nifty) items.push(`NIFTY 50：${buildDisplayStr(nifty)}`);
      if (items.length > 0 && shouldUpdate(market, items)) {
        market.items = items;
        market.rows = [toRow('SENSEX', sensex), toRow('NIFTY 50', nifty)].filter(Boolean);
        console.log('✅ 印度市場更新');
      }
    }

    // 越南（正確 ticker 為 ^VNINDEX.VN，先前漏了開頭的 ^ 才誤判無資料）
    if (name.includes('越南') || name.includes('VN')) {
      const vnindex = findIndexData(indices, ['VN-Index', 'VN']);
      if (vnindex) {
        const items = [`VN-Index：${buildDisplayStr(vnindex)}`];
        if (shouldUpdate(market, items)) { market.items = items; market.rows = [toRow('VN-Index', vnindex)]; console.log('✅ 越南市場更新'); }
      }
    }
  }
}

// 大盤總覽：加權指數/櫃買指數沿用 indices 既有物件，三大法人、漲跌家數是
// market-data.json 另外一塊全市場統計（非個別指數），缺值保持 null 不補 0，
// 由 index.html 畫面自行顯示「資料暫缺」。
function buildMarketOverview(indices, overviewRaw, previous) {
  const prevOverview = previous || {};
  return {
    weighted: (indices && indices['^TWII']) || null,
    otc: (indices && indices['^TPEX']) || null,
    institutional: (overviewRaw && overviewRaw.institutional) || null,
    advanceDecline: (overviewRaw && overviewRaw.advanceDecline) || null,
    turnover: (overviewRaw && overviewRaw.turnover) || null,
    weightedHistory: (overviewRaw && overviewRaw.weightedHistory) || null,
    marginBalance: (overviewRaw && overviewRaw.marginBalance) || null,
    // 外資台指期未平倉：TAIFEX常態性查不到當天資料(非交易日/尚未公布)，
    // 抓不到時保留前一輪的有效值，不要直接變「資料暫缺」。
    futuresOi: (overviewRaw && overviewRaw.futuresOi) || prevOverview.futuresOi || null,
    otcMarket: (overviewRaw && overviewRaw.otcMarket) || null,
  };
}

async function main() {
  const reportPath = path.join(__dirname, 'daily-report.json');
  console.log('🚀 財金報告自動更新開始\n');

  if (!fs.existsSync(reportPath)) {
    console.error(`❌ 找不到 daily-report.json`);
    process.exit(1);
  }

  const reportData = JSON.parse(fs.readFileSync(reportPath, 'utf8'));

  // 版本號保持不變（自動執行不遞增，只在功能更新時手動改）
  // reportData.version = '2.0.0';  // 保留此行供手動編輯

  // 時間更新（台北時區）
  // 註：原本寫死 now.getTime() + 8h，只在 UTC 環境(GitHub runner)正確；
  //     本地(已是UTC+8)執行會變成 UTC+16 而算出隔天日期。改用時區轉換，任何環境皆正確。
  const now = new Date();
  const twhTime = new Date(now.toLocaleString('en-US', { timeZone: 'Asia/Taipei' }));
  reportData.lastUpdated = now.toISOString();
  reportData.updateSource = 'GitHub Actions (yfinance)';

  // 日期更新
  reportData.date = formatDate(twhTime);

  // 先載入市場數據
  const indices = loadMarketData();

  // basedOn：優先從美股實際交易日提取，否則用前一交易日估算
  let basedOnDate = null;
  const marketIndices = indices || {};
  const djiData = findIndexData(marketIndices, ['道瓊', 'DJI']);
  if (djiData && djiData.date) {
    // djiData.date只有月/日沒年份，跨年時(如1月查到去年12月)用當年年份會
    // 組出未來日期；組出來比現在晚超過1天就代表年份該減1。
    const [month, day] = djiData.date.split('/');
    let candidate = new Date(twhTime.getFullYear(), parseInt(month) - 1, parseInt(day));
    if (candidate.getTime() > twhTime.getTime() + 24 * 60 * 60 * 1000) {
      candidate = new Date(twhTime.getFullYear() - 1, parseInt(month) - 1, parseInt(day));
    }
    basedOnDate = candidate;
    console.log(`✅ 使用美股實際交易日: ${djiData.date}`);
  } else {
    // 無美股數據時，用估算
    basedOnDate = getPreviousTradingDay(twhTime);
    console.log(`⚠️ 使用估算交易日`);
  }
  const basedOnStr = formatDate(basedOnDate);
  reportData.basedOn = basedOnStr.substring(0, basedOnStr.indexOf('（')) + '（前一交易日）';

  // 版本歷史
  if (!reportData.versionHistory) reportData.versionHistory = [];
  reportData.versionHistory.unshift({
    version: reportData.version,
    date: twhTime.toLocaleString('zh-TW'),
    status: '自動更新 - yfinance 市場數據'
  });

  console.log(`📝 版本: v${reportData.version}`);
  console.log(`📅 日期: ${reportData.date}`);
  console.log(`📅 basedOn: ${reportData.basedOn}\n`);

  // 更新市場數據（indices 已在前面加載）
  if (indices && Object.keys(indices).length > 0) {
    updateMarkets(reportData.markets, indices);
  } else {
    console.warn('⚠️ 無市場數據，僅更新版本和日期');
  }

  // 大盤總覽（加權/櫃買/三大法人/漲跌家數）
  const overviewRaw = loadMarketOverviewRaw();
  const prevOverview = reportData.marketOverview;
  reportData.marketOverview = buildMarketOverview(indices, overviewRaw, prevOverview);

  // 經濟指標底稿：人工維護的Google Doc，讀取失敗(憑證/分享權限/API未啟用)
  // 保留前一輪的有效值，不要整個消失。
  const macroRaw = loadMacroIndicators();
  const mergedMacro = macroRaw || reportData.macroIndicators || null;
  // notes是私人工作底稿原文，fetch-market-data.py已經不再產生這個欄位，但舊版
  // daily-report.json裡可能還留著(改版前commit的)，上面的fallback邏輯會把舊
  // 物件原封不動帶下去，notes就會一直跟著複製到下一輪、永遠除不掉。這裡明確
  // 剔除，不管notes是從新資料還是沿用的舊物件來的。
  if (mergedMacro && Object.prototype.hasOwnProperty.call(mergedMacro, 'notes')) {
    delete mergedMacro.notes;
  }
  reportData.macroIndicators = mergedMacro;
  console.log(`✅ 經濟指標底稿: ${reportData.macroIndicators ? (reportData.macroIndicators.structured||[]).length + '筆結構化資料' : '無資料'}`);
  console.log(`✅ 大盤總覽已更新：加權${reportData.marketOverview.weighted?'✓':'✗'} 櫃買${reportData.marketOverview.otc?'✓':'✗'} 三大法人${reportData.marketOverview.institutional?'✓':'✗'} 漲跌家數${reportData.marketOverview.advanceDecline?'✓':'✗'}`);

  // 台股焦點個股（Fugle 即時報價，沒資料就保留原值不覆蓋）
  const hotStocks = loadHotStocks();
  if (hotStocks && hotStocks.length > 0) {
    reportData.hotStocks = hotStocks;
    console.log(`✅ 台股焦點個股已更新 (${hotStocks.length} 檔)`);
  }

  // 載入分析文字並更新 analysis 欄位
  const analysisMap = loadAnalysisData();
  if (analysisMap && reportData.markets) {
    const groupKeyMap = {
      '美國': 'US', '美股': 'US',
      '日經': 'JP', '日本': 'JP',
      '韓': 'KR', 'KOSPI': 'KR',
      '台灣': 'TW', '台股': 'TW',
      '黃金': 'GOLD', '商品': 'GOLD',
      '印度': 'IN',
      '越南': 'VN', '東南亞': 'VN',
    };
    for (const market of reportData.markets) {
      const name = market.name || '';
      let groupKey = null;
      for (const [keyword, key] of Object.entries(groupKeyMap)) {
        if (name.includes(keyword)) { groupKey = key; break; }
      }
      if (groupKey && analysisMap[groupKey]?.analysis) {
        market.analysis = analysisMap[groupKey].analysis;
        console.log(`✅ ${name} 分析文字已更新`);
      }
    }
  }

  // 載入新聞和重點並更新
  const newsData = loadNewsHighlights();
  if (newsData) {
    if (newsData.news && newsData.news.length > 0) {
      reportData.news = newsData.news;
      console.log(`✅ 新聞已更新 (${newsData.news.length} 則)`);
    }
    if (newsData.observations && newsData.observations.length > 0) {
      reportData.observations = newsData.observations;
      console.log(`✅ 今日觀察已更新 (${newsData.observations.length} 個)`);
    }
    if (newsData.keyObservations && newsData.keyObservations.length > 0) {
      reportData.keyObservations = newsData.keyObservations;
      console.log(`✅ 每日重點已更新 (${newsData.keyObservations.length} 項)`);
    }
  }

  reportData.updateSource = 'GitHub Actions (yfinance + Claude + News)';

  // 儲存
  fs.writeFileSync(reportPath, JSON.stringify(reportData, null, 2), 'utf8');
  console.log(`\n✅ 完成：v${reportData.version} 已儲存`);
}

main().catch(e => {
  console.error('❌ 更新失敗:', e.message);
  process.exit(1);
});
