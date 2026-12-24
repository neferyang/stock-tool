#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
財金報告市場指數抓取腳本
使用 yfinance 獲取全球主要市場指數
"""

import yfinance as yf
import requests
import json
import os
from datetime import datetime, timedelta
import pytz
import sys
import time
import re

if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

FUGLE_API_KEY = os.environ.get('FUGLE_API_KEY', '')

# 財金報告的台股焦點個股：挑幾檔市值權值股，讓報告不是只有大盤指數
HOT_STOCKS = [
    ('2330', '台積電'),
    ('2317', '鴻海'),
    ('2454', '聯發科'),
    ('2308', '台達電'),
    ('2382', '廣達'),
    ('2881', '富邦金'),
]

# 需要抓取的市場指數
# tz: 各交易所本地時區（用於正確顯示交易日期）
# 註：台股改用 TWSE 官方 API（見 fetch_taiex），因 yfinance 的 ^TWII 資料常缺交易日
#     越南 VN-Index 改用 fetch_vnindex()：正確 ticker 為 ^VNINDEX.VN（先前漏了開頭的
#     ^ 才誤判無資料），但此 ticker 在 yfinance 只有單筆快照、無日線歷史，
#     history() 抓不到，需改用 fast_info 的 lastPrice/previousClose
INDICES = {
    '^DJI':    {'name': '道瓊',          'group': 'US',   'tz': 'America/New_York'},
    '^GSPC':   {'name': 'S&P 500',       'group': 'US',   'tz': 'America/New_York'},
    '^IXIC':   {'name': '那斯達克',       'group': 'US',   'tz': 'America/New_York'},
    '^SOX':    {'name': '費城半導體指數',  'group': 'US',   'tz': 'America/New_York'},
    '^N225':   {'name': '日經225',        'group': 'JP',   'tz': 'Asia/Tokyo'},
    '^KS11':   {'name': 'KOSPI',         'group': 'KR',   'tz': 'Asia/Seoul'},
    '^BSESN':  {'name': 'SENSEX',        'group': 'IN',   'tz': 'Asia/Kolkata'},
    '^NSEI':   {'name': 'NIFTY 50',      'group': 'IN',   'tz': 'Asia/Kolkata'},
    'GC=F':    {'name': '黃金',          'group': 'GOLD', 'tz': 'America/New_York'},
    'DX-Y.NYB':{'name': '美元指數',      'group': 'FX',   'tz': 'America/New_York'},
    'TWD=X':   {'name': '美元兌新台幣',   'group': 'FX',   'tz': 'America/New_York'},
    'BZ=F':    {'name': '布蘭特原油',     'group': 'FX',   'tz': 'America/New_York'},
    'CL=F':    {'name': 'WTI原油',       'group': 'FX',   'tz': 'America/New_York'},
}

# 各市場收盤時間（當地時區，含30分鐘緩衝讓yfinance資料落地）。
# 用於判斷 yfinance 回傳「今天」那根K棒是否為完整收盤價：早報一天跑多次，
# 若執行當下該市場還在盤中，yfinance的當日K棒是即時跳動價、非收盤價，
# 若不過濾會把盤中報價誤植為「收盤數字」寫進早報，導致同一天內每次早報數字
# 都不同、且跟使用者當下看到的即時報價對不上（美股/黃金收盤後才抓，天然不受影響）。
MARKET_CLOSE = {
    '^N225':  (15, 30),
    '^KS11':  (16, 0),
    '^BSESN': (16, 0),
    '^NSEI':  (16, 0),
}


def fugle_quote(symbol):
    """Fugle 富果即時報價，沒設 FUGLE_API_KEY 或請求失敗回 None，呼叫端自行 fallback。"""
    if not FUGLE_API_KEY:
        return None
    try:
        r = requests.get(
            f'https://api.fugle.tw/marketdata/v1.0/stock/intraday/quote/{symbol}',
            headers={'X-API-KEY': FUGLE_API_KEY}, timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f'[WARN] Fugle quote {symbol}: {e}')
        return None


def fetch_taiex_fugle():
    """
    台灣加權指數優先用 Fugle 即時指數（symbol: IX0001）。
    TWSE 官方 FMTQIK 是收盤後才更新的日線資料，Fugle 盤中就能拿到當下指數，
    報告數字更貼近當下盤勢。失敗（無 Key／額度用盡／查無資料）就回 None，
    呼叫端 fallback 回 fetch_taiex() 的 TWSE 官方資料，不影響既有穩定度。
    """
    q = fugle_quote('IX0001')
    if not q or 'closePrice' not in q:
        return None
    close = q['closePrice']
    change = q.get('change', 0)
    change_pct = q.get('changePercent', 0)
    arrow = '▲' if change >= 0 else '▼'
    date = q.get('date', '')  # Fugle格式 "2026-10-13"
    date_str = f'{date[5:7]}/{date[8:10]}' if len(date) == 10 else ''

    result = {
        'name': '台灣加權指數',
        'group': 'TW',
        'price': round(close, 2),
        'change': round(change, 2),
        'changePct': round(change_pct, 2),
        'arrow': arrow,
        'date': date_str,
        'displayStr': f'{close:,.0f}（{date_str}，{arrow}{abs(change_pct):.2f}%）'
    }
    print(f'[OK] 台灣加權指數: {close:,.0f} ({arrow}{abs(change_pct):.2f}%) [Fugle即時]')
    return result


def fetch_hot_stocks():
    """
    財金報告的台股焦點個股：用 Fugle 即時報價抓 HOT_STOCKS 清單裡的幾檔權值股，
    讓報告不是只有大盤指數。沒設 FUGLE_API_KEY 直接回空陣列，
    update-daily-report.js 沒資料就不渲染這個區塊，不影響報告其他部分。
    """
    if not FUGLE_API_KEY:
        return []
    results = []
    for code, name in HOT_STOCKS:
        q = fugle_quote(code)
        if not q or 'lastPrice' not in q:
            print(f'[WARN] 焦點個股 {name}({code}): 無資料')
            continue
        price = q['lastPrice']
        change = q.get('change', 0)
        change_pct = q.get('changePercent', 0)
        arrow = '▲' if change > 0 else ('▼' if change < 0 else '-')
        results.append({
            'code': code,
            'name': name,
            'price': price,
            'change': change,
            'changePct': change_pct,
            'arrow': arrow,
        })
        print(f'[OK] {name}({code}): {price} ({arrow}{abs(change_pct):.2f}%)')
    return results


def fetch_taiex():
    """
    台股加權指數改用 TWSE 官方 API（FMTQIK）
    原因：yfinance 的 ^TWII 會缺漏交易日（實測 2026/07/14 台股有交易且大跌642點，
          但 yfinance 完全沒有該筆資料，導致早報顯示過期且方向相反的數據）
    """
    # TWSE 偶發回傳空內容(非JSON)，r.json()會拋ValueError；比照auto-expand-stocks.py的
    # fetch_json()，加3次重試(5s/10s/15s遞增)，避免單次空回應就整個放棄、白丟這次台股數字
    # （update-daily-report.js找不到新資料時會保留舊值，不會顯示壞掉的數字，但數字就沒更新到）。
    rows = None
    last_err = None
    for attempt in range(3):
        try:
            r = requests.get('https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK',
                             headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
            r.raise_for_status()
            rows = r.json()
            break
        except (requests.exceptions.RequestException, ValueError) as e:
            last_err = e
            if attempt < 2:
                time.sleep(5 * (attempt + 1))

    try:
        if rows is None:
            raise last_err
        if not rows:
            print('[WARN] 台灣加權指數: TWSE API 無數據')
            return None

        latest = rows[-1]
        close = float(latest['TAIEX'].replace(',', ''))
        change = float(latest['Change'].replace(',', ''))
        prev_close = close - change
        change_pct = (change / prev_close * 100) if prev_close else 0
        arrow = '▲' if change >= 0 else '▼'

        # 民國年日期 1150714 -> 07/14
        roc = latest['Date']
        date_str = f'{roc[3:5]}/{roc[5:7]}'

        result = {
            'name': '台灣加權指數',
            'group': 'TW',
            'price': round(close, 2),
            'change': round(change, 2),
            'changePct': round(change_pct, 2),
            'arrow': arrow,
            'date': date_str,
            'displayStr': f'{close:,.0f}（{date_str}，{arrow}{abs(change_pct):.2f}%）'
        }
        print(f'[OK] 台灣加權指數: {close:,.0f} ({arrow}{abs(change_pct):.2f}%) [TWSE官方]')
        return result

    except Exception as e:
        print(f'[WARN] 台灣加權指數 (TWSE API): {e}')
        return None

def fetch_fmtqik_extended_rows(min_days=20):
    """
    FMTQIK跨月份補足歷史：openapi.twse.com.tw的v1版本只回傳「當月至今」資料，
    月初時可能只有幾筆，不夠湊滿20-30個交易日(已實測：12/16當天只回傳12筆，
    從12/1開始)。改用舊版exchangeReport端點(同欄位，支援date參數指定月份)，
    從本月往前抓到湊滿min_days筆為止(最多再往前抓2個月，避免無限迴圈)。
    """
    all_rows = {}
    today = datetime.now()
    for months_back in range(3):
        target = today.replace(day=1) - timedelta(days=months_back * 28)
        date_str = target.strftime('%Y%m%d')
        try:
            r = requests.get('https://www.twse.com.tw/exchangeReport/FMTQIK',
                             params={'response': 'json', 'date': date_str},
                             headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
            r.raise_for_status()
            payload = r.json()
            fields = payload.get('fields', [])
            for row in payload.get('data', []):
                d = dict(zip(fields, row))
                if d.get('日期'):
                    all_rows[d['日期']] = d
        except Exception as e:
            print(f'[WARN] fetch_fmtqik_extended_rows({date_str}): {e}')
        if len(all_rows) >= min_days:
            break
    sorted_dates = sorted(all_rows.keys())
    return [all_rows[d] for d in sorted_dates]


def fetch_market_turnover():
    """
    上市大盤成交金額(含近20日均量比較、近30日趨勢)：改用fetch_fmtqik_extended_rows
    跨月份補齊資料，不會因為月初資料不夠而只顯示當月至今的幾天。
    """
    try:
        rows = fetch_fmtqik_extended_rows(min_days=30)
        if not rows:
            print('[WARN] 上市成交金額: TWSE API 無數據')
            return None

        print(f'[DEBUG] 上市成交金額 原始資料第一列: {rows[0]}')

        def to_value(row):
            raw = row.get('成交金額')
            if raw is None:
                return None
            return float(str(raw).replace(',', ''))

        latest_value = to_value(rows[-1])
        if latest_value is None:
            print('[WARN] 上市成交金額: 欄位解析失敗，請依上面 DEBUG 原始資料修正 key 名稱')
            return None

        window = rows[-20:]
        values = [v for v in (to_value(r) for r in window) if v is not None]
        avg20 = sum(values) / len(values) if values else None
        vs_avg_pct = ((latest_value - avg20) / avg20 * 100) if avg20 else None

        # 近30個交易日歷史(圖表用)：西元日期格式(民國年轉換)，如「115/12/16」->「12/16」
        def to_date_str(row):
            d = row.get('日期', '')
            parts = d.split('/')
            return f'{parts[1]}/{parts[2]}' if len(parts) == 3 else d
        history = []
        for row in rows[-30:]:
            v = to_value(row)
            if v is not None:
                history.append({'date': to_date_str(row), 'value': round(v / 1e8, 2)})

        result = {
            'value': round(latest_value / 1e8, 2),  # 轉成億元
            'avg20': round(avg20 / 1e8, 2) if avg20 is not None else None,
            'vsAvgPct': round(vs_avg_pct, 1) if vs_avg_pct is not None else None,
            'unit': '億元',
            'history': history,
        }
        print(f'[OK] 上市成交金額: {result["value"]}億元 (20日均量{result["avg20"]}億元, 較均量{result["vsAvgPct"]}%, 歷史{len(history)}筆)')
        return result
    except Exception as e:
        print(f'[WARN] 上市成交金額: {e}')
        return None


def fetch_weighted_index_history():
    """
    加權指數近20-30日趨勢(圖表用)：重用fetch_fmtqik_extended_rows同一批資料，
    不用再多打一次API。
    """
    try:
        rows = fetch_fmtqik_extended_rows(min_days=30)
        if not rows:
            return None

        def to_date_str(row):
            d = row.get('日期', '')
            parts = d.split('/')
            return f'{parts[1]}/{parts[2]}' if len(parts) == 3 else d

        history = []
        for row in rows[-30:]:
            raw = row.get('發行量加權股價指數')
            if raw is None:
                continue
            try:
                history.append({'date': to_date_str(row), 'value': round(float(str(raw).replace(',', '')), 2)})
            except ValueError:
                continue
        if not history:
            print('[WARN] 加權指數歷史: 欄位解析失敗(預期欄位「發行量加權股價指數」)')
            return None
        print(f'[OK] 加權指數歷史: {len(history)}筆')
        return history
    except Exception as e:
        print(f'[WARN] 加權指數歷史: {e}')
        return None


def fetch_tpex_index():
    """
    櫃買指數：優先用 Fugle 即時指數（symbol: IX0043），比照 fetch_taiex_fugle() 寫法。
    沒有官方 TWSE/TPEX 等效 FMTQIK 的簡單 fallback（TPEX openapi 的指數資料集路徑
    未經驗證），Fugle 失敗就直接回 None，不影響報告其他部分。
    """
    q = fugle_quote('IX0043')
    if not q or 'closePrice' not in q:
        print('[WARN] 櫃買指數: Fugle 無資料（symbol IX0043 待驗證）')
        return None
    close = q['closePrice']
    change = q.get('change', 0)
    change_pct = q.get('changePercent', 0)
    arrow = '▲' if change >= 0 else '▼'
    date = q.get('date', '')
    date_str = f'{date[5:7]}/{date[8:10]}' if len(date) == 10 else ''

    result = {
        'name': '櫃買指數',
        'group': 'TW',
        'price': round(close, 2),
        'change': round(change, 2),
        'changePct': round(change_pct, 2),
        'arrow': arrow,
        'date': date_str,
        'displayStr': f'{close:,.2f}（{date_str}，{arrow}{abs(change_pct):.2f}%）'
    }
    print(f'[OK] 櫃買指數: {close:,.2f} ({arrow}{abs(change_pct):.2f}%) [Fugle即時]')
    return result


def fetch_futures_oi():
    """
    外資台指期(臺股期貨)未平倉：改用官方OpenAPI為主，資料日期落後時改查官網指定
    日期報表。前一版誤判「限流回傳空殼頁」，實測後發現其實是查到非交易日(查無
    資料頁，非錯誤)或CSV欄位用錯(抓到成交口數不是未平倉口數)，不是真的被擋。
    - OpenAPI(MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate)：
      ContractCode=='臺股期貨'、Item=='外資及陸資'，取OpenInterest(Long/Short/Net)，
      不是成交口數欄位；但這組API資料常落後一天。
    - 官網備援(?queryDate=YYYY/MM/DD查指定日期)：臺股期貨跨三列(自營商/投信/外資)，
      外資那列本身沒有商品名(rowspan續接)；非交易日是HTTP 200+「查無資料」，要跟
      解析失敗分開判斷，不要誤判成錯誤。
    兩路都拿不到當天資料時回傳None，交給上層保留前一輪有效值。
    """
    tz = pytz.timezone('Asia/Taipei')
    now_local = datetime.now(pytz.UTC).astimezone(tz)
    today_str = now_local.strftime('%Y%m%d')

    def fetch_openapi():
        try:
            r = requests.get('https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate',
                             headers={'User-Agent': 'Mozilla/5.0'}, timeout=20)
            r.raise_for_status()
            data = r.json()
            matched = [row for row in data if row.get('ContractCode') == '臺股期貨' and row.get('Item') == '外資及陸資']
            if not matched:
                return None, f'OpenAPI: 找不到「臺股期貨」+「外資及陸資」資料，共{len(data)}筆'
            latest = max(matched, key=lambda row: str(row.get('Date', '')))
            date_raw = str(latest.get('Date', '')).replace('/', '').replace('-', '')
            long_oi = int(str(latest.get('OpenInterest(Long)', '')).replace(',', ''))
            short_oi = int(str(latest.get('OpenInterest(Short)', '')).replace(',', ''))
            net_raw = latest.get('OpenInterest(Net)')
            net_oi = int(str(net_raw).replace(',', '')) if net_raw not in (None, '') else long_oi - short_oi
            return {'longOi': long_oi, 'shortOi': short_oi, 'netOi': net_oi, 'date': date_raw}, None
        except Exception as e:
            return None, f'OpenAPI: {e}'

    def fetch_website(query_date_str):
        try:
            r = requests.get('https://www.taifex.com.tw/cht/3/futContractsDate',
                             params={'queryDate': query_date_str},
                             headers={'User-Agent': 'Mozilla/5.0'}, timeout=20)
            final_url = r.url
            if r.status_code != 200:
                return None, f'官網: HTTP {r.status_code}, url={final_url}'
            html = r.text
            if '查無資料' in html:
                return None, f'官網: 查無資料(非交易日或尚未公布)，queryDate={query_date_str}, url={final_url}'

            rows_html = re.findall(r'<tr[^>]*>(.*?)</tr>', html, re.S)
            current_product = None
            target_cells = None
            for row_html in rows_html:
                cells = [re.sub(r'<[^>]+>', '', c).strip() for c in re.findall(r'<td[^>]*>(.*?)</td>', row_html, re.S)]
                if len(cells) >= 15:
                    current_product, identity, data = cells[1], cells[2], cells[3:15]
                elif len(cells) >= 13:
                    identity, data = cells[0], cells[1:13]
                else:
                    continue
                if current_product == '臺股期貨' and '外資' in identity:
                    target_cells = data
                    break
            if target_cells is None:
                title_m = re.search(r'<title>(.*?)</title>', html, re.S)
                title = title_m.group(1).strip() if title_m else '(無title)'
                return None, f'官網: 解析失敗，共{len(rows_html)}個<tr>，title={title}, url={final_url}'

            def to_int(s):
                s = s.replace(',', '')
                return int(s) if s.lstrip('-').isdigit() else None
            long_oi = to_int(target_cells[6])
            short_oi = to_int(target_cells[8])
            if long_oi is None or short_oi is None:
                return None, f'官網: 數值解析失敗，原始列={target_cells}'
            net_oi = long_oi - short_oi
            return {'longOi': long_oi, 'shortOi': short_oi, 'netOi': net_oi,
                    'date': query_date_str.replace('/', '')}, None
        except Exception as e:
            return None, f'官網: {e}'

    api_result, api_err = fetch_openapi()
    if api_result and api_result['date'] == today_str:
        print(f'[OK] 外資台指期未平倉(OpenAPI): 多單{api_result["longOi"]} 空單{api_result["shortOi"]} '
              f'淨{"多" if api_result["netOi"]>=0 else "空"}{abs(api_result["netOi"])}（{api_result["date"]}）')
        return api_result

    # OpenAPI無資料或日期落後，查官網當天指定日期報表看是否已公布
    web_result, web_err = fetch_website(now_local.strftime('%Y/%m/%d'))
    if web_result:
        print(f'[OK] 外資台指期未平倉(官網{web_result["date"]}): 多單{web_result["longOi"]} 空單{web_result["shortOi"]} '
              f'淨{"多" if web_result["netOi"]>=0 else "空"}{abs(web_result["netOi"])}')
        return web_result

    if api_result:
        print(f'[WARN] 外資台指期未平倉: 官網查{today_str}失敗（{web_err}），改用OpenAPI落後資料')
        print(f'[OK] 外資台指期未平倉(OpenAPI落後資料{api_result["date"]}): 多單{api_result["longOi"]} 空單{api_result["shortOi"]} '
              f'淨{"多" if api_result["netOi"]>=0 else "空"}{abs(api_result["netOi"])}')
        return api_result

    print(f'[WARN] 外資台指期未平倉: 兩路皆失敗。OpenAPI: {api_err}；官網: {web_err}')
    return None


def fetch_otc_market_history():
    """
    櫃買指數歷史+上櫃成交金額：改用tradingIndexRpk端點(較完整口徑，含鉅額/權證/ETF等，
    跟早報數字對得上；tradingIndex只有上櫃股票口徑，數字較小，兩者不要混用)。
    一次回傳整月資料(不用逐日查60次)，date參數是西元年/月/日(不是民國年)，
    給該月任一天即可回傳整月交易日資料，往前抓4個月合併去重即可湊滿近60個交易日。
    2026/12/17實測確認：
    - stat欄位是小寫'ok'
    - tables[0]['fields'] 含「日期」「櫃買指數」「金額（仟元）」
    - 金額單位是仟元含逗號字串，指數/漲跌可能是數值或字串，兩種都要能解析
    """
    tz = pytz.timezone('Asia/Taipei')
    now_local = datetime.now(pytz.UTC).astimezone(tz)
    rows_by_date = {}
    last_err = None
    last_debug = None

    year, month = now_local.year, now_local.month
    for month_back in range(4):
        m = month - month_back
        y = year
        while m <= 0:
            m += 12
            y -= 1
        date_str = f'{y}/{m:02d}/01'
        try:
            r = requests.get('https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingIndexRpk',
                             params={'date': date_str, 'response': 'json'},
                             headers={'User-Agent': 'Mozilla/5.0'}, timeout=20)
            r.raise_for_status()
            j = r.json()
            if str(j.get('stat', '')).lower() != 'ok':
                last_debug = f'date={date_str} stat={j.get("stat")} keys={list(j.keys())}'
                continue
            tables = j.get('tables') or []
            if not tables:
                last_debug = f'date={date_str} stat=ok但無tables'
                continue

            fields = tables[0].get('fields', [])
            # 實測欄位名稱是「日 期」(中間有空格)，不是「日期」，比對時先去除所有空白
            date_idx = next((i for i, f in enumerate(fields) if '日' in f.replace(' ', '') and '期' in f.replace(' ', '')), None)
            amt_idx = next((i for i, f in enumerate(fields) if '金額' in f), None)
            idx_idx = next((i for i, f in enumerate(fields) if '櫃買指數' in f), None)
            if date_idx is None or amt_idx is None or idx_idx is None:
                last_debug = f'date={date_str} stat=ok 欄位缺漏，fields={fields}'
                continue

            for row in tables[0].get('data', []):
                try:
                    roc_y, roc_m, roc_d = str(row[date_idx]).split('/')
                    iso_date = f'{int(roc_y) + 1911:04d}{int(roc_m):02d}{int(roc_d):02d}'
                    amt_val = float(str(row[amt_idx]).replace(',', ''))
                    idx_val = float(str(row[idx_idx]).replace(',', ''))
                except (ValueError, IndexError):
                    continue
                rows_by_date[iso_date] = {'date': iso_date, 'index': idx_val, 'turnover': amt_val}
        except (requests.exceptions.RequestException, ValueError) as e:
            last_err = e
            last_debug = f'date={date_str} exception={e}'

    if not rows_by_date:
        print(f'[WARN] 櫃買指數歷史/成交金額: {last_debug}' + (f'（{last_err}）' if last_err else ''))
        return None

    all_rows = sorted(rows_by_date.values(), key=lambda r: r['date'])
    rows = all_rows[-30:]
    avg_rows = all_rows[-20:]
    history = [{'date': r['date'], 'value': r['index']} for r in rows]
    latest = rows[-1]
    avg = sum(r['turnover'] for r in avg_rows) / len(avg_rows)
    vs_avg_pct = round((latest['turnover'] - avg) / avg * 100, 1) if avg else None
    result = {
        'history': history,
        'turnover': {
            'value': round(latest['turnover'] / 100000, 2),
            'avg20': round(avg / 100000, 2),
            'vsAvgPct': vs_avg_pct,
            'unit': '億元',
            'history': [{'date': r['date'], 'value': round(r['turnover'] / 100000, 2)} for r in rows],
        },
    }
    print(f'[OK] 櫃買指數歷史/成交金額: 歷史{len(history)}筆，今日成交金額{result["turnover"]["value"]}億元')
    return result


def fetch_macro_indicators():
    """
    經濟指標工作底稿：另一個協作AI(X管家/CGPT)每個平日清晨05:00台北時間手動維護
    的Google Doc(固定文件ID)，透過Google Docs API(service account唯讀權限，憑證
    存在GOOGLE_DOCS_CREDENTIALS這個GitHub Secret)讀取，供財金報告寫總經評論時
    交叉核對數字/來源/發布日用。這份底稿是人工彙整，不是官方統計API，讀取失敗
    (憑證未設定/文件未分享給該service account/API未啟用)要優雅降級回傳None，
    不影響其他資料抓取。
    已請對方把每個指標改成固定格式：指標名稱｜數值｜資料期別｜公布日｜
    官方來源連結｜新聞交叉核對連結(選填)，用全形｜分隔，一行一指標；沒有照這個
    格式的段落(例如查核缺口備註)保留成原始文字(notes)，不勉強拆欄位硬解析。
    """
    doc_id = '132QtI5HSudqwOFpCSWpyQxnBHKZSYbaTHgSRdCxB3IQ'
    creds_json = os.environ.get('GOOGLE_DOCS_CREDENTIALS', '')
    if not creds_json:
        print('[WARN] 經濟指標底稿: 未設定GOOGLE_DOCS_CREDENTIALS，略過')
        return None

    try:
        from google.oauth2 import service_account
        from google.auth.transport.requests import Request as GoogleAuthRequest

        info = json.loads(creds_json)
        creds = service_account.Credentials.from_service_account_info(
            info, scopes=['https://www.googleapis.com/auth/documents.readonly'])
        creds.refresh(GoogleAuthRequest())

        r = requests.get(f'https://docs.googleapis.com/v1/documents/{doc_id}',
                         headers={'Authorization': f'Bearer {creds.token}'}, timeout=20)
        r.raise_for_status()
        doc = r.json()
    except Exception as e:
        print(f'[WARN] 經濟指標底稿: 讀取失敗（{e}）')
        return None

    title = doc.get('title', '')
    body_content = doc.get('body', {}).get('content', [])
    paragraphs = []
    for el in body_content:
        para = el.get('paragraph')
        if not para:
            continue
        text = ''.join(
            run.get('textRun', {}).get('content', '')
            for run in para.get('elements', [])
        ).strip()
        if text:
            paragraphs.append(text)

    # 底稿目前還沒全面改成要求的格式，很多段落原本就含「｜」當一般標點，
    # 單靠「≥4段」判斷太寬鬆會把整段敘述文字誤判成結構化欄位(實測發生過)。
    # 加嚴：段數限制在4~6段、第4段(公布日)要像日期(含數字)，缺一不可才當
    # 結構化資料，否則保留原文。長度上限只套用在前4個真正的短欄位(名稱/
    # 數值/期別/公布日)，不能套用到第5/6個來源URL欄位——官方來源連結(例如
    # DOL的PDF連結)常常超過40字，原本的all()把URL欄位也一起檢查長度，
    # 導致每一筆結構化資料都被判定「太長」打回notes，這是structured
    # 一直是空陣列的真正原因。
    structured = []
    notes = []
    for p in paragraphs:
        parts = [x.strip() for x in re.split(r'[｜|]', p) if x.strip() != '']
        looks_structured = (
            4 <= len(parts) <= 6
            and all(len(part) <= 40 for part in parts[:4])
            and re.search(r'\d', parts[3])
        )
        if looks_structured:
            structured.append({
                'name': parts[0],
                'value': parts[1],
                'period': parts[2],
                'publishedDate': parts[3],
                'sourceUrl': parts[4] if len(parts) > 4 else None,
                'crossCheckUrl': parts[5] if len(parts) > 5 else None,
            })
        else:
            notes.append(p)

    # notes(未解析成結構化欄位的原始段落)不寫進回傳值——這些是私人工作底稿的
    # 原始文字，使用者明確要求「網站只引用公開原始來源，不發布這份私人底稿」。
    # structured欄位each筆都有自己的sourceUrl指向真正的公開一手來源(FRED/DOL等)，
    # 才是允許公開顯示的內容；notes只印到log供排查，不寫進market-data.json，
    # 不會流到daily-report.json或網站畫面上。
    result = {
        'docTitle': title,
        'fetchedAt': datetime.utcnow().isoformat() + 'Z',
        'structured': structured,
        'notesCount': len(notes),
    }
    print(f'[OK] 經濟指標底稿: 結構化{len(structured)}筆，備註{len(notes)}段(不寫入公開JSON)')
    if notes:
        print(f'[DEBUG] 未解析段落預覽(僅供排查，不會寫入daily-report.json): {[n[:60] for n in notes]}')
    return result


def fetch_margin_balance(min_days=20):
    """
    上市融資餘額：改用rwd/zh/marginTrading/MI_MARGN + selectType=MS(信用交易統計表，
    全市場單一彙總列，非個股明細)。前兩輪誤用個股明細加總(單位是張/股數不是金額)，
    第三輪用錯selectType=ALL導致data為空；本輪實測確認資料在payload['tables']裡，
    不是頂層data，表格含「融資金額(仟元)」列的「今日餘額」欄，即為全市場融資餘額。
    這個端點一次只回傳單一日資料，沒有像FMTQIK的月份區間查詢，要補30天歷史
    只能逐日往前查(比照turnover/weightedHistory的30筆慣例)。
    """
    tz = pytz.timezone('Asia/Taipei')
    now_local = datetime.now(pytz.UTC).astimezone(tz)
    rows = []
    last_err = None
    last_debug = None

    for back in range(60):
        if len(rows) >= min_days:
            break
        day = now_local - timedelta(days=back)
        date_str = day.strftime('%Y%m%d')
        try:
            r = requests.get('https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN',
                             params={'date': date_str, 'selectType': 'MS', 'response': 'json'},
                             headers={'User-Agent': 'Mozilla/5.0'}, timeout=20)
            r.raise_for_status()
            payload = r.json()
            stat = payload.get('stat')
            if stat != 'OK':
                last_debug = f'date={date_str} stat={stat} keys={list(payload.keys())}'
                continue

            tables = payload.get('tables', [])
            target_table = None
            for t in tables:
                fields = t.get('fields', [])
                title = str(t.get('title', ''))
                if ('信用交易統計' in title) or (any('項目' in f for f in fields) and any('今日餘額' in f for f in fields)):
                    target_table = t
                    break
            if target_table is None:
                last_debug = f'date={date_str} stat=OK 但找不到信用交易統計表，tables數={len(tables)}'
                continue

            fields = target_table.get('fields', [])
            table_rows = target_table.get('data', [])
            item_idx = next((i for i, f in enumerate(fields) if '項目' in f), None)
            balance_idx = next((i for i, f in enumerate(fields) if '今日餘額' in f), None)
            if item_idx is None or balance_idx is None:
                last_debug = f'date={date_str} stat=OK 欄位缺「項目」或「今日餘額」: {fields}'
                continue

            margin_row = next((row for row in table_rows if '融資金額' in str(row[item_idx])), None)
            if margin_row is None:
                last_debug = f'date={date_str} stat=OK 找不到「融資金額」列，項目欄內容: {[row[item_idx] for row in table_rows]}'
                continue

            raw = margin_row[balance_idx]
            val_thousand = float(str(raw).replace(',', ''))
            rows.append({'date': payload.get('date', date_str), 'value': round(val_thousand / 100000, 2)})
        except (requests.exceptions.RequestException, ValueError) as e:
            last_err = e
            last_debug = f'date={date_str} exception={e}'

    if not rows:
        print(f'[WARN] 上市融資餘額: 近60天皆無資料。最後一次查詢: {last_debug}' + (f'（{last_err}）' if last_err else ''))
        return None

    rows.sort(key=lambda r: r['date'])
    latest = rows[-1]
    result = {
        'balance': latest['value'],
        'unit': '億元',
        'date': latest['date'],
        'history': rows,
    }
    print(f'[OK] 上市融資餘額: {result["balance"]}億元（資料日期{result["date"]}，歷史{len(rows)}筆）')
    return result


def fetch_institutional_flows():
    """
    三大法人買賣金額統計表（全市場，非個股）：不在 openapi.twse.com.tw（第一輪實測
    回傳空內容），改用 www.twse.com.tw 舊版 rwd 端點，格式是 {fields:[...], data:[[...]]}
    （欄位名稱、資料分開兩個陣列，不是扁平物件），要用 dayDate 指定日期且今日資料
    可能尚未公布，往前回看幾天找最近一個已公布的交易日。
    """
    tz = pytz.timezone('Asia/Taipei')
    now_local = datetime.now(pytz.UTC).astimezone(tz)
    last_err = None
    j = None
    for back in range(5):
        day = now_local - timedelta(days=back)
        date_str = day.strftime('%Y%m%d')
        try:
            r = requests.get('https://www.twse.com.tw/rwd/zh/fund/BFI82U',
                             params={'type': 'day', 'dayDate': date_str, 'response': 'json'},
                             headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
            r.raise_for_status()
            candidate = r.json()
            if candidate.get('stat') == 'OK' and candidate.get('data'):
                j = candidate
                break
        except (requests.exceptions.RequestException, ValueError) as e:
            last_err = e

    try:
        if j is None:
            print(f'[WARN] 三大法人買賣超: 近5天皆無資料' + (f'（{last_err}）' if last_err else ''))
            return None

        fields = j.get('fields', [])
        rows = [dict(zip(fields, row)) for row in j['data']]
        print(f'[DEBUG] 三大法人買賣超 原始資料: fields={fields} rows={rows}')

        def find_row(keywords):
            for row in rows:
                name = str(row.get('單位名稱') or row.get('Name') or row.get('name') or '')
                if any(k in name for k in keywords):
                    return row
            return None

        def net_amount(row):
            if not row:
                return None
            diff = row.get('買賣差額') or row.get('Difference') or row.get('difference')
            if diff is None:
                buy = row.get('買進金額') or row.get('BuyAmount') or row.get('buy')
                sell = row.get('賣出金額') or row.get('SellAmount') or row.get('sell')
                if buy is None or sell is None:
                    return None
                diff = float(str(buy).replace(',', '')) - float(str(sell).replace(',', ''))
            return float(str(diff).replace(',', ''))

        foreign = net_amount(find_row(['外資及陸資', '外資']))
        trust = net_amount(find_row(['投信']))
        dealer_self = net_amount(find_row(['自營商(自行買賣)', '自營商（自行買賣）']))
        dealer_hedge = net_amount(find_row(['自營商(避險)', '自營商（避險）']))
        dealer = None
        if dealer_self is not None or dealer_hedge is not None:
            dealer = (dealer_self or 0) + (dealer_hedge or 0)

        if foreign is None and trust is None and dealer is None:
            print('[WARN] 三大法人買賣超: 欄位解析失敗，請依上面 DEBUG 原始資料修正 key 名稱')
            return None

        # 金額單位為元，報告用億元顯示比較好讀
        def to_yi(v):
            return round(v / 1e8, 2) if v is not None else None

        result = {
            'foreign': to_yi(foreign),
            'trust': to_yi(trust),
            'dealer': to_yi(dealer),
            'unit': '億元',
        }
        print(f'[OK] 三大法人買賣超(億元): 外資{result["foreign"]} 投信{result["trust"]} 自營商{result["dealer"]}')
        return result
    except Exception as e:
        print(f'[WARN] 三大法人買賣超: {e}')
        return None


def fetch_advance_decline():
    """
    漲跌家數：TWSE OpenAPI STOCK_DAY_ALL（全部上市股票每日收盤行情，第一輪實測
    MI_INDEX 回傳的其實是各類子指數、不是個股漲跌，已改用這個），逐檔用 Change
    欄位正負號統計漲/跌/平家數。欄位名稱未經實際驗證，解析失敗印出第一列原始資料
    供下一輪修正。
    """
    try:
        r = requests.get('https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL',
                         headers={'User-Agent': 'Mozilla/5.0'}, timeout=25)
        r.raise_for_status()
        rows = r.json()
        if not rows:
            print('[WARN] 漲跌家數: TWSE API 無數據')
            return None

        print(f'[DEBUG] 漲跌家數 原始資料第一列: {rows[0]}')

        up = down = flat = 0
        counted = 0
        for row in rows:
            raw = row.get('Change') or row.get('漲跌價差') or row.get('change')
            if raw is None:
                continue
            s = str(raw).strip()
            sign = 1
            if s.startswith('-') or '下跌' in s or '-' in s[:1]:
                sign = -1
            num = re.sub(r'[^0-9.]', '', s)
            if not num:
                continue
            val = float(num) * sign
            counted += 1
            if val > 0: up += 1
            elif val < 0: down += 1
            else: flat += 1

        if counted == 0:
            print('[WARN] 漲跌家數: 欄位解析失敗，請依上面 DEBUG 原始資料修正 key 名稱')
            return None

        result = {'up': up, 'down': down, 'flat': flat}
        print(f'[OK] 漲跌家數: 漲{up} 跌{down} 平{flat}（共{counted}檔）')
        return result
    except Exception as e:
        print(f'[WARN] 漲跌家數: {e}')
        return None


def fetch_vnindex():
    """
    越南 VN-Index：yfinance 的 ^VNINDEX.VN 只提供單筆即時快照，沒有日線歷史
    （history() 只回傳最新一筆），改用 fast_info 的 lastPrice/previousClose
    計算漲跌。日期沒有官方欄位可用，取當下越南當地日期（UTC+7）代替。
    """
    try:
        ticker = yf.Ticker('^VNINDEX.VN')
        fi = ticker.fast_info

        close = fi.get('lastPrice')
        prev_close = fi.get('previousClose')
        if close is None or prev_close is None:
            print('[WARN] 越南 VN-Index: fast_info 缺少價格資料')
            return None

        close = float(close)
        prev_close = float(prev_close)
        change = close - prev_close
        change_pct = (change / prev_close * 100) if prev_close != 0 else 0
        arrow = '▲' if change >= 0 else '▼'

        local_tz = pytz.timezone('Asia/Ho_Chi_Minh')
        date_str = datetime.now(pytz.UTC).astimezone(local_tz).strftime('%m/%d')

        result = {
            'name': '越南 VN-Index',
            'group': 'VN',
            'price': round(close, 2),
            'change': round(change, 2),
            'changePct': round(change_pct, 2),
            'arrow': arrow,
            'date': date_str,
            'displayStr': f'{close:,.0f}（{date_str}，{arrow}{abs(change_pct):.2f}%）'
        }
        print(f'[OK] 越南 VN-Index: {close:,.0f} ({arrow}{abs(change_pct):.2f}%) [快照，非日線]')
        return result

    except Exception as e:
        print(f'[WARN] 越南 VN-Index: {e}')
        return None

def fetch_index(symbol, info):
    try:
        ticker = yf.Ticker(symbol)
        # 取 10 天以確保拿到最新交易日（有時 5 天不足，尤其是非美股時區）
        hist = ticker.history(period='10d')

        if hist.empty:
            print(f'[WARN] {info["name"]} ({symbol}): 無數據')
            return None

        # 排除 Close 為 NaN 的列：yfinance 在盤前/盤中常回傳一筆空資料，
        # 若不濾掉會算出 nan 並寫進 JSON（實測美股在美東盤前抓取時全為 nan）
        hist = hist.dropna(subset=['Close'])
        if hist.empty:
            print(f'[WARN] {info["name"]} ({symbol}): 濾除NaN後無有效數據')
            return None

        # 過濾掉今天尚未收盤的資料：
        # 用交易所本地時區判斷最後一筆是否為「已收盤交易日」
        tz_name = info.get('tz', 'UTC')
        local_tz = pytz.timezone(tz_name)
        # pytz 的 datetime.now(tz) 有陷阱，改用 UTC 轉換
        now_local = datetime.now(pytz.UTC).astimezone(local_tz)

        # hist.index 是 DatetimeIndex（yfinance 通常返回 UTC aware）
        # 統一轉成本地交易所的 date
        def to_local_date(ts):
            # 若是 UTC aware，轉到本地時區；否則假設已是本地日期
            if hasattr(ts, 'tz_convert'):  # pandas Timestamp
                return ts.tz_convert(local_tz).date()
            elif hasattr(ts, 'astimezone') and ts.tzinfo:  # datetime with tzinfo
                return ts.astimezone(local_tz).date()
            elif hasattr(ts, 'date'):
                return ts.date()
            return ts  # 已是 date 對象

        today_local = now_local.date()
        # 改進：檢查最後一筆是否為「未來日期」（如果時區差異導致顯示未來日），而不是「今天」
        # 因為 yfinance 返回的是已完成的交易日，不應該排除
        last_date = to_local_date(hist.index[-1])
        # 只有當最後一筆日期 > 今日時才排除（表示跨越時區邊界獲取到未來數據）
        if last_date > today_local:
            print(f'[DEBUG] {info["name"]}: 排除未來日期 {last_date}')
            hist = hist.iloc[:-1]  # 排除未來數據
            if hist.empty:
                print(f'[WARN] {info["name"]} ({symbol}): 排除未來日期後無數據')
                return None
            last_date = to_local_date(hist.index[-1])

        # 排除「今天盤中還沒收盤」的即時報價：早報一天跑多次，若執行當下
        # 該市場仍在交易時段，yfinance當日K棒是即時跳動價、非收盤價，
        # 直接採用會讓早報數字每次不同、且跟即時報價本身就對不上。
        close_hm = MARKET_CLOSE.get(symbol)
        if close_hm and last_date == today_local:
            close_h, close_m = close_hm
            settle_dt = now_local.replace(hour=close_h, minute=close_m, second=0, microsecond=0)
            if now_local < settle_dt:
                print(f'[DEBUG] {info["name"]}: 今日尚未收盤（{now_local.strftime("%H:%M")} < {close_h:02d}:{close_m:02d}），改用前一已收盤交易日')
                hist = hist.iloc[:-1]
                if hist.empty:
                    print(f'[WARN] {info["name"]} ({symbol}): 排除盤中報價後無數據')
                    return None

        latest = hist.iloc[-1]
        prev = hist.iloc[-2] if len(hist) >= 2 else latest

        close = float(latest['Close'])
        prev_close = float(prev['Close'])
        change = close - prev_close
        change_pct = (change / prev_close * 100) if prev_close != 0 else 0
        arrow = '▲' if change >= 0 else '▼'
        # 用交易所本地時區顯示日期
        date_str = to_local_date(hist.index[-1]).strftime('%m/%d')

        result = {
            'name': info['name'],
            'group': info['group'],
            'price': round(close, 2),
            'change': round(change, 2),
            'changePct': round(change_pct, 2),
            'arrow': arrow,
            'date': date_str,
            'displayStr': f'{close:,.0f}（{date_str}，{arrow}{abs(change_pct):.2f}%）'
        }

        print(f'[OK] {info["name"]}: {close:,.0f} ({arrow}{abs(change_pct):.2f}%)')
        return result

    except Exception as e:
        print(f'[WARN] {info["name"]} ({symbol}): {e}')
        return None

def main():
    print('\n=== 財金報告市場數據抓取 ===\n')
    results = {}

    for symbol, info in INDICES.items():
        data = fetch_index(symbol, info)
        if data:
            results[symbol] = data

    # 台股優先用 Fugle 即時指數，失敗才 fallback 回 TWSE 官方 API
    taiex = fetch_taiex_fugle() or fetch_taiex()
    if taiex:
        results['^TWII'] = taiex

    # 越南 VN-Index 單獨處理（fast_info 快照，非日線）
    vnindex = fetch_vnindex()
    if vnindex:
        results['^VNINDEX.VN'] = vnindex

    # 櫃買指數
    tpex = fetch_tpex_index()
    if tpex:
        results['^TPEX'] = tpex

    # 台股焦點個股（Fugle 即時報價，沒設 Key 就是空陣列）
    hot_stocks = fetch_hot_stocks()

    # 大盤總覽：三大法人買賣超、漲跌家數、成交金額、加權指數歷史、融資餘額、
    # 外資台指期未平倉（整體市場統計，不屬於個別指數）。外資期貨未平倉這輪改用
    # Playwright診斷確認futContractsDate是伺服器端渲染、plain requests打得到，
    # 不用猜GET參數下載版URL。融資餘額仍待查證：exchangeReport/MI_MARGN這次
    # 還是回傳空資料，TAIFEX那個拿得到的方法對TWSE這邊沒用，需要另外處理。
    market_overview = {
        'institutional': fetch_institutional_flows(),
        'advanceDecline': fetch_advance_decline(),
        'turnover': fetch_market_turnover(),
        'weightedHistory': fetch_weighted_index_history(),
        'marginBalance': fetch_margin_balance(),
        'futuresOi': fetch_futures_oi(),
        'otcMarket': fetch_otc_market_history(),
    }

    # 經濟指標工作底稿：跟market_overview分開放，概念上是「人工彙整的參考資料」
    # 不是官方市場統計API，讀取失敗要能優雅降級(見fetch_macro_indicators內說明)。
    macro_indicators = fetch_macro_indicators()

    # 儲存結果
    output = {
        'updatedAt': datetime.utcnow().isoformat() + 'Z',
        'indices': results,
        'count': len(results),
        'hotStocks': hot_stocks,
        'marketOverview': market_overview,
        'macroIndicators': macro_indicators,
    }

    with open('market-data.json', 'w', encoding='utf-8') as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f'\n=== 完成：{len(results)}/{len(INDICES) + 2} 個指數已獲取 ===')  # +2 為台股、越南(另外抓)
    print(f'輸出：market-data.json')

if __name__ == '__main__':
    main()
