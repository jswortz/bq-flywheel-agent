"""Branded A2UI screen builder for the BQ Flywheel failure-cluster dashboard.

Mirrors geap-tour/app/ui_builder.py (party-store-ge-a2ui pattern): one self-contained,
Google-Cloud-styled HTML panel (inline SVG, no external JS) rendered to a hosted PNG that GE
shows via the native A2UI ``Image`` component (GE does not render inline WebFrameSrcdoc HTML
live). ``build_flywheel_command`` wraps it as an A2UI v0.8 command list; the executor tags each
message as a DataPart ``mimeType=application/json+a2ui``.
"""

from __future__ import annotations

import hashlib
import html
import os
from typing import List

from app.report_data import load_report, metric_summary, recommendation_for

# --- Google Cloud theme ----------------------------------------------------
BLUE = "#1a73e8"
BLUE_D = "#1967d2"
INK = "#202124"
MUTED = "#5f6368"
OK = "#137333"
RED = "#d93025"
AMBER = "#f29900"

# GEAP taxonomy category → accent color
CAT_COLOR = {
    "Hallucination": "#d93025",
    "Tool Calling": "#1a73e8",
    "Tool Quality": "#f29900",
    "Tool Output Handling": "#9334e6",
    "Instruction Following": "#12805c",
}


def _catcolor(cat: str) -> str:
    return CAT_COLOR.get(cat, MUTED)


def _freq_chart_svg(clusters: list[dict], w: int = 760, h: int = 220) -> str:
    if not clusters:
        return "<svg viewBox='0 0 760 220'></svg>"
    pad_l, pad_r, pad_t, pad_b = 44, 16, 16, 54
    plot_w, plot_h = w - pad_l - pad_r, h - pad_t - pad_b
    fmax = max(c["frequency"] for c in clusters) or 1
    n = len(clusters)
    gap = 20
    bw = (plot_w - gap * (n - 1)) / n
    bars = ""
    for i, c in enumerate(clusters):
        x = pad_l + i * (bw + gap)
        bh = plot_h * (c["frequency"] / fmax)
        y = pad_t + plot_h - bh
        col = _catcolor(c["category"])
        bars += (
            f"<rect x='{x:.1f}' y='{y:.1f}' width='{bw:.1f}' height='{bh:.1f}' rx='6' fill='{col}'/>"
            f"<text x='{x + bw / 2:.1f}' y='{y - 6:.1f}' text-anchor='middle' font-size='13' "
            f"font-weight='700' fill='{INK}'>{c['frequency']}</text>"
            f"<text x='{x + bw / 2:.1f}' y='{pad_t + plot_h + 18:.1f}' text-anchor='middle' "
            f"font-size='11' font-weight='700' fill='{col}'>{html.escape(c['cluster_id'])}</text>"
            f"<text x='{x + bw / 2:.1f}' y='{pad_t + plot_h + 34:.1f}' text-anchor='middle' "
            f"font-size='10' fill='{MUTED}'>{html.escape(c['category'][:18])}</text>"
        )
    return (
        f"<svg width='100%' viewBox='0 0 {w} {h}' font-family='Roboto,Inter,sans-serif'>"
        f"{bars}</svg>"
    )


def _kpi(lab: str, val: str, foot: str, accent: str = BLUE, win: bool = False) -> str:
    top = OK if win else accent
    vcol = f"color:{OK}" if win else ""
    return (
        f"<div class='kpi' style='border-top-color:{top}'>"
        f"<div class='lab'>{html.escape(lab)}</div>"
        f"<div class='val' style='{vcol}'>{html.escape(val)}</div>"
        f"<div class='foot'>{html.escape(foot)}</div></div>"
    )


def _metric_rows(report: dict) -> str:
    rows = ""
    for m in metric_summary(report):
        pr = m["pass_rate"]
        col = OK if pr >= 0.7 else (AMBER if pr >= 0.4 else RED)
        rows += (
            f"<tr><td class='mono'>{html.escape(m['metric'])}</td>"
            f"<td class='money'>{m['mean']:.3f}</td>"
            f"<td class='money' style='color:{col};font-weight:700'>{pr:.0%}</td></tr>"
        )
    return rows


