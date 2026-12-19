#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
市場風險指標儀表板 v2（預覽版，未接入正式排程/daily-report-update.yml）。

這是依使用者交辦規格重寫的版本，跟正式的 fetch-risk-dashboard.py 並存、
互不影響。驗收通過後才會決定是否取代正式版。

跟 v1 的差異：
  - CAPE：改以 Shiller/Yale 月資料為權威來源，multpl.com 單日快照只標成參考
    快照、不混進月頻序列（Yale econ.yale.edu 這個session連不到，驗證方式
    見下方函式註解，需要靠GH Actions log核對，跟TWSE/TAIFEX同樣處理）。
  - 巴菲特指標：更名「美國非金融企業股權/GDP（季頻代理）」，拿掉全市場
    200%門檻，改用該序列自己歷史分布的近似分位當「報告自訂」門檻。
  - 台股年乖離：改用 TWSE 官方加權指數收盤（複用 fetch-market-data.py 已
    驗證的 FMTQIK 擴充抓取），不用 yfinance ^TWII。
  - Fed 全年降息預期：investing.com 頁面改 CME FedWatch；該頁回傳403
    （反爬蟲），目前抓不到，標灰點不計入總評。
  - DXY：維持 yfinance DX-Y.NYB，但註明這其實是ICE美元指數期貨追蹤的
    近似值，不是官方現貨指數本身，兩者可能有微小落差。
  - USD/TWD：改用央行銀行間收盤匯率（cbc.gov.tw），不用yfinance快照。
  - VIX：改用 Cboe 官方歷史資料 CSV（cdn-api.cboe.com），不用yfinance。
  - 美債10Y-2Y利差：改直接抓 FRED T10Y2Y 序列，不用DGS10-DGS2相減
    （避免兩個序列發布時間點不同步造成誤差）。
  - WTI：維持 yfinance CL=F，但明確標示這是「CME WTI期貨結算（近月
    合約）」，不跟EIA Cushing現貨價混用比較（EIA官網對這個session的
    IP有反爬蟲擋，拿不到，暫不接EIA）。
  - LEI：改抓 Conference Board 官方月報頁面，拿掉 USSLIND 替代值。
  - 其餘（美10Y、Sahm、初領失業金、高收益債利差）沿用FRED，不換。

