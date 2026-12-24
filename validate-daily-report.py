#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
發布前整體驗收：daily-report.json由多個步驟接力寫出來，任何一步沒exit
非0就可能讓半成品流到正式站。這支腳本在push之前跑結構/健全度檢查，
失敗就exit非0讓workflow在push前停下，保留repo原本已commit的版本。
"""
import json
import re
import sys
from datetime import datetime, timezone

FAIL = []


def fail(msg):
    FAIL.append(msg)


def check_required_keys(data):
    required = [
        'lastUpdated', 'date', 'markets', 'riskDashboard',
        'synthesis', 'keyObservations', 'news', 'marketOverview',
    ]
    for key in required:
        if key not in data or data[key] in (None, '', [], {}):
            fail(f'缺少或空白的必要欄位: {key}')


def check_last_updated(data):
    raw = data.get('lastUpdated')
    if not raw:
        return
    try:
        ts = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        if ts.tzinfo is None:
            # 沒帶時區的字串(fromisoformat仍會解析成功)跟datetime.now(utc)相減
            # 會丟TypeError(offset-naive vs offset-aware)，這是未捕捉的例外、
            # 不是乾淨的驗收失敗——明確視為格式不合格，不要讓它中斷整支腳本。
            fail(f'lastUpdated 沒有帶時區資訊，視為格式不合格: {raw}')
            return
        age_hours = (datetime.now(timezone.utc) - ts).total_seconds() / 3600
    except (ValueError, TypeError, OverflowError) as e:
        fail(f'lastUpdated 格式無法解析: {raw} ({e})')
        return
    # 排程最密的間隔是幾小時一次，age太大代表這次其實沒有真的更新到
    # (例如某個早期步驟失敗但沒讓整個job失敗，沿用了舊的lastUpdated)。
    if age_hours > 12:
        fail(f'lastUpdated距離現在已經{age_hours:.1f}小時，像是沒有真的更新')
    if age_hours < -1:
        fail(f'lastUpdated是未來時間({raw})，時區或系統時間可能有問題')


def check_risk_dashboard(data):
    rd = data.get('riskDashboard') or {}
    layers = rd.get('layers')
    if not isinstance(layers, list) or len(layers) == 0:
        fail('riskDashboard.layers 是空的或格式不對')
        return
    total_indicators = 0
    for layer in layers:
        inds = layer.get('indicators')
        if not isinstance(inds, list):
            fail(f'風險儀表板某一層(layers)的indicators不是陣列: {layer.get("title")}')
            continue
        for ind in inds:
            total_indicators += 1
            if 'name' not in ind or 'status' not in ind:
                fail(f'風險指標卡片缺少name/status欄位: {ind}')
    readable = rd.get('readableCount')
    total = rd.get('totalCount')
    if not isinstance(readable, int) or not isinstance(total, int):
        fail('riskDashboard.readableCount/totalCount不是整數')
    elif readable < 0 or total <= 0 or readable > total:
        fail(f'riskDashboard讀數異常: readableCount={readable}, totalCount={total}')
    if total_indicators > 0 and isinstance(total, int) and total_indicators != total:
        fail(f'riskDashboard.totalCount({total})跟實際卡片數量({total_indicators})對不上')

    # 獨立重算一次rating，不要只信任fetch-risk-dashboard.py自己算出來的值——
    # 這是最後一道防線，就算builder端的評等邏輯以後又出現回歸，這裡也能攔住
    # 「全灰點卻還是正常觀察」這類不一致。跟fetch-risk-dashboard.py main()用
    # 同一套門檻公式。
    if isinstance(readable, int) and isinstance(total, int) and total > 0:
        red = sum(1 for layer in layers for ind in layer.get('indicators', []) if ind.get('status') == '🔴')
        orange = sum(1 for layer in layers for ind in layer.get('indicators', []) if ind.get('status') == '🟠')
        if readable == 0 or 2 * readable < total:
            expected = '資料不足，無法研判'
        elif red >= 4:
            expected = '高度警戒'
        elif red + orange >= 4:
            expected = '中度警戒'
        else:
            expected = '正常觀察'
        actual = rd.get('rating')
        if actual != expected:
            fail(f'riskDashboard.rating獨立重算應為「{expected}」，但欄位值是「{actual}」')


def check_synthesis_freshness(data):
    """綜合研判應該是這一輪才生成的，不是沿用舊版殘留文字。"""
    generated_at = data.get('synthesisGeneratedAt')
    last_updated = data.get('lastUpdated')
    if not generated_at:
        return  # 沒有這個欄位代表還是舊版/人工撰寫流程，check_required_keys已經會抓synthesis是否存在
    if generated_at != last_updated:
        fail(
            f'synthesisGeneratedAt({generated_at})跟lastUpdated({last_updated})不一致，'
            f'疑似綜合研判沒有跟著這一輪實際重新生成'
        )


STALE_YEAR_THRESHOLD_YEARS = 2


def check_no_stale_years(data):
    """掃prose文字欄位(synthesis/markets分析/風險指標期別)裡有沒有過舊年份殘留，
    例如忘記更新、沿用示範資料裡的2020年等陳年日期字串混進正式輸出。"""
    current_year = datetime.now(timezone.utc).year
    threshold_year = current_year - STALE_YEAR_THRESHOLD_YEARS
    pattern = re.compile(r'(?<!\d)(19[0-9]{2}|20[0-9]{2})(?!\d)')

    def scan_text(text, where):
        if 'http://' in text or 'https://' in text:
            return  # URL裡常見年份(文件路徑/報告連結)，排除避免誤判
        for match in pattern.finditer(text):
            year = int(match.group(1))
            if year <= threshold_year:
                fail(f'{where} 內容疑似包含過舊年份({year})：{text[:80]}')
                return  # 同一欄位只報一次，避免洗版

    synthesis = data.get('synthesis')
    if isinstance(synthesis, str):
        scan_text(synthesis, 'synthesis')

    for i, m in enumerate(data.get('markets') or []):
        analysis = m.get('analysis')
        if isinstance(analysis, str):
            scan_text(analysis, f'markets[{i}].analysis')

    rd = data.get('riskDashboard') or {}
    for layer in rd.get('layers') or []:
        for ind in layer.get('indicators') or []:
            period = ind.get('period')
            if isinstance(period, str):
                scan_text(period, f'riskDashboard指標「{ind.get("name")}」的period')


def check_regression_vs_previous(data, prev_path):
    """跟上一個已發布版本比對，抓「這次品質明顯比上次差」的退化。"""
    try:
        with open(prev_path, 'r', encoding='utf-8') as f:
            prev = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return  # 沒有上一版可比對(例如第一次跑)，跳過這項檢查

    prev_rd = prev.get('riskDashboard') or {}
    cur_rd = data.get('riskDashboard') or {}
    prev_readable = prev_rd.get('readableCount')
    cur_readable = cur_rd.get('readableCount')
    if isinstance(prev_readable, int) and isinstance(cur_readable, int) and prev_readable > 0:
        if cur_readable < prev_readable * 0.5:
            fail(
                f'風險儀表板可判讀指標從{prev_readable}項驟降到{cur_readable}項，'
                f'超過一半，疑似大量資料源同時故障，不是單純小幅波動'
            )

    prev_markets = prev.get('markets')
    cur_markets = data.get('markets')
    if isinstance(prev_markets, list) and isinstance(cur_markets, list):
        if len(cur_markets) < len(prev_markets) * 0.5:
            fail(f'markets陣列從{len(prev_markets)}筆驟降到{len(cur_markets)}筆')


def main():
    report_path = sys.argv[1] if len(sys.argv) > 1 else 'daily-report.json'
    prev_path = sys.argv[2] if len(sys.argv) > 2 else None

    try:
        with open(report_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError) as e:
        print(f'❌ 驗收失敗：{report_path} 不是合法的JSON ({e})')
        sys.exit(1)

    check_required_keys(data)
    check_last_updated(data)
    check_risk_dashboard(data)
    check_synthesis_freshness(data)
    check_no_stale_years(data)
    if prev_path:
        check_regression_vs_previous(data, prev_path)

    if FAIL:
        print(f'❌ 整體驗收失敗，共{len(FAIL)}項：')
        for msg in FAIL:
            print(f'  - {msg}')
        print('不會發布這份報告，repo保留上一個已commit的版本。')
        sys.exit(1)

    print('✅ 整體驗收通過，可以發布。')


if __name__ == '__main__':
    main()
