"""Shared modern UI shell (header, navigation, CSS tokens) for Phone Media pages."""
import time

BASE_CSS = """
*{box-sizing:border-box}
:root{
  --bg:#f2f5fa;--card:#ffffff;--ink:#152033;--muted:#5b6b82;--border:#dce2ec;
  --accent:#2454a8;--accent-hover:#1a4287;--accent-soft:#eef3fc;
  --ok-bg:#dcfce7;--ok-ink:#166534;--warn-bg:#fef3c7;--warn-ink:#92400e;
  --bad-bg:#fee2e2;--bad-ink:#991b1b;--off-bg:#e8edf5;--off-ink:#475569;
}
body{margin:0;font:15px/1.5 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;background:var(--bg);color:var(--ink)}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.pm-header{position:sticky;top:0;z-index:30;background:#fff;border-bottom:1px solid var(--border);box-shadow:0 1px 4px rgba(15,23,42,.04)}
.pm-header-inner{max-width:1240px;margin:0 auto;padding:12px 20px;display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}
.pm-brand{display:flex;align-items:center;gap:10px}
.pm-brand-title{font-size:1.15rem;font-weight:800;letter-spacing:-.02em;color:var(--ink)}
.pm-brand-sub{font-size:.78rem;color:var(--muted);background:var(--off-bg);padding:2px 8px;border-radius:999px;font-weight:600}
.pm-nav{display:flex;align-items:center;gap:4px;flex-wrap:wrap}
.pm-nav a{font-size:.86rem;font-weight:600;color:var(--muted);padding:6px 11px;border-radius:9px;text-decoration:none;transition:background .12s,color .12s}
.pm-nav a:hover{background:var(--off-bg);color:var(--ink);text-decoration:none}
.pm-nav a.active{background:var(--ink);color:#fff}
.pm-wrap{max-width:1240px;margin:0 auto;padding:20px 20px 80px}
.pm-card{background:var(--card);border:1px solid var(--border);border-radius:14px;padding:18px 20px;margin-bottom:14px;box-shadow:0 1px 2px rgba(15,23,42,.03)}
.pm-card h2{margin:0 0 6px;font-size:1.08rem;letter-spacing:-.01em}
.pm-card h3{margin:12px 0 6px;font-size:.95rem}
.pm-muted{color:var(--muted);font-size:.88rem;margin:4px 0}
.pm-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:14px}
.pm-kpi{background:var(--card);border:1px solid var(--border);border-radius:14px;padding:16px 18px}
.pm-kpi-label{font-size:.78rem;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.pm-kpi-value{font-size:1.55rem;font-weight:800;letter-spacing:-.02em;margin:4px 0 2px;line-height:1.15}
.pm-kpi-sub{font-size:.82rem;color:var(--muted)}
.pm-grid-2{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px;margin-bottom:14px}
.pm-hero-card{display:flex;flex-direction:column;justify-content:space-between;gap:12px;margin-bottom:0}
.pm-hero-card.featured{background:linear-gradient(135deg,#ffffff 0%,#f0f5ff 100%);border-color:#c6d7f5}
.pm-btn,button{font:inherit;font-size:.88rem;font-weight:600;display:inline-flex;align-items:center;justify-content:center;gap:6px;padding:8px 14px;border-radius:9px;border:1px solid #c7d2e4;background:#fff;color:var(--ink);cursor:pointer;text-decoration:none;transition:background .12s,border-color .12s}
.pm-btn:hover,button:hover{background:var(--off-bg);text-decoration:none}
.pm-btn.primary,button.primary{background:var(--accent);border-color:var(--accent);color:#fff}
.pm-btn.primary:hover,button.primary:hover{background:var(--accent-hover)}
.pm-btn.danger,button.danger{background:var(--bad-bg);border-color:#f5c2c7;color:var(--bad-ink)}
.pm-btn.danger:hover,button.danger:hover{background:#fcd2d6}
button:disabled{opacity:.5;cursor:not-allowed}
.pm-pill{display:inline-flex;align-items:center;gap:5px;font-size:.76rem;font-weight:700;padding:3px 9px;border-radius:999px;white-space:nowrap}
.pm-pill.ok{background:var(--ok-bg);color:var(--ok-ink)}
.pm-pill.warn{background:var(--warn-bg);color:var(--warn-ink)}
.pm-pill.bad{background:var(--bad-bg);color:var(--bad-ink)}
.pm-pill.off{background:var(--off-bg);color:var(--off-ink)}
.pm-pill.info{background:var(--accent-soft);color:var(--accent)}
.pm-bar{width:100%;height:10px;border-radius:999px;overflow:hidden;appearance:none;background:var(--off-bg);border:none;margin:6px 0}
.pm-bar::-webkit-progress-bar{background:var(--off-bg);border-radius:999px}
.pm-bar::-webkit-progress-value{background:var(--accent);border-radius:999px}
.pm-device{border:1px solid var(--border);border-radius:12px;padding:14px 16px;margin-top:10px;background:#fafcff}
.pm-device.latest{border-color:#b9cef2;background:#f5f8ff}
.pm-device-head{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px}
.pm-chips{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 10px}
.pm-chip{display:inline-flex;align-items:center;gap:5px;padding:5px 10px;border:1px solid #c7d2e4;border-radius:999px;background:#fff;font-size:.82rem;font-weight:600;cursor:pointer;user-select:none}
.pm-chip input{margin:0;accent-color:var(--accent)}
.pm-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:8px}
.pm-tabs{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 14px}
.pm-tabs a{font-size:.84rem;font-weight:600;padding:6px 12px;border-radius:999px;background:#fff;border:1px solid var(--border);color:var(--muted);text-decoration:none}
.pm-tabs a:hover{background:var(--off-bg);color:var(--ink)}
.pm-tabs a.active{background:var(--accent);border-color:var(--accent);color:#fff}
details.pm-card{padding:0}
details.pm-card>summary{padding:14px 18px;font-weight:700;cursor:pointer;list-style:none;display:flex;align-items:center;justify-content:space-between}
details.pm-card>summary::-webkit-details-marker{display:none}
details.pm-card>summary::after{content:'+';font-size:1.15rem;color:var(--accent)}
details.pm-card[open]>summary::after{content:'−'}
details.pm-card[open]>summary{border-bottom:1px solid var(--border)}
details.pm-card>.pm-body{padding:16px 18px}
input:not([type=checkbox]):not([type=radio]),select{font:inherit;font-size:.9rem;padding:8px 11px;border:1px solid #c7d2e4;border-radius:9px;background:#fff;color:var(--ink);max-width:100%}
.pm-list{list-style:none;padding:0;margin:0}
.pm-list>li{background:#fff;border:1px solid var(--border);border-radius:12px;padding:14px 16px;margin-bottom:10px}
.pm-filter-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0}
code{font-size:.82rem;background:var(--off-bg);padding:2px 6px;border-radius:5px;overflow-wrap:anywhere}
img{max-width:100%;height:auto;border-radius:8px}
pre{background:#0f172a;color:#e2e8f0;padding:12px 14px;border-radius:10px;overflow:auto;font-size:.82rem}
pre:empty{display:none}
"""