def _cluster_cards(report: dict) -> str:
    cards = ""
    for c in report.get("failure_clusters", []):
        col = _catcolor(c["category"])
        rec = recommendation_for(report, c["cluster_id"]) or {}
        exemplars = ", ".join(html.escape(t) for t in c.get("exemplar_trace_ids", [])[:4])
        cards += f"""<div class='card' style='border-left:5px solid {col}'>
      <div class='chead'>
        <span class='cid' style='color:{col}'>{html.escape(c["cluster_id"])}</span>
        <span class='ctitle'>{html.escape(c["title"])}</span>
        <span class='freq' style='background:{col}1a;color:{col}'>{c["frequency"]}×</span>
      </div>
      <div class='meta'>
        <span class='chip' style='background:{col}14;color:{col}'>{html.escape(c["category"])}</span>
        <span class='chip ghost'>loss: {html.escape(c.get("loss_pattern", ""))}</span>
        <span class='chip ghost'>{html.escape(c.get("failure_mode", ""))}</span>
      </div>
      <div class='rc'><b>Root cause:</b> {html.escape(c.get("root_cause", ""))}</div>
      <div class='ex'><b>Exemplars:</b> <span class='mono'>{exemplars}</span></div>
      <div class='fix'><b>Fix ({html.escape(rec.get("action_type", "N/A"))}):</b>
        {html.escape(rec.get("title", ""))}</div>
    </div>"""
    return cards


