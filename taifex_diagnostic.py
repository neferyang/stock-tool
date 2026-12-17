#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TAIFEX診斷腳本（一次性，不接入正式財金報告流程）

目的：用無頭瀏覽器實際打開TAIFEX查詢頁，把頁面發出的JSON/CSV類網路請求、
以及渲染後的HTML記錄下來，讓人讀log後才能寫出真正可用的解析邏輯——
sandbox連不到taifex.com.tw，純猜GET參數組合已經試過兩次都失敗(回傳HTML
查詢頁不是資料)，這次先偵查頁面實際結構，不是直接猜最終答案。

跑法：只能在GitHub Actions(有網路)跑，用taifex-diagnostic.yml手動觸發，
輸出全部印到workflow log，不寫入任何正式資料檔案。
"""
import json
import requests
from playwright.sync_api import sync_playwright

TARGETS = [
    'https://www.taifex.com.tw/cht/3/futContractsDate',   # 三大法人期貨未平倉查詢頁
]


def test_plain_requests(url):
    """
    第一輪發現futContractsDate是伺服器端直接渲染表格(不需要JS)，驗證純requests
    能不能拿到一樣的表格內容，如果可以就不用在正式排程裡背Playwright的重量。
    """
    print(f'\n---------- plain requests: {url} ----------')
    try:
        r = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=20)
        r.raise_for_status()
        text = r.text
        print(f'[DEBUG] plain requests HTML長度: {len(text)}')
        has_table = '臺股期貨' in text and '外資' in text
        print(f'[DEBUG] plain requests HTML是否含「臺股期貨」+「外資」關鍵字: {has_table}')
        if has_table:
            idx = text.find('臺股期貨')
            print(f'[DEBUG] plain requests 關鍵字附近內容(前後1000字): {text[max(0,idx-500):idx+1500]}')
    except Exception as e:
        print(f'[ERROR] plain requests失敗: {e}')


def diagnose(url):
    print(f'\n========== {url} ==========')
    logged_responses = []

    def on_response(response):
        try:
            ct = response.headers.get('content-type', '')
            if any(k in ct for k in ('json', 'csv', 'text/plain')) and 'taifex' in response.url:
                body_preview = ''
                try:
                    body_preview = response.text()[:500]
                except Exception as e:
                    body_preview = f'(無法讀取body: {e})'
                logged_responses.append({
                    'url': response.url,
                    'status': response.status,
                    'content_type': ct,
                    'body_preview': body_preview,
                })
        except Exception:
            pass

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.on('response', on_response)
            page.goto(url, timeout=30000, wait_until='networkidle')

            # 嘗試找查詢/送出按鈕並點擊一次，看看預設查詢結果或是否需要手動觸發查詢
            try:
                btn = page.locator('input[type=submit], button:has-text("查詢")').first
                if btn.count() > 0:
                    btn.click(timeout=5000)
                    page.wait_for_load_state('networkidle', timeout=15000)
            except Exception as e:
                print(f'[DEBUG] 找查詢按鈕/點擊失敗(可能頁面載入時已預設顯示資料): {e}')

            html = page.content()
            print(f'[DEBUG] 頁面HTML長度: {len(html)}')

            # 找頁面上是否有表格，印出完整文字內容(第一輪只印500字被截斷，這次要看全部)
            tables = page.locator('table')
            n = tables.count()
            print(f'[DEBUG] 頁面表格數量: {n}')
            for i in range(min(n, 3)):
                try:
                    text = tables.nth(i).inner_text()
                    print(f'[DEBUG] 表格{i}完整內容: {text}')
                except Exception as e:
                    print(f'[DEBUG] 表格{i}讀取失敗: {e}')

            browser.close()
    except Exception as e:
        print(f'[ERROR] {url} 診斷失敗: {e}')

    print(f'[DEBUG] 攔截到的JSON/CSV類回應數量: {len(logged_responses)}')
    for r in logged_responses:
        print(f'[DEBUG] 回應: {json.dumps(r, ensure_ascii=False)[:1000]}')


def main():
    for url in TARGETS:
        test_plain_requests(url)
        diagnose(url)


if __name__ == '__main__':
    main()
