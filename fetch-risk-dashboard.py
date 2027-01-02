#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自動更新 daily-report.json 的 riskDashboard（市場風險指標儀表板）v2。

依使用者交辦規格重寫，取代v1。跟v1的差異（已在preview分支驗證過部分
資料源可行性，詳見commit訊息與使用者對話記錄）：
  - CAPE：改標示為「單日快照(multpl)，非月頻官方值」，Yale/Shiller月資料
    暫時連不到(待下一輪log驗證是否為GH Actions runner的網路限制)，先用
    multpl快照延續原門檻計算燈號，但明確標註confidence=custom_percentile
    而非官方月頻值。
  - 巴菲特指標：更名「美國非金融企業股權/GDP（季頻代理）」，門檻改用該
    序列自身歷史最高區間(約210~220%)推估，取代全市場慣用的200%門檻。
  - 台股年乖離：改用TWSE官方加權指數收盤(複用FMTQIK擴充抓取邏輯)算240個
    交易日簡單均線(含當日)，不用yfinance ^TWII、不用240個日曆日。
  - Fed全年降息預期：改標CME FedWatch為目標來源；該站對自動化請求回傳
    403(反爬蟲)，且無公開免費API，暫標灰點，不沿用舊版investing.com估算。
  - DXY：維持yfinance DX-Y.NYB，但註明為ICE美元指數期貨追蹤近似值，非
    官方現貨指數本身。
  - USD/TWD：改用央行銀行間收盤匯率(cbc.gov.tw)，不用yfinance快照。
  - VIX：改用Cboe官方歷史資料CSV(cdn-api.cboe.com)，不用yfinance。
  - 美債10Y-2Y利差：改直接抓FRED T10Y2Y序列，不用DGS10-DGS2相減。
  - WTI：維持yfinance CL=F，但明確標示為CME期貨結算(近月合約)，不與EIA
    現貨拼接比較。
  - LEI：改抓Conference Board官方月報頁面，拿掉FRED USSLIND替代值。
  - 其餘(美10Y、Sahm、初領失業金、高收益債利差)沿用FRED，不換資料源。

燈號與方向：每項回傳status(🔴🟠🟡🟢⚪)、direction(up/down/flat/None，
跟同口徑前值比較)、confidence(official_threshold/custom_percentile/
insufficient)。⚪灰點不計入「已可判讀N/15」與總評，不代表低風險。