def render_nav(active='overview'):
    items = [
        ('overview', 'Overview', '/phone-media'),
        ('smart', 'Smart Review', '/phone-media/smart-review'),
        ('scan', 'AI Scan Progress', '/phone-media/usb-review'),
        ('similar', 'Similar', '/phone-media/similar'),
        ('dates', 'Dates', '/phone-media/dates'),
        ('events', 'Events', '/phone-media/events'),
        ('groups', 'AI Groups', '/phone-media/ai-groups'),
        ('tech', 'Technical', '/phone-media/candidates'),
    ]
    links = ''.join(
        f"<a href='{href}' class='{'active' if key == active else ''}'>{label}</a>"
        for key, label, href in items
    )
    return (
        "<header class='pm-header'><div class='pm-header-inner'>"
        "<div class='pm-brand'>"
        "<a href='/phone-media' style='text-decoration:none'><span class='pm-brand-title'>Phone Media</span></a>"
        "<span class='pm-brand-sub'>Content Studio</span>"
        "</div>"
        f"<nav class='pm-nav' aria-label='Phone Media navigation'>{links}</nav>"
        "</div></header>"
    )


def time_ago(ts):
    if not ts:
        return 'Never'
    delta = max(0, int(time.time() - ts))
    if delta < 15:
        return 'Just now'
    if delta < 60:
        return f'{delta}s ago'
    if delta < 3600:
        return f'{delta // 60}m ago'
    if delta < 86400:
        return f'{delta // 3600}h ago'
    return f'{delta // 86400}d ago'