def build_flywheel_html(report: dict | None = None) -> str:
    report = report or load_report()
    total = report.get("total_traces_analyzed", 0)
    degraded = report.get("degraded_traces_count", 0)
    avg = report.get("average_composite_score", 0.0)
    clusters = report.get("failure_clusters", [])
    health = "HEALTHY" if degraded == 0 else "ACTION REQUIRED"
    return f"""<!doctype html><html><head><meta charset='utf-8'>
<meta name='viewport' content='width=device-width, initial-scale=1'>
<link href='https://fonts.googleapis.com/css2?family=Google+Sans:wght@500;700&family=Roboto:wght@400;500;700&family=Roboto+Mono&display=swap' rel='stylesheet'>
<style>
*{{box-sizing:border-box}} html,body{{margin:0;background:#f8f9fa;color:{INK};
font-family:'Roboto',-apple-system,Segoe UI,sans-serif;-webkit-font-smoothing:antialiased}}
.wrap{{max-width:840px;margin:0 auto;padding:18px}}
.hero{{background:linear-gradient(120deg,#1a73e8 0%,#1967d2 60%,#174ea6 100%);color:#fff;
border-radius:16px;padding:18px 22px;box-shadow:0 12px 30px -14px rgba(26,115,232,.55)}}
.hero .chip{{font-family:'Google Sans';font-weight:700;font-size:12px;background:rgba(255,255,255,.22);
padding:4px 11px;border-radius:8px;letter-spacing:.04em}}
.hero h1{{font-family:'Google Sans';font-weight:700;font-size:22px;margin:10px 0 3px}}
.hero .sub{{font-size:13px;opacity:.95}}
.kpis{{display:flex;gap:12px;margin:14px 0}}
.kpi{{flex:1;background:#fff;border:1px solid #eceff5;border-top:3px solid {BLUE};border-radius:12px;
padding:12px 14px;box-shadow:0 6px 18px -12px rgba(16,24,40,.25)}}
.kpi .lab{{font-size:10px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:{MUTED}}}
.kpi .val{{font-family:'Google Sans';font-weight:700;font-size:26px;margin-top:5px;line-height:1}}
.kpi .foot{{font-size:11px;color:{MUTED};margin-top:4px}}
.card2{{background:#fff;border:1px solid #eceff5;border-radius:14px;padding:14px 16px;margin:14px 0;
box-shadow:0 8px 24px -16px rgba(16,24,40,.3)}}
.card2 h2{{font-family:'Google Sans';font-weight:700;font-size:14px;margin:0 0 10px;
padding-left:9px;border-left:4px solid {BLUE}}}
table{{width:100%;border-collapse:collapse;font-size:12.5px}}
th{{text-align:left;color:{MUTED};font-weight:500;font-size:11px;text-transform:uppercase;
letter-spacing:.03em;padding:6px 8px;border-bottom:2px solid #eceff5}}
td{{padding:7px 8px;border-bottom:1px solid #f1f3f4}}
td.money{{text-align:right;font-variant-numeric:tabular-nums}}
.mono{{font-family:'Roboto Mono',monospace;font-size:11.5px;color:#3c4043}}
.card{{background:#fff;border:1px solid #eceff5;border-radius:12px;padding:12px 14px;margin:10px 0;
box-shadow:0 6px 18px -14px rgba(16,24,40,.3)}}
.chead{{display:flex;align-items:center;gap:9px;margin-bottom:7px}}
.cid{{font-family:'Google Sans';font-weight:700;font-size:14px}}
.ctitle{{font-weight:700;font-size:14px;flex:1}}
.freq{{font-weight:700;font-size:12px;padding:2px 9px;border-radius:10px}}
.meta{{display:flex;gap:7px;flex-wrap:wrap;margin-bottom:7px}}
.chip{{font-size:11px;font-weight:600;padding:2px 9px;border-radius:10px}}
.chip.ghost{{background:#f1f3f4;color:{MUTED}}}
.rc,.ex,.fix{{font-size:12.5px;margin:4px 0;color:#3c4043}}
.fix{{color:{OK}}}
.foot-note{{font-size:11.5px;color:{MUTED};text-align:center;padding:8px 0 2px}}
</style></head><body><div class='wrap'>
  <div class='hero'>
    <span class='chip'>GEAP QUALITY FLYWHEEL · {html.escape(health)}</span>
    <h1>GEAP Failure Cluster Report</h1>
    <div class='sub'>Automatic Loss Analysis of the geap-tour coordinator's OpenTelemetry traces
    (taxonomy multi_turn_task_success_v1), scored by the Gemini LLM-as-a-judge. Cohort: an injected
    failure-probe set (adversarial canary traffic) — degradation is intentionally high.</div>
  </div>
  <div class='kpis'>
    {_kpi("Traces analyzed", str(total), "cohort size")}
    {_kpi("Degraded", str(degraded), f"of {total} traces", accent=RED)}
    {_kpi("Avg composite", f"{avg:.3f}", "/ 1.000", accent=RED)}
    {_kpi("Clusters", str(len(clusters)), "distinct failure modes", accent=BLUE)}
  </div>
  <div class='card2'>
    <h2>Failure cluster frequency</h2>
    {_freq_chart_svg(clusters)}
  </div>
  <div class='card2'>
    <h2>Rubric metric summary</h2>
    <table><thead><tr><th>Metric</th><th style='text-align:right'>Mean</th>
    <th style='text-align:right'>Pass rate</th></tr></thead>
    <tbody>{_metric_rows(report)}</tbody></table>
  </div>
  <div class='card2'>
    <h2>Clusters &amp; recommended fixes</h2>
    {_cluster_cards(report)}
  </div>
  <div class='foot-note'>Report {html.escape(str(report.get("report_id", "")))} ·
  GEAP instance {html.escape(str(report.get("geap_instance_id", "")))}</div>
</div></body></html>"""


# --- A2UI screen (native Image PNG + WebFrame for offline capture) ---------
_ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
_APP_URL = os.getenv("APP_URL", "").rstrip("/")
_PANEL_NAME = "flywheel_report.png"


