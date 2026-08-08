"""Altair / Vega-Lite charts for the flywheel failure-cluster report.

Used only at render time (locally, via scripts/render_panel.py) — it needs altair + pandas +
vl-convert-python, which are NOT in the lean Cloud Run image. It produces:
  - per-cluster drill-down PNGs (app/assets/cluster_<id>.png), shown in the GE canvas, and
  - a self-contained interactive cross-filter dashboard (app/assets/dashboard.html) served at
    /dashboard for true Altair-style interactivity (click a cluster → filter its traces + tooltips).
"""

from __future__ import annotations

import json
import os

from app.report_data import cluster_by_id, trace_detail

# GEAP taxonomy category → accent color (matches the branded dashboard)
CAT_COLOR = {
    "Hallucination": "#d93025",
    "Tool Calling": "#1a73e8",
    "Tool Quality": "#f29900",
    "Tool Output Handling": "#9334e6",
    "Instruction Following": "#12805c",
}


def build_records(report: dict) -> list[dict]:
    """One record per (cluster, exemplar trace) with its composite score + tool error."""
    rows: list[dict] = []
    for c in report.get("failure_clusters", []):
        for tid in c.get("exemplar_trace_ids", []):
            t = trace_detail(report, tid)
            rows.append(
                {
                    "cluster_id": c["cluster_id"],
                    "cluster": f"{c['cluster_id']} · {c['title']}",
                    "category": c["category"],
                    "loss_pattern": c.get("loss_pattern", ""),
                    "frequency": c.get("frequency", 0),
                    "trace_id": tid,
                    "composite": t.get("composite") if t.get("composite") is not None else 0.0,
                    "tool": t.get("tool") or "—",
                    "error": (t.get("error") or "")[:140],
                }
            )
    return rows


def _cluster_records(report: dict) -> list[dict]:
    out = []
    for c in report.get("failure_clusters", []):
        out.append(
            {
                "cluster_id": c["cluster_id"],
                "cluster": f"{c['cluster_id']} · {c['title']}",
                "category": c["category"],
                "loss_pattern": c.get("loss_pattern", ""),
                "frequency": c.get("frequency", 0),
                "root_cause": c.get("root_cause", "")[:160],
            }
        )
    return out


def _cat_scale(alt):
    cats = list(CAT_COLOR)
    return alt.Scale(domain=cats, range=[CAT_COLOR[c] for c in cats])


def render_cluster_png(report: dict, cluster_id: str, out_path: str) -> str:
    """Horizontal bar of a cluster's exemplar traces by composite score (red→green)."""
    import altair as alt
    import pandas as pd

    c = cluster_by_id(report, cluster_id) or {}
    recs = [r for r in build_records(report) if r["cluster_id"] == cluster_id]
    df = pd.DataFrame(recs)
    chart = (
        alt.Chart(df, title=f"{cluster_id} · {c.get('title', '')} — exemplar traces")
        .mark_bar(cornerRadiusEnd=4)
        .encode(
            x=alt.X("composite:Q", scale=alt.Scale(domain=[0, 1]), title="Composite score"),
            y=alt.Y("trace_id:N", sort="-x", title=None),
            color=alt.Color(
                "composite:Q",
                scale=alt.Scale(scheme="redyellowgreen", domain=[0, 1]),
                legend=None,
            ),
            tooltip=["trace_id", "composite", "tool", "error"],
        )
        .properties(width=560, height=max(120, 42 * len(df)))
    )
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    chart.save(out_path)
    return out_path


