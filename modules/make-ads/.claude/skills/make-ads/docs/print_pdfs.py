from pathlib import Path
from playwright.sync_api import sync_playwright

G = Path(__file__).resolve().parent
OUT = Path(r"d:\claude code")
JOBS = [("guide.html", "BizBhAI_Make_Ads_Workflow_Guide.pdf", "Make Ads Guide"),
        ("checklist.html", "BizBhAI_Launch_Checklist.pdf", "Launch Checklist")]
HEADER = ('<div style="width:100%;font-size:8px;font-family:Segoe UI,Arial;padding:0 16mm;display:flex;'
          'justify-content:space-between;color:#5f1c36"><b>BizBhAI</b><span>{t}</span></div>')
FOOTER = ('<div style="width:100%;font-size:8px;font-family:Segoe UI,Arial;padding:0 16mm;display:flex;'
          'justify-content:space-between;color:#888"><span>BizBhAI - {t}</span>'
          '<span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span></div>')
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome")
    for src, out, title in JOBS:
        page = b.new_page()
        page.goto((G / src).as_uri(), wait_until="load")
        page.pdf(path=str(OUT / out), format="A4", print_background=True, prefer_css_page_size=True,
                 display_header_footer=True, header_template=HEADER.format(t=title), footer_template=FOOTER.format(t=title))
        page.close()
        print(out)
    b.close()