def _panel_version() -> str:
    h = hashlib.md5()
    try:
        with open(os.path.join(_ASSETS_DIR, _PANEL_NAME), "rb") as f:
            h.update(f.read())
    except OSError:
        pass
    return h.hexdigest()[:10]


def _panel_url() -> str:
    return f"{_APP_URL}/panels/{_PANEL_NAME}?v={_panel_version()}"


def _asset_version(name: str) -> str:
    h = hashlib.md5()
    try:
        with open(os.path.join(_ASSETS_DIR, name), "rb") as f:
            h.update(f.read())
    except OSError:
        pass
    return h.hexdigest()[:10]


def _cluster_png_url(cluster_id: str) -> str:
    name = f"cluster_{cluster_id}.png"
    return f"{_APP_URL}/panels/{name}?v={_asset_version(name)}"


def _dashboard_url() -> str:
    return f"{_APP_URL}/dashboard"


def _tickets_json_url() -> str:
    return f"{_APP_URL}/tickets.json"


def _tickets_csv_url() -> str:
    return f"{_APP_URL}/tickets.csv"


SURFACE_ID = "flywheel-report"


# --- native A2UI component helpers -----------------------------------------
def _text(cid: str, s: str, hint: str = "body") -> dict:
    return {"id": cid, "component": {"Text": {"text": {"literalString": s}, "usageHint": hint}}}


def _image(cid: str, url: str, alt: str) -> dict:
    return {
        "id": cid,
        "component": {
            "Image": {
                "url": {"literalString": url},
                "altText": {"literalString": alt},
                "fit": "contain",
            }
        },
    }


def _surface(components: list[dict], root_children: list[str]) -> List[dict]:
    comps = [
        {
            "id": "root-layout",
            "component": {"Column": {"children": {"explicitList": root_children}}},
        }
    ] + components
    return [
        {"beginRendering": {"surfaceId": SURFACE_ID, "root": "root-layout"}},
        {"surfaceUpdate": {"surfaceId": SURFACE_ID, "components": comps}},
    ]


def build_overview_command(report: dict | None = None) -> List[dict]:
    """Overview surface: the hosted dashboard PNG + a native drill-down Button per cluster.

    Clicking a cluster button dispatches action ``drilldown`` with ``cluster_id`` in the
    context; the executor then renders that cluster's detail surface.
    """
    report = report or load_report()
    from app.jira import build_tickets

    tickets = {t["cluster_id"]: t for t in build_tickets(report)}
    comps: list[dict] = [
        _image("hero-img", _panel_url(), "GEAP failure cluster report dashboard"),
        _text(
            "dash-link",
            f"📊 Interactive dashboard (charts + copy/pasteable data + Jira tickets): {_dashboard_url()}",
            "body",
        ),
        _text(
            "tix-link",
            f"🎫 Import-ready Jira tickets: {_tickets_json_url()} (REST JSON) · {_tickets_csv_url()} (CSV). "
            "Ask me to “create Jira tickets” for the full copy/pasteable tickets.",
            "body",
        ),
        _text("hdr", "Failure clusters, remediation & Jira tickets", "heading"),
    ]
    root = ["hero-img", "dash-link", "tix-link", "hdr"]
    for c in report.get("failure_clusters", []):
        cid = c["cluster_id"]
        t = tickets.get(cid, {})
        block = (
            f"● {cid} · {c['title']}  [{c['category']} · {c['frequency']}× · "
            f"{t.get('priority', '')} priority]\n"
            f"Root cause: {c.get('root_cause', '')}\n"
            f"Remediation ({t.get('action_type', '')}):\n{t.get('remediation', '')}"
        )
        comps.append(_text(f"cl-{cid}", block, "body"))
        root.append(f"cl-{cid}")
        # Bonus drill-down button (works where GE round-trips A2UI actions).
        comps.append(
            {
                "id": f"btn-{cid}",
                "component": {
                    "Button": {
                        "child": f"lbl-{cid}",
                        "primary": False,
                        "action": {
                            "name": "drilldown",
                            "context": [{"key": "cluster_id", "value": {"literalString": cid}}],
                        },
                    }
                },
            }
        )
        comps.append(_text(f"lbl-{cid}", f"▸ {cid}: full Jira ticket + per-trace detail", "body"))
        root.append(f"btn-{cid}")
    # "Create Jira tickets" button
    comps.append(
        {
            "id": "tix-btn",
            "component": {
                "Button": {"child": "lbl-tix", "primary": True, "action": {"name": "tickets"}}
            },
        }
    )
    comps.append(_text("lbl-tix", "🎫 Create Jira tickets (all clusters)", "body"))
    root.append("tix-btn")
    return _surface(comps, root)