def _dashboard_spec(report: dict) -> dict:
    """Concatenated cross-filter spec: click a cluster bar → filter its traces below."""
    import altair as alt
    import pandas as pd

    clusters = pd.DataFrame(_cluster_records(report))
    traces = pd.DataFrame(build_records(report))
    sel = alt.selection_point(fields=["cluster_id"], on="click", empty="all")

    freq = (
        alt.Chart(clusters, title="Failure clusters (click a bar to drill in)")
        .mark_bar(cornerRadiusEnd=5)
        .encode(
            x=alt.X("cluster:N", sort="-y", title=None, axis=alt.Axis(labelAngle=-15)),
            y=alt.Y("frequency:Q", title="Occurrences"),
            color=alt.Color("category:N", scale=_cat_scale(alt), title="GEAP category"),
            opacity=alt.condition(sel, alt.value(1.0), alt.value(0.35)),
            tooltip=["cluster_id", "category", "loss_pattern", "frequency", "root_cause"],
        )
        .add_params(sel)
        .properties(width=680, height=240)
    )
    detail = (
        alt.Chart(traces, title="Exemplar traces (composite score) — filtered by selected cluster")
        .mark_bar(cornerRadiusEnd=4)
        .encode(
            x=alt.X("composite:Q", scale=alt.Scale(domain=[0, 1]), title="Composite score"),
            y=alt.Y("trace_id:N", sort="-x", title=None),
            color=alt.Color(
                "composite:Q", scale=alt.Scale(scheme="redyellowgreen", domain=[0, 1]), legend=None
            ),
            tooltip=["trace_id", "cluster", "composite", "tool", "error"],
        )
        .transform_filter(sel)
        .properties(width=680, height=300)
    )
    return alt.vconcat(freq, detail, spacing=24).to_dict()


_DASH_HEAD = """<!doctype html><html lang='en'><head><meta charset='utf-8'>
<meta name='viewport' content='width=device-width, initial-scale=1'>
<title>BQ Flywheel — GEAP Failure Cluster Report</title>
<script src='https://cdn.jsdelivr.net/npm/vega@5'></script>
<script src='https://cdn.jsdelivr.net/npm/vega-lite@5'></script>
<script src='https://cdn.jsdelivr.net/npm/vega-embed@6'></script>
<link href='https://cdn.datatables.net/2.1.8/css/dataTables.dataTables.min.css' rel='stylesheet'>
<link href='https://cdn.datatables.net/buttons/3.1.2/css/buttons.dataTables.min.css' rel='stylesheet'>
<script src='https://code.jquery.com/jquery-3.7.1.min.js'></script>
<script src='https://cdn.datatables.net/2.1.8/js/dataTables.min.js'></script>
<script src='https://cdn.datatables.net/buttons/3.1.2/js/dataTables.buttons.min.js'></script>
<script src='https://cdn.datatables.net/buttons/3.1.2/js/buttons.html5.min.js'></script>
<script src='https://cdnjs.cloudflare.com/ajax/libs/jszip/3.10.1/jszip.min.js'></script>
<style>
body{margin:0;background:#f8f9fa;color:#202124;font-family:'Roboto',-apple-system,Segoe UI,sans-serif}
.wrap{max-width:960px;margin:0 auto;padding:20px}
.hero{background:linear-gradient(120deg,#1a73e8,#1967d2 60%,#174ea6);color:#fff;border-radius:16px;
padding:18px 22px;box-shadow:0 12px 30px -14px rgba(26,115,232,.55)}
.hero h1{font-size:22px;margin:4px 0} .hero .sub{font-size:13px;opacity:.95}
.chip{font-weight:700;font-size:12px;background:rgba(255,255,255,.22);padding:4px 11px;border-radius:8px}
.card{background:#fff;border:1px solid #eceff5;border-radius:14px;padding:16px;margin-top:14px;
box-shadow:0 8px 24px -16px rgba(16,24,40,.3)}
.card h2{font-size:15px;margin:0 0 10px;padding-left:9px;border-left:4px solid #1a73e8}
table.dataTable td,table.dataTable th{font-size:12.5px}
td.mono,code{font-family:'Roboto Mono',ui-monospace,monospace}
.rec{border:1px solid #eceff5;border-radius:10px;padding:10px 12px;margin:10px 0}
.rec-h{font-weight:700;font-size:13.5px} .rec-d{font-size:12.5px;color:#3c4043;margin:4px 0}
.pill{font-size:11px;font-weight:700;color:#1967d2;background:#e8f0fe;padding:1px 8px;border-radius:9px}
.codewrap{position:relative} pre{background:#f1f3f4;border-radius:8px;padding:10px;overflow:auto;font-size:12px}
button.copy{position:absolute;top:8px;right:8px;font-size:11px;font-weight:600;color:#1967d2;
background:#e8f0fe;border:0;border-radius:7px;padding:4px 9px;cursor:pointer}
.btn{font-size:12px;font-weight:600;color:#fff;background:#1a73e8;border:0;border-radius:8px;
padding:6px 12px;cursor:pointer;margin-right:8px}
.foot{font-size:11.5px;color:#5f6368;text-align:center;padding:12px}
details summary{cursor:pointer;font-weight:600;font-size:13px}
</style></head><body><div class='wrap'>
"""


