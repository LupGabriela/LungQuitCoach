"""Export PNG frames of the 3D lung illustration for thesis figures and slides.

Every frame carries the burned-in label "ILLUSTRATION - NOT A PREDICTION".

  1. start the API:  uvicorn app.main:app
  2. pip install playwright && python -m playwright install chromium
  3. python -m tools.lung3d.export_frames --out figures/lung3d

Writes one PNG per scenario and year (0, 3, 5, 7) plus a "compare" frame per year.
The demo case is the viewer's default form (58 years, 20 cigarettes/day, 35 years).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
from pathlib import Path

YEARS = (0, 3, 5, 7)
SCENARIOS = ("quit_now", "continue", "increase")


async def run(url: str, out: Path, chrome: str | None) -> list[Path]:
    from playwright.async_api import async_playwright
    out.mkdir(parents=True, exist_ok=True)
    written = []
    async with async_playwright() as p:
        kw = {"args": ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]}
        if chrome:
            kw["executable_path"] = chrome
        browser = await p.chromium.launch(**kw)
        page = await browser.new_page(viewport={"width": 1400, "height": 900})
        await page.goto(url)
        await page.wait_for_function("window.__viewer && window.__viewer.ready()", timeout=30000)
        for scn in SCENARIOS + ("compare",):
            if scn == "compare":
                await page.evaluate("window.__viewer.setScenario('continue', true)")
            else:
                has = await page.evaluate(f"Boolean(window.__viewer.visual.scenarios['{scn}'])")
                if not has:
                    continue
                await page.evaluate(f"window.__viewer.setScenario('{scn}', false)")
            for y in YEARS:
                await page.evaluate(f"window.__viewer.setYear({y})")
                await page.wait_for_timeout(300)
                data = await page.evaluate("window.__viewer.snapshot()")
                f = out / f"lung_{scn}_y{y}.png"
                f.write_bytes(base64.b64decode(data.split(",", 1)[1]))
                written.append(f)
        await browser.close()
    return written


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8000/viewer/")
    ap.add_argument("--out", type=Path, default=Path("figures/lung3d"))
    ap.add_argument("--chrome", help="path to an installed Chrome/Edge, instead of Playwright's Chromium")
    a = ap.parse_args()
    for f in asyncio.run(run(a.url, a.out, a.chrome)):
        print(f)


if __name__ == "__main__":
    main()
