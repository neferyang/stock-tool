#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
排程的最後一道整體驗收：daily-report.json 是由fetch-market-data.py→
generate-market-analysis.py→generate-news-highlights.py→update-daily-report.js→
fetch-risk-dashboard.py五個步驟接力寫出來的。任何一步如果吞掉例外、沒有
exit非0，就會讓一份結構不完整或品質異常下滑的JSON被後面的push步驟原封
不動地發布到正式站——各步驟之間沒有「這份檔案整體夠不夠格發布」的把關。

這支腳本在push之前跑，只做結構/基本健全度檢查，不是驗證每個數字的
正確性(那是各builder自己的職責)。檢查不過，exit非0讓workflow在push
步驟前就停下來，保留repo裡原本已commit的版本，不會把半成品發布出去。
"""
import json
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
    except ValueError:
        fail(f'lastUpdated 格式無法解析: {raw}')
        return
    age_hours = (datetime.now(timezone.utc) - ts).total_seconds() / 3600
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
