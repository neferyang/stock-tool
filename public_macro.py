"""Public-only structured macroeconomic records; never publish private prose or document metadata."""
from datetime import date, datetime
import re
from urllib.parse import urlsplit

# Exact known indicator names, unit-only numeric values, dated periods, public HTTPS sources.
# Unknown formats fail closed instead of guessing from free text in the private document.
NAMES = {
    'Shiller CAPE', 'CAPE', '席勒本益比', '巴菲特指標', '美股總市值/GDP',
    'S&P 500 自由現金流殖利率', 'S&P 500 FCF Yield', '台股240日乖離',
    '台股 240 日乖離', '美國10年期公債殖利率', '美國 10 年期公債殖利率',
    '美國10年期公債', '美10Y', 'FedWatch', 'Fed 利率', 'DXY', '美元指數',
    'USD/TWD', '美元兌新台幣', 'VIX', '10Y-2Y', '10Y–2Y', '10Y-3M',
    '高收益債利差', 'HY OAS', 'Sahm Rule', 'Sahm', 'LEI', '領先經濟指標',
    'WTI', 'WTI 原油', 'WTI現貨', 'WTI期貨', '初領失業救濟金', '首次申領失業救濟金',
    'PCE', '核心PCE', '核心 PCE', 'CPI', 'GDP', '台灣外銷訂單', '工業生產',
    'AAII', 'AAII 情緒', '美國初領失業救濟金',
}
HOSTS = {
    'fred.stlouisfed.org','www.federalreserve.gov','www.bea.gov','www.bls.gov',
    'www.dol.gov','www.cmegroup.com','www.ice.com','www.cboe.com','www.eia.gov',
    'www.conference-board.org','www.twse.com.tw','www.taifex.com.tw','www.cbc.gov.tw',
    'www.moea.gov.tw','www.stat.gov.tw','www.dgbas.gov.tw','www.aaii.com',
    'www.econ.yale.edu','shillerdata.com','www.shillerdata.com','www.spglobal.com',
}
VALUE = re.compile(r'[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*(?:%|％|倍|兆|億|萬|美元|點|bps|bp|pp|百分點|萬人|人|年))?')
PERIOD = re.compile(r'\d{4}(?:-\d{2}(?:-\d{2})?|/\d{1,2}(?:/\d{1,2})?|[- ]?Q[1-4]|年(?:[1-4]季|\d{1,2}月(?:\d{1,2}日)?)?)?', re.I)
ROW_KEYS = {'name', 'value', 'period', 'publishedDate', 'sourceUrl'}


def public_url(value):
    if not isinstance(value, str) or len(value)>250 or any(c.isspace() for c in value):
        return False
    try:
        u = urlsplit(value)
        # Queries/fragments may contain access credentials or private document references.
        return (u.scheme == 'https' and u.hostname in HOSTS and u.netloc == u.hostname
                and not u.query and not u.fragment and not u.username and not u.password
                and bool(u.path) and re.fullmatch(r'/[A-Za-z0-9._/-]*', u.path) is not None)
    except ValueError:
        return False


def valid_row(row):
    if not isinstance(row, dict) or set(row) != ROW_KEYS:
        return False
    n,v,p,d,u = (row[k] for k in ('name','value','period','publishedDate','sourceUrl'))
    if not all(isinstance(x,str) for x in (n,v,p,d,u)):
        return False
    try:
        pub = date.fromisoformat(d)
    except ValueError:
        return False
    return (n in NAMES and len(v)<=30 and VALUE.fullmatch(v) is not None
            and len(p)<=20 and PERIOD.fullmatch(p) is not None
            and pub.year>=2000 and d==pub.isoformat() and public_url(u))


def parse_public_rows(paragraphs):
    rows=[]
    for paragraph in paragraphs:
        # Exactly the specified delimited schema, no coercion of notes to public data.
        parts=[x.strip() for x in re.split(r'[｜|]', paragraph)]
        if len(parts) not in (5,6):
            continue
        row=dict(zip(('name','value','period','publishedDate','sourceUrl'),parts[:5]))
        # Only verified official-source category; omit untrusted optional news URL.
        if valid_row(row):
            rows.append(row)
    return rows


def valid_public_macro(obj):
    if obj is None:
        return True
    if not isinstance(obj,dict) or set(obj)!={'fetchedAt','structured'}:
        return False
    try:
        stamp=datetime.fromisoformat(obj['fetchedAt'].replace('Z','+00:00'))
        if stamp.tzinfo is None:
            return False
    except (ValueError,AttributeError,TypeError):
        return False
    return isinstance(obj['structured'],list) and all(valid_row(row) for row in obj['structured'])
