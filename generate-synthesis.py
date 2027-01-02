#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成「綜合研判」(daily-report.json 的 synthesis 欄位)。排在
fetch-risk-dashboard.py之後跑，讀這一輪已更新的daily-report.json本身，
確保引用的riskDashboard/markets數字跟畫面上其他卡片同一個資料快照。
跟generate-news-highlights.py同一套防呆：Gemini不可用或解析失敗時，
改用規則式備援(只組合已知真實數字，不生成新的判斷性文字)。
"""
import json
import os
import re
import sys
import urllib.error
from datetime import datetime, timezone
from report_provenance import synthesis_digest

if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', '')
GEMINI_MODEL = os.environ.get('GEMINI_MODEL', 'gemini-flash-latest')


def call_gemini(prompt):
    """跟generate-news-highlights.py/generate-market-analysis.py同一套Gemini呼叫方式。"""
    import urllib.request
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}'

    def _request(with_thinking_config):
        generation_config = {'maxOutputTokens': 1024, 'temperature': 0.3}
        if with_thinking_config:
            generation_config['thinkingConfig'] = {'thinkingBudget': 0}
        body = json.dumps({
            'contents': [{'parts': [{'text': prompt}]}],
            'generationConfig': generation_config,
        }).encode('utf-8')
        req = urllib.request.Request(url, data=body, headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read().decode('utf-8'))
        return result['candidates'][0]['content']['parts'][0]['text']

    try:
        return _request(True)
    except urllib.error.HTTPError as e:
        if e.code == 400:
            return _request(False)
        raise


def build_rule_based_synthesis(risk_dashboard, markets):
    """規則式備援：只組合已經存在的真實數字，不生成新的判斷性敘述。"""
    rating = risk_dashboard.get('rating', '資料不足，無法研判')
    summary_note = risk_dashboard.get('summaryNote', '')

    red_names = []
    for layer in risk_dashboard.get('layers', []):
        for ind in layer.get('indicators', []):
            if ind.get('status') in ('🔴', '🟠'):
                red_names.append(ind.get('name', ''))

    parts = [f'風險儀表板評等：{rating}。']
    if red_names:
        parts.append('達警戒/升溫等級的指標：' + '、'.join(red_names[:6]) + '。')
    if summary_note:
        parts.append(summary_note)

    if markets:
        first = markets[0]
        if first.get('analysis'):
            parts.append(first['analysis'])

    return ' '.join(parts)[:400]


def main():
    print('\n=== 生成綜合研判 ===\n')
    with open('daily-report.json', 'r', encoding='utf-8') as f:
        data = json.load(f)

    risk_dashboard = data.get('riskDashboard') or {}
    markets = data.get('markets') or []

    fallback = build_rule_based_synthesis(risk_dashboard, markets)

    if not GEMINI_API_KEY:
        print('⚠️ GEMINI_API_KEY 未設定，綜合研判改用規則式備援')
        data['synthesis'] = fallback
        data['synthesisBasedOnLastUpdated'] = data.get('lastUpdated')
        data['synthesisMethod'] = 'rule_based'
    else:
        indicator_lines = []
        for layer in risk_dashboard.get('layers', []):
            for ind in layer.get('indicators', []):
                indicator_lines.append(
                    f"- {ind.get('name','')}：{ind.get('value','')}（{ind.get('status','')}，{ind.get('note','')}）"
                )
        market_lines = []
        for m in markets:
            market_lines.append(f"- {m.get('name','')}：{m.get('analysis','')}")

        prompt = (
            '你是財經編輯，請根據以下「真實風險指標數據」與「真實市場總覽」，撰寫一段'
            '150~250字的繁體中文「綜合研判」，作為每日財金報告的總結。\n\n'
            '規則：\n'
            '- 只能引用下方資料裡出現過的數字、名稱、狀態，嚴禁捏造未提及的具體數字\n'
            '- 語氣精煉直白，不用敬語，不要條列，寫成一段連貫文字\n'
            '- 內容優先點出風險儀表板裡達到警戒(🔴)或升溫(🟠)等級的指標，其次是市場總覽裡'
            '值得注意的走勢\n\n'
            f"風險儀表板評等：{risk_dashboard.get('rating','')}\n"
            f"風險指標：\n" + '\n'.join(indicator_lines) + '\n\n'
            f"市場總覽：\n" + '\n'.join(market_lines) + '\n\n'
            '請直接輸出研判內文，不要加任何標題、前言或說明文字。'
        )

        try:
            raw = call_gemini(prompt)
            text = re.sub(r'^```\w*|```$', '', raw.strip(), flags=re.MULTILINE).strip()
            if len(text) < 20:
                raise ValueError('Gemini輸出過短，疑似失敗')
            data['synthesis'] = text[:500]
            data['synthesisBasedOnLastUpdated'] = data.get('lastUpdated')
            data['synthesisMethod'] = 'gemini'
            print('✅ Gemini 產生綜合研判')
        except Exception as e:
            print('⚠️ 綜合研判 Gemini 失敗（改用規則式備援）')
            data['synthesis'] = fallback
            data['synthesisBasedOnLastUpdated'] = data.get('lastUpdated')
            data['synthesisMethod'] = 'rule_based'

    data['synthesisGeneratedAt'] = datetime.now(timezone.utc).isoformat()
    data['synthesisInputDigest'] = synthesis_digest(data)
    with open('daily-report.json', 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"\n✅ 完成！synthesis方法：{data['synthesisMethod']}")
    print(f"   內容：{data['synthesis'][:80]}...")


if __name__ == '__main__':
    main()
