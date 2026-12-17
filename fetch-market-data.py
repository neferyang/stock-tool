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

def fetch_market_turnover():
    """
    上市大盤成交金額(含近20日均量比較)：FMTQIK同一個dataset本來就有全市場
    TradeValue欄位(跟加權指數同一次API回應)，之前只解析了TAIEX/Change，這裡
    另外抓一次(多一次呼叫但簡單、不影響既有fetch_taiex()穩定度)。
    """
    try:
        r = requests.get('https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK',
                         headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
        r.raise_for_status()
        rows = r.json()
        if not rows:
            print('[WARN] 上市成交金額: TWSE API 無數據')
            return None

        print(f'[DEBUG] 上市成交金額 原始資料第一列: {rows[0]}')

        def to_value(row):
            raw = row.get('TradeValue') or row.get('Trade_Value') or row.get('成交金額')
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

        result = {
            'value': round(latest_value / 1e8, 2),  # 轉成億元
            'avg20': round(avg20 / 1e8, 2) if avg20 is not None else None,
            'vsAvgPct': round(vs_avg_pct, 1) if vs_avg_pct is not None else None,
            'unit': '億元',
        }
        print(f'[OK] 上市成交金額: {result["value"]}億元 (20日均量{result["avg20"]}億元, 較均量{result["vsAvgPct"]}%)')
        return result
    except Exception as e:
        print(f'[WARN] 上市成交金額: {e}')
        return None


def fetch_futures_oi():
    """
    外資三大法人期貨未平倉(臺股期貨TX)：TAIFEX沒有像openapi.twse.com.tw那樣規整
    的JSON API，只有CSV/HTML下載頁，欄位與編碼都未經驗證(sandbox連不到taifex.com.tw)。
    試多個候選URL，失敗就印出內容開頭供除錯，不讓pipeline掛掉。
    """
    candidates = [
        'https://www.taifex.com.tw/cht/3/futContractsDateDown',
        'https://www.taifex.com.tw/cht/3/futContractsDateExcel',
    ]
    today = datetime.now().strftime('%Y/%m/%d')
    params = {'queryStartDate': today, 'queryEndDate': today, 'commodityId': 'TX'}
    for url in candidates:
        try:
            r = requests.get(url, params=params, headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
            r.raise_for_status()
            # TAIFEX舊式下載頁常見Big5編碼，UTF-8解不出來就退回Big5
            try:
                text = r.content.decode('utf-8')
            except UnicodeDecodeError:
                text = r.content.decode('big5', errors='replace')
            if not text.strip():
                print(f'[DEBUG] 外資期貨未平倉 {url} 回應為空')
                continue
            print(f'[DEBUG] 外資期貨未平倉 {url} 原始內容開頭(前300字): {text[:300]}')

            import csv
            import io
            reader = csv.reader(io.StringIO(text))
            rows = list(reader)
            foreign_row = None
            for row in rows:
                joined = ''.join(row)
                if '外資' in joined and ('臺股期貨' in joined or 'TX' in joined):
                    foreign_row = row
                    break
            if not foreign_row:
                print('[WARN] 外資期貨未平倉: 找不到外資列，請依上面 DEBUG 內容修正解析邏輯')
                continue

            # 欄位順序未經驗證，嘗試從數字欄位找多單/空單口數(常見格式：...,多方口數,多方金額,空方口數,空方金額,...)
            nums = [c.replace(',', '') for c in foreign_row if c.replace(',', '').replace('-', '').isdigit()]
            if len(nums) < 2:
                print(f'[WARN] 外資期貨未平倉: 數字欄位不足，原始列={foreign_row}')
                continue
            long_oi = int(nums[0])
            short_oi = int(nums[2]) if len(nums) > 2 else int(nums[1])
            net_oi = long_oi - short_oi
            result = {'longOi': long_oi, 'shortOi': short_oi, 'netOi': net_oi}
            print(f'[OK] 外資期貨未平倉: 多單{long_oi} 空單{short_oi} 淨{"多" if net_oi>=0 else "空"}{abs(net_oi)}')
            return result
        except Exception as e:
            print(f'[WARN] 外資期貨未平倉 {url}: {e}')
            continue
    print('[WARN] 外資期貨未平倉: 所有候選URL皆失敗')
    return None


def fetch_margin_balance():
    """
    上市融資餘額：試openapi.twse.com.tw同系列命名(MI_MARGN)，跟FMTQIK/STOCK_DAY_ALL
    同一個host，欄位名稱未經驗證，失敗印DEBUG供下一輪修正。
    """
    try:
        r = requests.get('https://openapi.twse.com.tw/v1/exchangeReport/MI_MARGN',
                         headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
        r.raise_for_status()
        rows = r.json()
        if not rows:
            print('[WARN] 上市融資餘額: TWSE API 無數據')
            return None
        print(f'[DEBUG] 上市融資餘額 原始資料第一列: {rows[0]}')

        # 找全市場合計列(通常是最後一列或有「合計」字樣)，不是個股融資資料
        total_row = None
        for row in rows:
            joined = ''.join(str(v) for v in row.values())
            if '合計' in joined or 'Total' in joined:
                total_row = row
                break
        if not total_row:
            total_row = rows[-1]

        raw = (total_row.get('MarginPurchaseTodayBalance') or total_row.get('融資今日餘額')
               or total_row.get('融資餘額') or total_row.get('MarginBalance'))
        if raw is None:
            print('[WARN] 上市融資餘額: 欄位解析失敗，請依上面 DEBUG 原始資料修正 key 名稱')
            return None
        balance = float(str(raw).replace(',', ''))
        result = {'balance': round(balance / 1e8, 2), 'unit': '億元'}
        print(f'[OK] 上市融資餘額: {result["balance"]}億元')
        return result
    except Exception as e:
        print(f'[WARN] 上市融資餘額: {e}')
        return None


def fetch_tx_night_session():
    """
    台指期夜盤：TAIFEX每日交易行情下載頁，CSV/Big5編碼，同一天內日盤/夜盤是分開的
    列，用「交易時段」或類似欄位篩選夜盤那列。欄位與篩選條件都未經驗證。
    """
    try:
        today = datetime.now().strftime('%Y/%m/%d')
        r = requests.get('https://www.taifex.com.tw/cht/3/dlFutDailyMarketView',
                         params={'queryStartDate': today, 'queryEndDate': today, 'commodity_id': 'TX'},
                         headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
        r.raise_for_status()
        try:
            text = r.content.decode('utf-8')
        except UnicodeDecodeError:
            text = r.content.decode('big5', errors='replace')
        if not text.strip():
            print('[WARN] 台指期夜盤: 回應為空')
            return None
        print(f'[DEBUG] 台指期夜盤 原始內容開頭(前300字): {text[:300]}')

        import csv
        import io
        reader = csv.reader(io.StringIO(text))
        rows = list(reader)
        night_row = None
        for row in rows:
            joined = ''.join(row)
            if '夜盤' in joined or 'AH' in joined:
                night_row = row
                break
        if not night_row:
            print('[WARN] 台指期夜盤: 找不到夜盤列，請依上面 DEBUG 內容修正解析邏輯')
            return None

        nums = []
        for c in night_row:
            c2 = c.replace(',', '').strip()
            try:
                nums.append(float(c2))
            except ValueError:
                continue
        if not nums:
            print(f'[WARN] 台指期夜盤: 找不到數字欄位，原始列={night_row}')
            return None
        close = nums[0]
        result = {'close': close}
        print(f'[OK] 台指期夜盤: {close}')
        return result
    except Exception as e:
        print(f'[WARN] 台指期夜盤: {e}')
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

    # 大盤總覽：三大法人買賣超、漲跌家數、成交金額、期貨未平倉、融資餘額、夜盤
    # （整體市場統計，不屬於個別指數）
    market_overview = {
        'institutional': fetch_institutional_flows(),
        'advanceDecline': fetch_advance_decline(),
        'turnover': fetch_market_turnover(),
        'futuresOi': fetch_futures_oi(),
        'marginBalance': fetch_margin_balance(),
        'txNightSession': fetch_tx_night_session(),
    }

    # 儲存結果
    output = {
        'updatedAt': datetime.utcnow().isoformat() + 'Z',
        'indices': results,
        'count': len(results),
        'hotStocks': hot_stocks,
        'marketOverview': market_overview
    }

    with open('market-data.json', 'w', encoding='utf-8') as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f'\n=== 完成：{len(results)}/{len(INDICES) + 2} 個指數已獲取 ===')  # +2 為台股、越南(另外抓)
    print(f'輸出：market-data.json')

if __name__ == '__main__':
    main()
