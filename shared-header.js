// 共用 App Header：股票估價工具／財金報告兩個分頁用同一份程式碼產生
// header + 分頁列，統一配色與排版，之後要調視覺只改這一處。
// v8.17起兩頁合併成同一個index.html的SPA，分頁改成JS切換（見index.html的
// switchTab()），不再整頁跳轉；index_v6_ai.html保留成redirect stub供舊書籤使用。
function renderAppHeader({ containerSelector, activeTab, icon, title, version, subtitle, showProgress }) {
  const tabs = [
    { key: 'valuation', icon: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>', label: '股票估價工具', panel: 'tab-valuation' },
    { key: 'report', icon: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>', label: '財金報告', panel: 'tab-report' },
    { key: 'watchlist', icon: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>', label: '追蹤清單', panel: 'tab-watchlist' },
  ];

  // role="tab"/aria-selected：原本純用 onclick+style 切換視覺狀態，螢幕報讀器完全
  // 聽不到分頁切換，加上標準 ARIA tab pattern 讓輔助科技使用者也能感知目前在哪一頁。
  const tabsHtml = tabs.map(t => {
    const active = t.key === activeTab;
    const hoverAttrs = active ? '' : ` onmouseover="this.style.color='var(--text)';this.style.background='#fff'" onmouseout="this.style.color='var(--muted)';this.style.background='#f9fafb'"`;
    return `<a href="#${t.key}" data-tab-link="${t.key}" role="tab" aria-selected="${active}" aria-controls="${t.panel}" onclick="event.preventDefault();switchTab('${t.key}')" style="flex:1;padding:14px 20px;text-decoration:none;color:${active ? 'var(--text)' : 'var(--muted)'};font-weight:600;border-bottom:3px solid ${active ? 'var(--accent)' : 'transparent'};background:${active ? '#fff' : '#f9fafb'};text-align:center;display:flex;align-items:center;justify-content:center;gap:8px;transition:all .3s;"${hoverAttrs}>${t.icon} ${t.label}</a>`;
  }).join('');

  const progressHtml = showProgress ? `
    <div style="margin-top:12px;font-size:0.85rem;color:rgba(255,255,255,0.8);display:flex;gap:1rem;flex-wrap:wrap;align-items:center;">
      <span>財務數據收錄：</span>
      <span style="background:rgba(255,255,255,0.15);padding:4px 10px;border-radius:8px;font-weight:600;">
        <span id="update-count-real">0</span>/<span id="update-count-total">0</span> 家公司
      </span>
    </div>` : '';

  const container = document.querySelector(containerSelector);
  if (!container) return;
  container.innerHTML = `
<div class="header">
  <div class="header-content">
    <h1><img src="header-icon.png" alt="" style="width:1.8em;height:1.8em;vertical-align:-0.5em;margin-right:8px;"> ${title} <span class="vsub">v${version}</span></h1>
    <p class="sub">${subtitle}</p>
    ${progressHtml}
  </div>
</div>
<div role="tablist" style="display:flex;gap:0;border-bottom:2px solid var(--border);margin-bottom:20px;">
  ${tabsHtml}
</div>`;
}