def build_tickets_command(report: dict | None = None) -> List[dict]:
    """All Jira remediation tickets as copy/pasteable native Text + import links."""
    report = report or load_report()
    from app.jira import build_tickets, ticket_text

    comps: list[dict] = [
        _text("t-hdr", "🎫 Jira remediation tickets — one per failure cluster", "heading"),
        _text(
            "t-links",
            f"Import-ready: {_tickets_json_url()} (REST v2 payloads) · {_tickets_csv_url()} (Jira CSV importer). "
            f"Interactive + copy buttons: {_dashboard_url()}",
            "body",
        ),
    ]
    root = ["t-hdr", "t-links"]
    for t in build_tickets(report):
        cid = t["cluster_id"]
        comps.append(_text(f"tk-{cid}", ticket_text(t), "body"))
        root.append(f"tk-{cid}")
    # File-in-Jira (connector) button — creates the issues in the connector's Jira instance.
    comps.append(
        {
            "id": "file-btn",
            "component": {
                "Button": {"child": "lbl-file", "primary": True, "action": {"name": "file_jira"}}
            },
        }
    )
    comps.append(_text("lbl-file", "🚀 File all tickets in Jira (via connector)", "body"))
    root.append("file-btn")
    comps.append(
        {
            "id": "ov-btn",
            "component": {
                "Button": {"child": "lbl-ov", "primary": False, "action": {"name": "overview"}}
            },
        }
    )
    comps.append(_text("lbl-ov", "← Back to cluster overview", "body"))
    root.append("ov-btn")
    return _surface(comps, root)


def build_file_result_command(results: list[dict]) -> List[dict]:
    """Show the outcome of filing tickets in Jira via the connector."""
    from app.jira_connector import CONNECTOR, JIRA_INSTANCE_URL, is_configured

    created = [r for r in results if r.get("ok")]
    header = (
        f"🚀 Filed {len(created)}/{len(results)} tickets in {JIRA_INSTANCE_URL} — the Jira instance "
        f"indexed by the GE {CONNECTOR} connector."
        if is_configured()
        else "⚙️ Dry run — Jira credentials not configured on the service."
    )
    comps: list[dict] = [_text("f-hdr", header, "heading")]
    root = ["f-hdr"]
    for i, r in enumerate(results):
        if r.get("ok"):
            line = f"✅ {r.get('cluster_id')} → {r.get('key')}  {r.get('url')}"
        else:
            line = f"• {r.get('cluster_id')} — {r.get('status')}: {r.get('reason', '')}"
        comps.append(_text(f"f-{i}", line, "body"))
        root.append(f"f-{i}")
    if not is_configured():
        comps.append(
            _text(
                "f-help",
                "To enable filing: set JIRA_EMAIL, JIRA_API_TOKEN (Atlassian API token) and "
                "JIRA_PROJECT_KEY on the Cloud Run service. Tickets remain import-ready at "
                f"{_tickets_json_url()} / {_tickets_csv_url()}.",
                "body",
            )
        )
        root.append("f-help")
    comps.append(
        {
            "id": "ov-btn2",
            "component": {
                "Button": {"child": "lbl-ov2", "primary": True, "action": {"name": "overview"}}
            },
        }
    )
    comps.append(_text("lbl-ov2", "← Back to overview", "body"))
    root.append("ov-btn2")
    return _surface(comps, root)


