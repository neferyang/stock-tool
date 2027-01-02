"""Digest the actual public market and risk snapshot bound to each generated synthesis."""
import hashlib, json
def synthesis_digest(data):
    return hashlib.sha256(json.dumps(
        {'markets':data.get('markets'),'riskDashboard':data.get('riskDashboard')},
        sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False
    ).encode('utf-8')).hexdigest()
