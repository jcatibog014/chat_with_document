r"""Make the demo's sample files in page_turner/samples/ (run once; the results are committed).

Everything in them is MADE UP: Sinag Solar is not a real company.

- sinag-staff-handbook.pdf, from docs/samples/sinag-staff-handbook.md. Printed by a real browser,
  with a header and a "Page N of M" footer on every page, so parsing.py has page furniture to drop.
  Playwright isn't in this project's .venv; borrow the one in expense_tracker:

      ..\expense_tracker\.venv\Scripts\python docs\make_samples.py pdf

- sb5-home-battery-manual.docx: a Word file with a title, headings, lists, a table and page
  breaks (python-docx is in this project's .venv):

      .venv\Scripts\python docs\make_samples.py docx

The two Markdown samples (q3-planning-notes.md, customer-faq.md) are written by hand.
"""
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "page_turner" / "samples"


# ---------- The handbook PDF ----------

def markdown_to_html(text):
    out = []
    for block in re.split(r"\n\s*\n", text.strip()):
        heading = re.match(r"^(#{1,3}) (.+)$", block)
        if heading:
            level = len(heading.group(1))
            out.append(f"<h{level}>{html.escape(heading.group(2))}</h{level}>")
        else:
            out.append(f"<p>{html.escape(' '.join(block.split()))}</p>")
    return "\n".join(out)


PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
body {{ font-family: Georgia, serif; font-size: 11.5pt; line-height: 1.5; color: #1f2a22; }}
h1 {{ font-size: 24pt; margin: 0 0 18pt; color: #1f3d2b; }}
h2 {{ font-size: 15pt; margin: 18pt 0 6pt; color: #1f3d2b; break-after: avoid; }}
h3 {{ font-size: 12.5pt; margin: 12pt 0 4pt; break-after: avoid; }}
p {{ margin: 0 0 8pt; text-align: justify; }}
</style></head><body>{body}</body></html>"""

HEADER = '<div style="font: 8pt Georgia; color: #777; width: 100%; padding: 0 18mm;">Sinag Solar &middot; Staff Handbook</div>'
FOOTER = ('<div style="font: 8pt Georgia; color: #777; width: 100%; text-align: center;">'
          'Page <span class="pageNumber"></span> of <span class="totalPages"></span></div>')


def make_pdf():
    from playwright.sync_api import sync_playwright
    source = (ROOT / "docs" / "samples" / "sinag-staff-handbook.md").read_text(encoding="utf-8")
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page()
        page.set_content(PAGE.format(body=markdown_to_html(source)))
        page.pdf(path=str(SAMPLES / "sinag-staff-handbook.pdf"), format="A4", display_header_footer=True,
                 header_template=HEADER, footer_template=FOOTER,
                 margin={"top": "22mm", "bottom": "20mm", "left": "18mm", "right": "18mm"})
        browser.close()
    print("made sinag-staff-handbook.pdf")


# ---------- The battery manual (Word) ----------

MANUAL = [
    ("title", "SB-5 Home Battery User Manual"),
    ("p", "Thank you for choosing the Sinag SB-5 Home Battery. Read this manual before you use the battery, "
          "and keep it near the battery for later. Model SB-5, manual version 2.1, June 2026."),
    ("h1", "About the SB-5"),
    ("p", "The SB-5 stores 5.0 kWh of energy in lithium iron phosphate (LFP) cells. It charges from your solar "
          "panels during the day and powers your home in the evening or during a brownout. Up to four SB-5 "
          "batteries can be joined for 20 kWh."),
    ("p", "The battery is rated for 6,000 full charge cycles. It can deliver up to 3.6 kW continuously and "
          "5 kW for 10 seconds when a motor or pump starts."),
    ("h1", "What Is in the Box"),
    ("li", "The SB-5 battery (52 kg)"),
    ("li", "Wall bracket and four anchor bolts"),
    ("li", "Communication cable (2 m)"),
    ("li", "This manual and the warranty card"),
    ("break", ""),
    ("h1", "Installation"),
    ("p", "Only a Sinag-certified installer may install or move the SB-5. Installing it yourself voids the warranty."),
    ("p", "The battery can be installed indoors or outdoors; its case is rated IP65 against dust and rain. "
          "Choose a place out of direct sunlight, with at least 30 cm of free space on every side, on a wall that "
          "can hold 60 kg. The battery works between -10 and 50 degrees Celsius and charges between 0 and 45 degrees."),
    ("p", "Do not install the battery in a bedroom, in a kitchen near the stove, or in a place that floods."),
    ("h1", "First Start"),
    ("li", "Check that the inverter is off."),
    ("li", "Switch the battery breaker on the right side to ON."),
    ("li", "Press the power button for 3 seconds until the light turns green."),
    ("li", "Turn the inverter on. The battery appears in the Sinag Home app within 2 minutes."),
    ("h1", "The Status Light"),
    ("table", [("Light", "What it means"),
               ("Green, steady", "Ready and working normally"),
               ("Green, blinking", "Charging"),
               ("Blue, blinking", "Powering your home (discharging)"),
               ("Amber", "A warning: check the Sinag Home app"),
               ("Red", "A fault: the battery has stopped. See Error Codes")]),
    ("break", ""),
    ("h1", "Charging and Backup"),
    ("p", "The SB-5 charges from solar first. You can also allow grid charging in a time window, for example "
          "at night when power is cheaper, in the Sinag Home app under Battery > Charging Window."),
    ("p", "During a brownout, the battery switches your backup circuits to battery power in less than 20 "
          "milliseconds, so lights and computers stay on. By default it keeps 20% of its charge in reserve for "
          "brownouts; you can change the reserve between 10% and 100% in the app."),
    ("h1", "Error Codes"),
    ("table", [("Code", "Meaning", "What to do"),
               ("E01", "Battery too hot", "Let it cool down; give it more free space and shade"),
               ("E02", "Battery too cold to charge", "It charges again above 0 degrees Celsius"),
               ("E03", "Communication lost with the inverter", "Check the communication cable, then restart"),
               ("E04", "Cell voltage out of range", "Switch off the breaker and call Sinag support"),
               ("E05", "Insulation fault", "Do not touch the battery; switch off and call Sinag support"),
               ("E06", "Firmware update failed", "Restart; the update tries again by itself")]),
    ("p", "To restart the battery, press the power button for 10 seconds, wait one minute, then press it again "
          "for 3 seconds."),
    ("break", ""),
    ("h1", "Care and Maintenance"),
    ("p", "The SB-5 needs no regular maintenance. Keep the vents free of dust and leaves, and wipe the case with "
          "a dry cloth. Do not open the case: there are no parts inside that you can repair."),
    ("p", "If you will be away for more than a month, leave the battery on: it keeps itself at a safe charge."),
    ("h1", "Warranty"),
    ("p", "The SB-5 has a 10-year warranty or 6,000 cycles, whichever comes first. During the warranty, the "
          "battery will keep at least 70% of its original capacity. To claim the warranty, call Sinag support "
          "with the serial number on the side label."),
    ("p", "The warranty does not cover damage from floods, fire, lightning, installation by someone who is not "
          "Sinag-certified, or opening the case."),
    ("h1", "Safety"),
    ("li", "Keep children and pets away from the battery."),
    ("li", "Never put water on a burning battery: leave the area and call the fire department (911)."),
    ("li", "If you smell burning or see smoke, switch off the battery breaker if it is safe, leave, and call Sinag support."),
]


def make_docx():
    from docx import Document
    from docx.enum.text import WD_BREAK

    document = Document()
    for kind, content in MANUAL:
        if kind == "title":
            document.add_paragraph(content, style="Title")
        elif kind == "h1":
            document.add_paragraph(content, style="Heading 1")
        elif kind == "p":
            document.add_paragraph(content)
        elif kind == "li":
            document.add_paragraph(content, style="List Bullet")
        elif kind == "table":
            table = document.add_table(rows=0, cols=len(content[0]))
            table.style = "Table Grid"
            for row in content:
                cells = table.add_row().cells
                for cell, text in zip(cells, row):
                    cell.text = text
        elif kind == "break":
            document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    document.core_properties.title = "SB-5 Home Battery User Manual"
    document.core_properties.author = "Sinag Solar (sample)"
    document.save(str(SAMPLES / "sb5-home-battery-manual.docx"))
    print("made sb5-home-battery-manual.docx")


if __name__ == "__main__":
    which = sys.argv[1:] or ["pdf", "docx"]
    if "pdf" in which:
        make_pdf()
    if "docx" in which:
        make_docx()