def _table_html(records: list[dict]) -> str:
    import html as _h

    head = "".join(
        f"<th>{h}</th>"
        for h in ["Trace ID", "Cluster", "Category", "Loss pattern", "Composite", "Tool", "Error"]
    )
    rows = ""
    for r in records:
        rows += (
            "<tr>"
            f"<td class='mono'>{_h.escape(r['trace_id'])}</td>"
            f"<td>{_h.escape(r['cluster_id'])}</td>"
            f"<td>{_h.escape(r['category'])}</td>"
            f"<td>{_h.escape(r['loss_pattern'])}</td>"
            f"<td>{r['composite']:.3f}</td>"
            f"<td class='mono'>{_h.escape(str(r['tool']))}</td>"
            f"<td>{_h.escape(str(r['error']))}</td>"
            "</tr>"
        )
    return (
        "<table id='tbl' class='display' style='width:100%'><thead><tr>"
        + head
        + "</tr></thead><tbody>"
        + rows
        + "</tbody></table>"
    )


def _recs_html(report: dict) -> str:
    import html as _h

    out = ""
    for rec in report.get("recommendations", []):
        patch = rec.get("suggested_patch", "")
        # strip markdown code fences for a clean, copy-pasteable code block
        lines = [ln for ln in patch.splitlines() if not ln.strip().startswith("```")]
        code = _h.escape("\n".join(lines).strip())
        out += (
            "<div class='rec'>"
            f"<div class='rec-h'>{_h.escape(rec.get('recommendation_id', ''))} · "
            f"{_h.escape(rec.get('title', ''))} "
            f"<span class='pill'>{_h.escape(rec.get('action_type', ''))}</span></div>"
            f"<div class='rec-d'>{_h.escape(rec.get('description', ''))}</div>"
            f"<div class='codewrap'><button class='copy' onclick='copyText(this)'>Copy</button>"
            f"<pre><code>{code}</code></pre></div></div>"
        )
    return out


def _tickets_html(report: dict) -> str:
    import html as _h

    from app.jira import build_tickets, ticket_text

    out = ""
    for t in build_tickets(report):
        out += (
            "<div class='rec'>"
            f"<div class='rec-h'>{_h.escape(t['cluster_id'])} · {_h.escape(t['summary'])} "
            f"<span class='pill'>{_h.escape(t['priority'])}</span> "
            f"<span class='pill'>{_h.escape(t['issue_type'])}</span></div>"
            f"<div class='codewrap'><button class='copy' onclick='copyText(this)'>Copy ticket</button>"
            f"<pre><code>{_h.escape(ticket_text(t))}</code></pre></div></div>"
        )
    return out