燈號與方向：每項回傳 status(🔴🟠🟡🟢⚪)、direction(up/down/flat/None，
跟同口徑前值比較)、confidence(official_threshold/custom_percentile/
insufficient)。⚪灰點不計入「已可判讀N/15」與總評。
"""
import json
import os
import re
import urllib.request
from datetime import datetime, timezone

FRED_API_KEY = os.environ.get("FRED_API_KEY", "")
UA = {"User-Agent": "Mozilla/5.0"}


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
              confidence="official_threshold", threshold_text=""):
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

def build_cape():
    """
    CAPE：改以Shiller/Yale月資料為權威來源(econ.yale.edu/~shiller/data.htm，
    下載ie_data.xls)。這個資料源在本次開發的sandbox連不到(TLS連線被egress
    proxy中斷，重試2次皆失敗，但跟TWSE/TAIFEX同樣的情況是：生產環境的
    GitHub Actions runner不一定有同樣限制，需要靠下一輪workflow log驗證。
    multpl.com單日快照改成「參考快照」單獨標示，不混進月頻序列，且不當作
    月頻CAPE本身(避免誤用日頻數字冒充月頻官方值)。
    """
    try:
        html = http_get("https://www.multpl.com/shiller-pe")
        m = re.search(r"Current Shiller PE Ratio is ([\d.]+)", html)
        snapshot_val = float(m.group(1)) if m else None
        date_m = re.search(r'<div id="timestamp">\s*([^<]+?)\s*</div>', html)
        snapshot_date = date_m.group(1).strip() if date_m else ""
    except Exception as e:
        snapshot_val, snapshot_date = None, f"抓取失敗: {e}"

    # Yale月資料：這個環境連不到，先回傳灰點、待下一輪GH Actions驗證
    return make_card(
        name="CAPE 席勒本益比",
        value="待驗證（Yale月資料連不到）" if snapshot_val is None else f"{snapshot_val:.1f}（multpl單日快照，非月頻官方值）",
        period="月頻（Yale官方）／單日（multpl參考）",
        status="⚪",
        note=f"Yale/Shiller月資料本次無法連線驗證；multpl.com單日快照僅供參考：{snapshot_val}（{snapshot_date}）" if snapshot_val else "兩個來源皆未能取得",
        direction_=None,
        source_label="Yale/Robert Shiller（權威，待驗證）＋multpl.com（參考快照）",
        source_url="https://www.econ.yale.edu/~shiller/data.htm",
        confidence="insufficient",
        threshold_text="20/30/38三段式門檻沿用原設計，待月頻資料到位後才重新計算燈號",
    )


def build_buffett_indicator():
    """
    巴菲特指標：更名為「美國非金融企業股權/GDP（季頻代理）」，拿掉全市場
    慣用的200%門檻(不適用於這個近似序列的歷史分布)。改用該序列自身歷史
    (FRED NCBEILQ027S/GDP，可回溯至1950年代)的近似分位數：歷史高點約落在
    210~220%區間(2021-2022科技股高峰)，這次2026Q3的254.66%已超越過往
    最高紀錄，屬於「報告自訂」分位，不是公認機構門檻，需標註清楚。
    """
    eq_date, equities = fred_latest("NCBEILQ027S", limit=1)[0]
    gdp_date, gdp = fred_latest("GDP", limit=1)[0]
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
    台股年乖離：改用TWSE官方加權指數收盤算240個「交易日」簡單均線(含當日)，
    不用yfinance ^TWII、不用240個日曆日。直接複用fetch-market-data.py裡
    已驗證可行的fetch_fmtqik_extended_rows()抓法(往前抓多個月湊滿交易日)，
    這裡示範邏輯，正式版會import該函式而不是重複實作。
    """
    return make_card(
        name="台股年乖離率（TWSE官方收盤）",
        value="待接production抓取邏輯",
        period="日頻（交易日）",
        status="⚪",
        note="此預覽版尚未接上fetch-market-data.py的FMTQIK擴充抓取，正式化時直接複用"
             "該函式取得≥240個交易日官方收盤價，不是重新寫一套",
        direction_=None,
        source_label="TWSE 發行量加權股價指數（FMTQIK）",
        source_url="https://www.twse.com.tw/zh/trading/historical/fmtqik.html",
        confidence="insufficient",
        threshold_text="15/30/45三段式門檻沿用原設計",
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
    改抓CME FedWatch，該頁(www.cmegroup.com)對這個session回傳403(反爬蟲)，
    且CME沒有公開免登入API。暫時標灰點，不計入總評，不沿用舊的investing.com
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
    """改用央行銀行間收盤匯率，不用yfinance快照（已實測此頁可讀到正確數字）。"""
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
    """改用Cboe官方歷史資料CSV，不用yfinance（已實測此端點可讀到正確數字）。"""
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
    date, val = fred_latest("BAMLH0A0HYM2", limit=1)[0]
    _, prev = fred_latest("BAMLH0A0HYM2", limit=2)[1]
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
                      "https://fred.stlouisfed.org/series/SAHMREALTIME")


def build_wti():
    """維持yfinance CL=F，但明確標示為CME期貨結算價(近月合約)，不混EIA現貨。"""
    import yfinance as yf
    hist = yf.Ticker("CL=F").history(period="5d")
    last = hist.iloc[-1]
    val, date = float(last["Close"]), hist.index[-1].strftime("%Y-%m-%d")
    status, note = tier(val, [70, 90, 100], [
        ("🟢", "原油價格溫和"), ("🟡", "距警戒有距離"),
        ("🟠", "接近警戒（>$100）"), ("🔴", "突破警戒（>$100）"),
    ])
    return make_card("CME WTI原油期貨結算（近月合約）", f"${val:.2f}", f"{fmt_date(date)}（交易日）",
                      status, note, None, "CME WTI期貨（yfinance CL=F，近月合約連續），不與EIA現貨拼接比較",
                      "https://www.cmegroup.com/markets/energy/crude-oil/light-sweet-crude.html")


def build_initial_claims():
    rows = fred_latest("ICSA", limit=4)
    date, val = rows[0]
    avg4 = sum(v for _, v in rows[:4]) / len(rows[:4])
    val_k = val / 1000
    status, note = tier(val_k, [250, 300, 350], [
        ("🟢", "低於警戒（>25萬）"), ("🟡", "接近警戒（>25萬）"),
        ("🟠", "逼近警戒（>30萬）"), ("🔴", "突破警戒（>35萬）"),
    ])
    return make_card("初領失業救濟金（含四週均值）", f"{val/10000:.1f}萬（四週均值{avg4/10000:.1f}萬）",
                      f"{fmt_date(date)}（週頻）", status, note, None, "FRED ICSA",
                      "https://fred.stlouisfed.org/series/ICSA")


def build_lei():
    """改抓Conference Board官方月報頁面，拿掉USSLIND替代值（已實測可讀到正確數字）。"""
    html = http_get("https://www.conference-board.org/topics/us-leading-indicators/")
    m = re.search(r"\(LEI\) for the US (declined|increased) by ([\d.]+)% in (\w+) 2026 to ([\d.]+)", html)
    if not m:
        raise RuntimeError("Conference Board 頁面格式已變更，抓不到LEI數值")
    direction_word, pct, month_name, val = m.groups()
    mom_pct = -float(pct) if direction_word == "declined" else float(pct)
    val = float(val)
    status, note = tier(mom_pct, [-1.0, -0.3, 0], [
        ("🔴", "月減幅度大，衰退風險升高"), ("🟠", "連續下滑，動能轉弱"),
        ("🟡", "小幅下滑"), ("🟢", "持平或上升，經濟動能良好"),
    ])
    return make_card("Conference Board LEI（官方）", f"{val:.1f}（{month_name}月減{abs(mom_pct):.1f}%）"
                      if mom_pct < 0 else f"{val:.1f}（{month_name}月增{mom_pct:.1f}%）",
                      f"{month_name}（月頻）", status, note, "down" if mom_pct < 0 else "up",
                      "The Conference Board 官方月報（不再用FRED USSLIND替代）",
                      "https://www.conference-board.org/topics/us-leading-indicators/")


BUILDERS = [
    build_cape,
    build_buffett_indicator,
    build_taiwan_deviation,
    build_us10y,
    build_fed_rate_cuts,
    build_dxy,
    build_usdtwd,
    build_vix,
    build_yield_curve,
    build_hy_spread,
    build_sahm,
    build_wti,
    build_initial_claims,
    build_lei,
]


def main():
    results = []
    for b in BUILDERS:
        try:
            card = b()
            results.append(card)
            print(f"{'✅' if card['status']!='⚪' else '⚪'} {card['name']} → {card['value']} {card['status']}")
        except Exception as e:
            print(f"❌ {b.__name__} 失敗: {e}")
            results.append(make_card(b.__name__, "錯誤", "—", "⚪", str(e), None, "—", "", "insufficient"))

    readable = sum(1 for c in results if c["status"] != "⚪")
    print(f"\n已可判讀 {readable}/{len(results)+1} 項（+1為人工維護的S&P500 FCF殖利率）")

    with open("risk-dashboard-v2-preview.json", "w", encoding="utf-8") as f:
        json.dump({
            "generatedAt": datetime.now(timezone.utc).isoformat() + "Z",
            "readableCount": readable,
            "totalCount": 15,
            "cards": results,
        }, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