def build_detail_command(report: dict, cluster_id: str) -> List[dict]:
    """Detail surface for one cluster: metadata, per-exemplar-trace breakdown, fix, and Back."""
    from app.report_data import cluster_by_id, cluster_trace_details, recommendation_for

    c = cluster_by_id(report, cluster_id)
    if not c:
        return build_overview_command(report)
    rec = recommendation_for(report, cluster_id) or {}
    comps: list[dict] = []
    root: list[str] = []

    def add(cid: str, text: str, hint: str = "body") -> None:
        comps.append(_text(cid, text, hint))
        root.append(cid)

    # Per-cluster Vega-Lite chart (exemplar-trace composite scores) at the top.
    comps.append(
        _image("d-img", _cluster_png_url(cluster_id), f"{cluster_id} exemplar trace scores")
    )
    root.append("d-img")
    add("d-title", f"{c['cluster_id']}: {c['title']}", "heading")
    add(
        "d-cat",
        f"Category: {c['category']}  ·  Loss pattern: {c.get('loss_pattern', '')}  ·  {c['frequency']}× occurrences",
    )
    add("d-mode", f"Failure mode: {c.get('failure_mode', '')}")
    add("d-rc", f"Root cause: {c.get('root_cause', '')}")
    add("d-tr-hdr", "Exemplar traces (drill-down):")
    for i, t in enumerate(cluster_trace_details(report, c)):
        comp = f"{t['composite']:.3f}" if t.get("composite") is not None else "n/a"
        parts = [f"• {t['trace_id']}  — composite {comp}"]
        if t.get("tool"):
            parts.append(f"tool '{t['tool']}'")
        if t.get("error"):
            parts.append(f"→ {t['error']}")
        if t.get("failing"):
            parts.append(f"[failing: {', '.join(t['failing'])}]")
        add(f"d-tr-{i}", "  ".join(parts))
    add("d-fix-hdr", f"Recommended fix — {rec.get('action_type', 'N/A')}:")
    add("d-fix", rec.get("title", ""))
    add("d-fix-desc", rec.get("description", ""))
    # Full copy/pasteable Jira ticket for this cluster.
    from app.jira import build_tickets, ticket_text

    tk = next((t for t in build_tickets(report) if t["cluster_id"] == cluster_id), None)
    if tk:
        add("d-ticket-hdr", "🎫 Jira ticket (copy/pasteable):")
        add("d-ticket", ticket_text(tk))
    add("d-dash", f"📊 Full interactive dashboard + Jira export: {_dashboard_url()}")
    # Back button
    comps.append(
        {
            "id": "back-btn",
            "component": {
                "Button": {"child": "lbl-back", "primary": True, "action": {"name": "overview"}}
            },
        }
    )
    comps.append(_text("lbl-back", "← Back to all clusters", "body"))
    root.append("back-btn")
    return _surface(comps, root)


# Back-compat: the plain (non-interactive) PNG + WebFrame command, kept for offline capture.
def build_flywheel_command(report: dict | None = None, height: int = 1400) -> List[dict]:
    """Static A2UI command list (hosted PNG + WebFrameSrcdoc), no drill-down."""
    report = report or load_report()
    components = [
        {
            "id": "root-layout",
            "component": {"Column": {"children": {"explicitList": ["hero-img", "panel"]}}},
        },
        _image("hero-img", _panel_url(), "GEAP failure cluster report dashboard"),
        {
            "id": "panel",
            "component": {
                "WebFrameSrcdoc": {
                    "htmlContent": {"literalString": build_flywheel_html(report)},
                    "height": height,
                }
            },
        },
    ]
    return [
        {"beginRendering": {"surfaceId": SURFACE_ID, "root": "root-layout"}},
        {"surfaceUpdate": {"surfaceId": SURFACE_ID, "components": components}},
    ]