def render_dashboard_html(report: dict, out_path: str) -> str:
    from app.jira import to_json

    spec = _dashboard_spec(report)
    records = build_records(report)
    report_id = report.get("report_id", "")
    geap = report.get("geap_instance_id", "")
    full_json = json.dumps(report, indent=2)
    tickets_json = to_json(report)

    body = _DASH_HEAD
    body += (
        "<div class='hero'><span class='chip'>GEAP QUALITY FLYWHEEL · INTERACTIVE</span>"
        "<h1>GEAP Failure Cluster Report</h1>"
        "<div class='sub'>Cohort: an injected failure-probe set (adversarial canary traffic), so "
        "degradation is intentionally high. Click a cluster bar to drill into its traces; hover for "
        "details. All values below are copy/pasteable (Copy · CSV · Excel).</div></div>"
    )
    body += "<div class='card'><h2>Failure clusters — interactive cross-filter</h2><div id='vis'></div></div>"
    body += (
        "<div class='card'><h2>Trace-level data (sortable · searchable · copy/paste · export)</h2>"
        + _table_html(records)
        + "</div>"
    )
    body += "<div class='card'><h2>Recommended fixes</h2>" + _recs_html(report) + "</div>"
    body += (
        "<div class='card'><h2>Jira remediation tickets — improve the coordinator</h2>"
        "<button class='btn' onclick='copyTickets()'>Copy all tickets (REST JSON)</button>"
        "<a class='btn' href='/tickets.csv' download style='text-decoration:none'>Download Jira CSV</a>"
        "<a class='btn' href='/tickets.json' style='text-decoration:none;background:#5f6368'>Open tickets.json</a>"
        + _tickets_html(report)
        + "</div>"
    )
    body += (
        "<div class='card'><h2>Raw report JSON</h2>"
        "<button class='btn' onclick='copyJson()'>Copy full report JSON</button>"
        "<details><summary>Show JSON</summary>"
        "<div class='codewrap'><pre><code id='rawjson'></code></pre></div></details></div>"
    )
    body += f"<div class='foot'>Report {report_id} · GEAP instance {geap}</div></div>"

    # Scripts: embed data safely (escape </ so no string can break out of <script>).
    def _j(obj) -> str:
        return (
            json.dumps(obj)
            .replace("</", "<\\/")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029")
        )

    script = (
        "<script>\n"
        f"const SPEC = {_j(spec)};\n"
        f"const REPORT = {_j(full_json)};\n"
        f"const TICKETS = {_j(tickets_json)};\n"
        "document.getElementById('rawjson').textContent = REPORT;\n"
        "vegaEmbed('#vis', SPEC, {actions:true});\n"
        "new DataTable('#tbl', {layout:{topStart:{buttons:['copy','csv','excel']}}, "
        "pageLength:25, order:[[4,'asc']]});\n"
        "function copyText(btn){navigator.clipboard.writeText("
        "btn.parentElement.querySelector('code').textContent);btn.textContent='Copied';"
        "setTimeout(()=>btn.textContent='Copy',1200);}\n"
        "function copyJson(){navigator.clipboard.writeText(REPORT);}\n"
        "function copyTickets(){navigator.clipboard.writeText(TICKETS);}\n"
        "</script></body></html>"
    )
    html = body + script

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    return out_path


def render_all(report: dict, assets_dir: str) -> list[str]:
    """Render per-cluster PNGs + interactive dashboard + Jira import files into assets_dir."""
    from app.jira import to_csv, to_json

    written = []
    for c in report.get("failure_clusters", []):
        cid = c["cluster_id"]
        written.append(
            render_cluster_png(report, cid, os.path.join(assets_dir, f"cluster_{cid}.png"))
        )
    written.append(render_dashboard_html(report, os.path.join(assets_dir, "dashboard.html")))
    os.makedirs(assets_dir, exist_ok=True)
    tj = os.path.join(assets_dir, "tickets.json")
    tc = os.path.join(assets_dir, "tickets.csv")
    with open(tj, "w", encoding="utf-8") as f:
        f.write(to_json(report))
    with open(tc, "w", encoding="utf-8") as f:
        f.write(to_csv(report))
    written += [tj, tc]
    return written