riskDashboard整份結構由這支程式每次重新產生(四層layers，每層含該層
indicators)，不再像v1那樣去比對daily-report.json裡預先寫死的指標名稱
列表——改名、增刪指標都不用同步改兩邊。單一builder失敗時，保留上一輪
daily-report.json裡同名指標的舊卡片內容(含舊status)，不是整個消失。
"""
import json
import os
import re
import urllib.request
from datetime import datetime, timedelta, timezone

FRED_API_KEY = os.environ.get("FRED_API_KEY", "")
UA = {"User-Agent": "Mozilla/5.0"}

MANUAL_INDICATOR_NAME = "S&P 500 自由現金流殖利率"


def http_get(url, headers=None, timeout=20):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def fred_latest(series_id, limit=5):
    url = (f"https://api.stlouisfed.org/fred/series/observations"
           f"?series_id={series_id}&api_key={FRED_API_KEY}&file_type=json"
           f"&sort_order=desc&limit={limit}")
    data = json.loads(http_get(url))
    vals = [(o["date"], float(o["value"])) for o in data["observations"] if o["value"] != "."]
    if not vals:
        raise RuntimeError(f"{series_id} 近{limit}筆皆為未公布值")
    return vals  # [(date, value), ...] 新到舊


def fmt_date(iso_date):
    y, m, d = iso_date.split("-")
    return f"{int(m)}/{int(d)}"


def direction(cur, prev):
    if prev is None:
        return None
    if cur > prev:
        return "up"
    if cur < prev:
        return "down"
    return "flat"


def make_card(name, value, period, status, note, direction_, source_label, source_url,
              confidence="editorial_threshold", threshold_text=""):
    # confidence預設值是editorial_threshold(早報研判)：級距門檻是我們自己設計的，
    # 不是發布機構公告的警戒線，即使資料本身來自官方來源(FRED/Cboe/央行)也一樣。
    # official_threshold只留給Sahm這種「門檻本身就是原發布者規則」的指標，不要混用。
    return {
        "name": name,
        "value": value,
        "period": period,
        "status": status,
        "direction": direction_,
        "note": note,
        "sourceLabel": source_label,
        "sourceUrl": source_url,
        "confidence": confidence,
        "thresholdText": threshold_text,
    }


def tier(value, bounds, labels):
    for b, lab in zip(bounds, labels[:-1]):
        if value < b:
            return lab
    return labels[-1]


# ---------- 第一層：結構性估值 ----------

def fetch_fmtqik_extended_rows(min_days=245):
    """
    複用fetch-market-data.py已驗證的FMTQIK跨月份補齊邏輯(獨立複製一份，
    兩支腳本是分開的GitHub Actions步驟，各自獨立安裝依賴，不共用import)。
    往前抓足夠月份湊滿min_days個交易日，240日SMA需要至少240筆。
    """
    import requests
    all_rows = {}
    today = datetime.now()
    for months_back in range(16):
        target = today.replace(day=1)
        for _ in range(months_back):
            target = (target - timedelta(days=1)).replace(day=1)
        date_str = target.strftime("%Y%m%d")
        try:
            r = requests.get("https://www.twse.com.tw/exchangeReport/FMTQIK",
                              params={"response": "json", "date": date_str},
                              headers=UA, timeout=15)
            r.raise_for_status()
            payload = r.json()
            fields = payload.get("fields", [])
            for row in payload.get("data", []):
                d = dict(zip(fields, row))
                if d.get("日期"):
                    all_rows[d["日期"]] = d
        except Exception as e:
            print(f"[WARN] fetch_fmtqik_extended_rows({date_str}): {e}")
        if len(all_rows) >= min_days:
            break
    sorted_dates = sorted(all_rows.keys())
    return [all_rows[d] for d in sorted_dates]


def build_cape():
    """
    CAPE：改抓Robert Shiller本人官網(shillerdata.com)公開的ie_data.xls，
    這是學術界公認的CAPE原始資料來源，比爬multpl.com/Yale鏡像都更接近一手
    來源(multpl.com會回傳connection refused，不穩定)。
    xls下載連結(img1.wsimg.com上的CMS託管檔案)每次重新上傳會換網址，不能
    寫死URL，所以先讀shillerdata.com首頁抓目前的ie_data.xls連結，再下載
    解析。Data分頁第12欄(0-indexed)是「P/E10 or CAPE」欄位，日期欄格式是
    `YYYY.MM`(10-12月沒有前導0，用round((date-int(date))*100)換算月份)。
    當月資料是provisional(用月初/月中某天收盤價估算，不是月底定稿值)，
    用註腳文字判斷是否為當月(通常最後一列data前會有說明列)，標示清楚。
    """
    index_html = http_get("https://shillerdata.com")
    m = re.search(r'href="(//img1\.wsimg\.com/[^"]*ie_data\.xls[^"]*)"', index_html)
    if not m:
        raise RuntimeError("shillerdata.com 首頁找不到ie_data.xls下載連結，頁面格式可能已變更")
    xls_url = "https:" + m.group(1)

    import io
    import xlrd
    req = urllib.request.Request(xls_url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        xls_bytes = r.read()
    wb = xlrd.open_workbook(file_contents=xls_bytes)
    sheet = wb.sheet_by_name("Data")

    last_row = None
    for row_idx in range(sheet.nrows - 1, 0, -1):
        date_cell = sheet.cell_value(row_idx, 0)
        cape_cell = sheet.cell_value(row_idx, 12)
        if isinstance(date_cell, float) and isinstance(cape_cell, (int, float)):
            last_row = row_idx
            break
    if last_row is None:
        raise RuntimeError("ie_data.xls 的Data分頁解析不到有效CAPE數值，欄位配置可能已變更")

    date_val = sheet.cell_value(last_row, 0)
    cape_val = float(sheet.cell_value(last_row, 12))
    year = int(date_val)
    month = round((date_val - year) * 100)
    period_label = f"{year}/{month:02d}"

    # 判斷是否為當月provisional值：跟現在的台北年月比對，相同就加註
    now_local = datetime.now(timezone.utc)
    is_provisional = (year == now_local.year and month == now_local.month)

    status, note = tier(cape_val, [20, 30, 38], [
        ("🟢", "本益比溫和，未過熱"),
        ("🟡", "本益比偏高，留意估值風險"),
        ("🟠", "接近歷史高檔區"),
        ("🔴", "達歷史相對高檔，結構性泡沫風險升高"),
    ])
    return make_card(
        name="CAPE 席勒本益比",
        value=f"{cape_val:.2f}" + ("（當月provisional，非定稿值）" if is_provisional else ""),
        period=f"{period_label}（月頻）",
        status=status,
        note=note,
        direction_=None,
        source_label="Robert Shiller 官網 ie_data.xls（shillerdata.com，月頻官方原始資料）",
        source_url="https://shillerdata.com",
        confidence="editorial_threshold",
        threshold_text="20/30/38三段式門檻是早報研判，不是Shiller本人或任何機構公告的警戒線",
    )


def build_buffett_indicator():
    """
    更名為「美國非金融企業股權/GDP（季頻代理）」，拿掉全市場慣用的200%
    門檻(不適用於這個近似序列的歷史分布)。改用該序列自身歷史(FRED
    NCBEILQ027S/GDP，可回溯至1950年代)的近似分位：歷史高點約落在
    210~220%區間(2021-2022科技股高峰)，屬於「報告自訂」分位，不是公認
    機構門檻，需標註清楚。

    兩個序列分子(NCBEILQ027S，百萬美元)分母(GDP，十億美元)各自公布時間
    不一定同步，直接各自取最新一筆可能抓到不同季度的數字混算。改成各抓
    近4筆，找兩邊都有值的最近共同季度再相除，避免分子分母季度對不上。
    """
    eq_rows = fred_latest("NCBEILQ027S", limit=4)
    gdp_rows = dict(fred_latest("GDP", limit=4))
    eq_date = equities = gdp_date = gdp = None
    for d, v in eq_rows:
        if d in gdp_rows:
            eq_date, equities = d, v
            gdp_date, gdp = d, gdp_rows[d]
            break
    if equities is None:
        raise RuntimeError("NCBEILQ027S 與 GDP 近4筆內找不到共同季度，無法對齊計算")
    ratio = equities / gdp / 10
    status, note = tier(ratio, [150, 180, 215], [
        ("🟢", "低於150%，估值溫和"),
        ("🟡", "150~180%，估值偏熱"),
        ("🟠", "180~215%，接近歷史最高區間"),
        ("🔴", "突破歷史最高區間（>215%，報告自訂分位，非公認門檻）"),
    ])
    return make_card(
        name="美國非金融企業股權/GDP（季頻代理）",
        value=f"{ratio:.2f}%",
        period=f"{fmt_date(eq_date)}（季頻）",
        status=status,
        note=note,
        direction_=None,
        source_label="FRED NCBEILQ027S ÷ GDP",
        source_url="https://fred.stlouisfed.org/series/NCBEILQ027S",
        confidence="custom_percentile",
        threshold_text="沿用FRED官方數列，門檻改用該序列自身歷史最高區間(約210~220%)推估，"
                        "非沃倫巴菲特原始Wilshire5000/GNP口徑，亦非任何機構公認的200%門檻",
    )


def build_taiwan_deviation():
    """
    改用TWSE官方加權指數收盤算240個「交易日」簡單均線(含當日)，不用
    yfinance ^TWII、不用240個日曆日。
    """
    rows = fetch_fmtqik_extended_rows(min_days=245)
    if len(rows) < 240:
        raise RuntimeError(f"TWSE FMTQIK 官方資料只湊到{len(rows)}個交易日，不足240筆")
    closes = [float(str(r["發行量加權股價指數"]).replace(",", "")) for r in rows[-240:]]
    last_close = closes[-1]
    sma240 = sum(closes) / len(closes)
    dev = (last_close - sma240) / sma240 * 100
    last_date_roc = rows[-1]["日期"]  # 民國年格式 115/12/17
    y, mo, d = last_date_roc.split("/")
    status, note = tier(dev, [15, 30, 45], [
        ("🟢", "乖離率溫和，未過熱"),
        ("🟡", "乖離率偏高，留意拉回風險"),
        ("🟠", "接近警戒（>45%），過熱訊號浮現"),
        ("🔴", "已進警戒區（>45%），過熱訊號明確"),
    ])
    return make_card(
        name="台股年乖離率（TWSE官方收盤）",
        value=f"{dev:+.2f}%",
        period=f"{int(mo)}/{int(d)}（240交易日SMA，含當日）",
        status=status,
        note=note,
        direction_=None,
        source_label="TWSE 發行量加權股價指數（FMTQIK）",
        source_url="https://www.twse.com.tw/zh/trading/historical/fmtqik.html",
        confidence="editorial_threshold",
        threshold_text="15/30/45三段式門檻是早報研判，不是證交所公告的警戒線",
    )


# ---------- 第二層：總體貨幣環境 ----------

def build_us10y():
    date, val = fred_latest("DGS10", limit=1)[0]
    status, note = tier(val, [4.0, 4.5, 4.8], [
        ("🟢", "殖利率溫和"), ("🟡", "殖利率偏高，留意升勢"),
        ("🟠", "接近警戒（>4.80%）"), ("🔴", "突破警戒（>4.80%），資金環境緊縮"),
    ])
    return make_card("美10年期公債殖利率", f"{val:.2f}%", f"{fmt_date(date)}（交易日）",
                      status, note, None, "FRED DGS10",
                      "https://fred.stlouisfed.org/series/DGS10")


def build_fed_rate_cuts():
    """
    改抓CME FedWatch，該頁(www.cmegroup.com)對自動化請求回傳403(反爬蟲)，
    且CME沒有公開免登入API。標灰點，不計入總評，不沿用舊的investing.com
    估算邏輯(使用者明確要求不要用過期的全年降息次數冒充)。
    """
    return make_card(
        name="Fed 利率決策市場定價（CME FedWatch）",
        value="暫無法取得",
        period="—",
        status="⚪",
        note="CME FedWatch網頁對自動化請求回傳403(反爬蟲)，且無公開免費API；"
             "舊版investing.com估算法已依指示移除，不沿用過期降息次數",
        direction_=None,
        source_label="CME FedWatch（暫無法取得）",
        source_url="https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html",
        confidence="insufficient",
        threshold_text="待找到可行資料源後才重新設計門檻",
    )


def build_dxy():
    import yfinance as yf
    hist = yf.Ticker("DX-Y.NYB").history(period="5d")
    last = hist.iloc[-1]
    val, date = float(last["Close"]), hist.index[-1].strftime("%Y-%m-%d")
    status, note = tier(val, [95, 100, 105], [
        ("🟢", "美元指數溫和"), ("🟡", "逼近100大關"),
        ("🟠", "接近警戒（>105）"), ("🔴", "突破警戒（>105）"),
    ])
    return make_card("DXY 美元指數", f"{val:.2f}", f"{fmt_date(date)}（交易日）", status, note, None,
                      "yfinance DX-Y.NYB（ICE美元指數期貨追蹤，非官方現貨指數本身，兩者可能有微小落差）",
                      "https://www.ice.com/market-data/indices/ice-u-s-dollar-index")


def build_usdtwd():
    """改用央行銀行間收盤匯率，不用yfinance快照。"""
    html = http_get("https://www.cbc.gov.tw/tw/lp-645-1-1-60.html")
    m = re.search(r'<span>(\d{4}/\d{2}/\d{2})</span>\s*</td>\s*<td data-th="NTD/USD"><span>([\d.]+)</span>', html)
    if not m:
        raise RuntimeError("cbc.gov.tw 頁面格式已變更，抓不到匯率")
    date_str, val_str = m.group(1), m.group(2)
    val = float(val_str)
    status, note = tier(val, [31.0, 32.0, 32.5], [
        ("🟢", "新台幣匯價穩定"), ("🟡", "新台幣走貶"),
        ("🟠", "低於警戒（>32.50）"), ("🔴", "突破警戒（>32.50）"),
    ])
    y, mo, d = date_str.split("/")
    return make_card("美元兌台幣 USD/TWD（央行銀行間收盤）", f"{val:.3f}", f"{int(mo)}/{int(d)}（交易日）",
                      status, note, None, "中央銀行 銀行間匯率",
                      "https://www.cbc.gov.tw/tw/lp-645-1-1-60.html")


def build_vix():
    """改用Cboe官方歷史資料CSV，不用yfinance。"""
    csv_text = http_get("https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv")
    lines = [l for l in csv_text.strip().splitlines() if l.strip()]
    rows = [l.split(",") for l in lines[1:]]
    last_date, _, _, _, last_close = rows[-1]
    prev_close = float(rows[-2][4]) if len(rows) > 1 else None
    val = float(last_close)
    status, note = tier(val, [15, 20, 30], [
        ("🟢", "市場情緒平靜"), ("🟡", "波動率上升"),
        ("🟠", "逼近警戒（20~30）"), ("🔴", "突破警戒（>30），市場恐慌"),
    ])
    m, d, y = last_date.split("/")
    return make_card("VIX 恐慌指數（Cboe官方）", f"{val:.2f}", f"{int(m)}/{int(d)}（交易日）",
                      status, note, direction(val, prev_close), "Cboe 官方歷史資料",
                      "https://www.cboe.com/tradable-products/vix/vix-historical-data")


def build_yield_curve():
    """改直接抓FRED T10Y2Y序列，不用DGS10-DGS2相減(避免兩序列發布時點不同步)。"""
    date, val = fred_latest("T10Y2Y", limit=1)[0]
    status, note = tier(val, [0, 0.5, 1.0], [
        ("🔴", "殖利率曲線倒掛，衰退警訊"), ("🟡", "正值但幅度小"),
        ("🟠", "擴張中，尚未達健康擴張期"), ("🟢", "曲線健康擴張（>100bps）"),
    ])
    return make_card("美債10Y－2Y利差", f"{val:+.2f}%", f"{fmt_date(date)}（交易日）",
                      status, note, None, "FRED T10Y2Y（官方序列，不自行相減）",
                      "https://fred.stlouisfed.org/series/T10Y2Y")


def build_hy_spread():
    rows = fred_latest("BAMLH0A0HYM2", limit=2)
    date, val = rows[0]
    prev = rows[1][1] if len(rows) > 1 else None
    status, note = tier(val, [3.0, 4.0, 5.0], [
        ("🟢", "遠低於警戒（>5.0%）"), ("🟡", "信用利差略升"),
        ("🟠", "接近警戒（>5.0%）"), ("🔴", "突破警戒（>5.0%）"),
    ])
    return make_card("高收益債信用利差", f"{val*100:.0f} bps", f"{fmt_date(date)}（交易日）",
                      status, note, direction(val, prev), "FRED BAMLH0A0HYM2",
                      "https://fred.stlouisfed.org/series/BAMLH0A0HYM2")


# ---------- 第四層：實體經濟 ----------

def build_sahm():
    date, val = fred_latest("SAHMREALTIME", limit=1)[0]
    status, note = tier(val, [0.3, 0.5], [
        ("🟢", "未達警戒（≥0.50），規則未觸發不等於無風險"),
        ("🟡", "接近警戒（≥0.50）"), ("🔴", "觸發警戒（≥0.50），衰退訊號確立"),
    ])
    return make_card("Sahm 法則指標", f"{val:.2f}", f"{fmt_date(date)}（月頻）", status, note, None,
                      "FRED SAHMREALTIME（原發布者門檻：≥0.50個百分點）",
                      "https://fred.stlouisfed.org/series/SAHMREALTIME",
                      confidence="official_threshold",
                      threshold_text="≥0.50個百分點是Sahm法則原作者(Claudia Sahm)定義的觸發門檻，"
                                     "不是早報自訂；未觸發不代表沒有衰退風險")


def build_wti():
    """
    改回CME指定合約結算為主(規格v0.1明確要求)，EIA Cushing現貨改成另一張
    獨立卡片(build_wti_spot)，不混入連續期貨序列比較。CL=F是yfinance的
    近月期貨連續合約，沒有單一固定到期日可標示，標成「近月合約」。
    """
    import yfinance as yf
    hist = yf.Ticker("CL=F").history(period="5d")
    last = hist.iloc[-1]
    val, date = float(last["Close"]), hist.index[-1].strftime("%Y-%m-%d")
    status, note = tier(val, [70, 90, 100], [
        ("🟢", "原油價格溫和"), ("🟡", "距警戒有距離"),
        ("🟠", "接近警戒（>$100）"), ("🔴", "突破警戒（>$100）"),
    ])
    return make_card("CME WTI原油期貨結算（近月合約）", f"${val:.2f}", f"{fmt_date(date)}（交易日）",
                      status, note, None, "CME WTI期貨（yfinance CL=F，近月合約連續）",
                      "https://www.cmegroup.com/markets/energy/crude-oil/light-sweet-crude/settlements.html")


def build_wti_spot():
    """EIA Cushing WTI現貨(FRED DCOILWTICO鏡像)，跟期貨結算分開列，不混算。"""
    date, val = fred_latest("DCOILWTICO", limit=1)[0]
    status, note = tier(val, [70, 90, 100], [
        ("🟢", "現貨價格溫和"), ("🟡", "距警戒有距離"),
        ("🟠", "接近警戒（>$100）"), ("🔴", "突破警戒（>$100）"),
    ])
    return make_card("WTI原油現貨（EIA Cushing）", f"${val:.2f}", f"{fmt_date(date)}（交易日）",
                      status, note, None, "FRED DCOILWTICO（EIA Cushing WTI現貨價）",
                      "https://fred.stlouisfed.org/series/DCOILWTICO")


def build_initial_claims():
    rows = fred_latest("ICSA", limit=4)
    date, val = rows[0]
    avg4 = sum(v for _, v in rows[:4]) / len(rows[:4])
    status, note = tier(val / 1000, [250, 300, 350], [
        ("🟢", "低於警戒（>25萬）"), ("🟡", "接近警戒（>25萬）"),
        ("🟠", "逼近警戒（>30萬）"), ("🔴", "突破警戒（>35萬）"),
    ])
    return make_card("初領失業救濟金（含四週均值）", f"{val/10000:.1f}萬（四週均值{avg4/10000:.1f}萬）",
                      f"{fmt_date(date)}（週頻）", status, note, None, "FRED ICSA",
                      "https://fred.stlouisfed.org/series/ICSA")


def build_lei():
    """改抓Conference Board官方月報頁面，拿掉FRED USSLIND替代值。"""
    html = http_get("https://www.conference-board.org/topics/us-leading-indicators/")
    m = re.search(r"\(LEI\) for the US (declined|increased) by ([\d.]+)% in (\w+) 2026 to ([\d.]+)", html)
    if not m:
        raise RuntimeError("Conference Board 頁面格式已變更，抓不到LEI數值")
    direction_word, pct, month_name, val_str = m.groups()
    mom_pct = -float(pct) if direction_word == "declined" else float(pct)
    val = float(val_str)
    status, note = tier(mom_pct, [-1.0, -0.3, 0], [
        ("🔴", "月減幅度大，衰退風險升高"), ("🟠", "連續下滑，動能轉弱"),
        ("🟡", "小幅下滑"), ("🟢", "持平或上升，經濟動能良好"),
    ])
    value_text = (f"{val:.1f}（{month_name}月減{abs(mom_pct):.1f}%）" if mom_pct < 0
                  else f"{val:.1f}（{month_name}月增{mom_pct:.1f}%）")
    return make_card("Conference Board LEI（官方）", value_text, f"{month_name}（月頻）",
                      status, note, "down" if mom_pct < 0 else "up",
                      "The Conference Board 官方月報（不再用FRED USSLIND替代）",
                      "https://www.conference-board.org/topics/us-leading-indicators/",
                      threshold_text="依月變動幅度分段，是早報研判；官方3Ds規則(六個月擴散指數≤50"
                                     "且六個月年化成長率<-4.3%)需要擴散指數數字，只在PDF技術附註裡"
                                     "沒有在HTML正文，目前抓不到，不宣稱符合3Ds規則")


# (builder, 預期的指標顯示名稱)：顯示名稱用於失敗時查找上一輪同名卡片做fallback，
# 不能用函式名稱(b.__name__)去配，因為卡片的name欄位是中文顯示名稱，兩者對不上。
LAYER_DEFS = [
    (1, "結構性估值", "市場現在貴不貴？", [
        (build_cape, "CAPE 席勒本益比"),
        (build_buffett_indicator, "美國非金融企業股權/GDP（季頻代理）"),
        (build_taiwan_deviation, "台股年乖離率（TWSE官方收盤）"),
    ]),
    (2, "總體貨幣環境", "資金環境緊不緊？", [
        (build_us10y, "美10年期公債殖利率"),
        (build_fed_rate_cuts, "Fed 利率決策市場定價（CME FedWatch）"),
        (build_dxy, "DXY 美元指數"),
        (build_usdtwd, "美元兌台幣 USD/TWD（央行銀行間收盤）"),
    ]),
    (3, "市場情緒", "市場現在情緒如何？", [
        (build_vix, "VIX 恐慌指數（Cboe官方）"),
        (build_yield_curve, "美債10Y－2Y利差"),
        (build_hy_spread, "高收益債信用利差"),
    ]),
    (4, "實體經濟", "基本面有沒有裂縫？", [
        (build_sahm, "Sahm 法則指標"),
        (build_lei, "Conference Board LEI（官方）"),
        (build_wti, "CME WTI原油期貨結算（近月合約）"),
        (build_wti_spot, "WTI原油現貨（EIA Cushing）"),
        (build_initial_claims, "初領失業救濟金（含四週均值）"),
    ]),
]


def find_prev_card(prev_dashboard, name):
    """
    只在上一輪資料已經是v2 schema(有value/period/direction/confidence等欄位)時
    才拿來當fallback；v1舊schema用的是current/statusText，兩者不相容，直接套用
    會顯示壞掉的None。第一次從v1遷移到v2那一輪，剛好同名的指標(CAPE/美10年期/
    DXY/利差/Sahm等名稱沒改)會踩到這個情況，之後都是v2跑v2就不會再遇到。
    """
    if not prev_dashboard:
        return None
    for layer in prev_dashboard.get("layers", []):
        for ind in layer.get("indicators", []):
            if ind.get("name") == name and "value" in ind and "confidence" in ind:
                return ind
    return None


# builder連續失敗幾輪後，就算有舊值可以沿用，也不該一直算進ok_count/總評——
# 那代表這個數字可能已經過時好幾天甚至好幾週，不是當下市場狀況。連續失敗達到
# 這個輪數就強制降級成灰點，並保留失敗前的燈號在statusBeforeStale方便事後查。
STALE_GREY_AFTER_RUNS = 4


def stale_fallback_card(prev_card, error, now_label):
    """
    builder失敗時沿用的舊卡片，明確標示「這是沿用的舊值」而不是靜默複用。
    baseNote只在第一次失敗時從原本的note欄位取出存起來，之後重複失敗不會把
    警示文字疊加警示文字(baseNote一旦存在就不再被目前的note覆蓋)。
    """
    card = dict(prev_card)
    runs = card.get("staleRuns", 0) + 1
    card["staleRuns"] = runs
    base_note = card.get("baseNote") or card.get("note", "")
    card["baseNote"] = base_note
    card["lastError"] = type(error).__name__
    last_success = card.get("fetchedAt") or "未知"
    card["note"] = (f"⚠️ 本輪抓取失敗，沿用前值（最後成功 {last_success}，已連續{runs}輪）"
                     f"｜{base_note}")
    if runs >= STALE_GREY_AFTER_RUNS and card.get("status") != "⚪":
        card["statusBeforeStale"] = card["status"]
        card["status"] = "⚪"
    return card


def build_manual_card(prev_dashboard):
    prev = find_prev_card(prev_dashboard, MANUAL_INDICATOR_NAME)
    if prev:
        card = dict(prev)
    else:
        card = make_card(MANUAL_INDICATOR_NAME, "<2.0%（多篇報導共識區間估算）", "人工維護",
                          "⚪", "無免費即時精確源，依多源共識標註，非單一精確源", None,
                          "人工彙整（多篇報導共識）", "", "insufficient")
    card["status"] = "⚪"  # 人工維護指標缺同一期/全指數口徑，一律留灰，不納入總評
    return card


def main():
    with open("daily-report.json", "r", encoding="utf-8") as f:
        report = json.load(f)

    prev_dashboard = report.get("riskDashboard") or {}
    now_label = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8))).strftime("%m/%d %H:%M")
    stale_names = []

    new_layers = []
    ok_count = 0
    total_count = 0
    for number, name, question, builders in LAYER_DEFS:
        indicators = []
        for b, expected_name in builders:
            total_count += 1
            try:
                card = b()
                card["fetchedAt"] = now_label
                card["staleRuns"] = 0
                indicators.append(card)
                tag = "✅" if card["status"] != "⚪" else "⚪"
                print(f"{tag} {card['name']} → {card['value']} {card['status']}")
                if card["status"] != "⚪":
                    ok_count += 1
            except Exception as e:
                prev_card = find_prev_card(prev_dashboard, expected_name)
                print(f"❌ {expected_name} 失敗，保留前一輪資料（若有）: {type(e).__name__}")
                if prev_card:
                    card = stale_fallback_card(prev_card, e, now_label)
                    indicators.append(card)
                    stale_names.append(expected_name)
                    if card["status"] != "⚪":
                        ok_count += 1
                else:
                    indicators.append(make_card(expected_name, "錯誤", "—", "⚪", type(e).__name__, None, "—", "",
                                                 "insufficient"))
        new_layers.append({"number": number, "name": name, "question": question, "indicators": indicators})

    # 人工維護指標(S&P500 FCF殖利率)放進第一層最後，跟v1位置一致
    manual_card = build_manual_card(prev_dashboard)
    new_layers[0]["indicators"].append(manual_card)
    total_count += 1

    # 總評只數「已可判讀」的卡片，灰點(資料不足/口徑不符)不計入，避免灰點被
    # 誤當成低風險或拉高/拉低警戒評等。
    counts = {"🔴": 0, "🟠": 0, "🟡": 0, "🟢": 0}
    for layer in new_layers:
        for ind in layer["indicators"]:
            if ind.get("status") in counts:
                counts[ind["status"]] += 1
    # 加最低判讀覆蓋率門檻(至少一半)，避免全灰點(資料不足)被誤判成「正常觀察」。
    # 原本用total_count//2(floor)：total=15時floor(15/2)=7，但7/15=46.7%還不到
    # 一半，卻會通過(7<7為False)。改用2*ok_count>=total_count直接比較，不經過
    # floor/ceil取整誤差。
    if ok_count == 0 or 2 * ok_count < total_count:
        rating = "資料不足，無法研判"
    elif counts["🔴"] >= 4:
        rating = "高度警戒"
    elif counts["🔴"] + counts["🟠"] >= 4:
        rating = "中度警戒"
    else:
        rating = "正常觀察"
    grey_count = total_count - ok_count
    summary_note = (
        f"{rating}：已可判讀{ok_count}項中，🔴{counts['🔴']}項、🟠{counts['🟠']}項、"
        f"🟡{counts['🟡']}項、🟢{counts['🟢']}項；另有{grey_count}項資料不足或口徑不符"
        f"標灰點，不計入本評等，不代表低風險。"
    )
    if stale_names:
        summary_note += f"本輪抓取失敗、沿用前值：{'、'.join(stale_names)}。"

    # .astimezone()不帶參數會轉成執行機器的本地時區(GH Actions runner是UTC非台北)
    # 台灣不實施日光節約，直接用固定UTC+8
    tz_taipei_now = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8)))
    report["riskDashboard"] = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "basedOnLastUpdated": report.get("lastUpdated"),
        "title": "📡 市場風險指標儀表板",
        "asOfTaipei": tz_taipei_now.strftime("%Y/%m/%d %H:%M"),
        "readableCount": ok_count,
        "totalCount": total_count,
        "rating": rating,
        "summaryNote": summary_note,
        "staleIndicators": stale_names,
        "layers": new_layers,
    }

    with open("daily-report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"\n✅ 風險儀表板已更新：已可判讀 {ok_count}/{total_count} 項")


if __name__ == "__main__":
    main()
