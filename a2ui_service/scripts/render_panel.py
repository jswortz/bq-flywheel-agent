"""Render the branded failure-cluster dashboard to app/assets/flywheel_report.png.

The Cloud Run app serves this PNG at ``/panels/flywheel_report.png`` and Gemini Enterprise
displays it via the native A2UI Image component (GE does not render inline WebFrameSrcdoc HTML).
Run before deploying whenever the dashboard HTML or the report snapshot changes.

Run:
  uv run --with playwright python scripts/render_panel.py
  # (once) uv run --with playwright playwright install chromium
"""

from __future__ import annotations

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, REPO)

from app.ui_builder import build_flywheel_html  # noqa: E402

ASSETS = os.path.join(REPO, "app", "assets")
OUT = os.path.join(ASSETS, "flywheel_report.png")
WIDTH = 860


def render_html_to_png(html: str, out_path: str, width: int = WIDTH) -> str:
    from playwright.sync_api import sync_playwright

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as f:
        f.write(html)
        tmp = f.name
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": width, "height": 900}, device_scale_factor=2)
            try:
                page.goto(f"file://{tmp}", wait_until="networkidle", timeout=30000)
            except Exception:
                page.goto(f"file://{tmp}", wait_until="load", timeout=30000)
            page.wait_for_timeout(700)
            page.screenshot(path=out_path, full_page=True)
            browser.close()
    finally:
        os.unlink(tmp)
    return out_path


def main() -> int:
    os.makedirs(ASSETS, exist_ok=True)
    print("Rendering flywheel failure-cluster dashboard HTML -> PNG ...")
    render_html_to_png(build_flywheel_html(), OUT, width=WIDTH)
    print(f"  wrote {OUT} ({os.path.getsize(OUT):,} bytes)")

    # Altair/Vega-Lite: per-cluster drill-down PNGs (GE canvas) + interactive dashboard HTML.
    from app.charts import render_all
    from app.report_data import load_report

    print("Rendering Altair per-cluster PNGs + interactive dashboard ...")
    for p in render_all(load_report(), ASSETS):
        print(f"  wrote {p} ({os.path.getsize(p):,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
