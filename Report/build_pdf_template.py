"""Build the PDF template used by the Appsmith Report Test page (ReportTest.generatePdf).

A PDF can't re-wrap its own text, so every text box or table cell that mentions the company is left empty in the
PDF and described in layout.json. Appsmith writes those boxes back with the real company name.

Output: one .zip holding
    template.pdf    the PowerPoint template as PDF, with those text boxes empty
    layout.json     their text, fonts, colours and positions
    fonts/*.ttf     Montserrat, cut down to European characters

Hidden slides (the guidance pages) are left out.

Run it again whenever the PowerPoint template changes, then upload the .zip to S3 (Templates/).

Needs Windows with PowerPoint (or WPS), the static Montserrat .ttf files
(https://github.com/JulietaUla/Montserrat, fonts/ttf), and:
    pip install python-pptx pywin32 pymupdf fonttools

    python build_pdf_template.py "<template>.pptx" <folder with Montserrat-*.ttf> "<output>.zip"
"""
import ctypes
import io
import json
import re
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path

import pymupdf
from fontTools import subset
from fontTools.ttLib import TTFont
from pptx import Presentation
from pptx.enum.text import PP_ALIGN

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
COMPANY = re.compile(r"\[\s*COMPANY(?: LONG)?\s*\]")
BULLETS = "•"
LINE_HEIGHT = 1.219 * 1.1  # Montserrat's line height x the template's 1.1 spacing, for one-line paragraphs
UNICODES = [*range(0x20, 0x7F), *range(0xA0, 0x250), *range(0x400, 0x460), 0x1E9E, *range(0x2010, 0x2027),
            0x2030, 0x2032, 0x2033, 0x2039, 0x203A, *range(0x2080, 0x208A), 0x20AC, 0x2122]


# --------------------------------------------------------------------------- PowerPoint
def tidy(prs):
    """Remove hidden slides and swap characters PowerPoint would draw in another font."""
    ids = prs.slides._sldIdLst
    for sld_id, slide in list(zip(ids, prs.slides)):
        if slide._element.get("show") == "0":
            prs.part.drop_rel(sld_id.rId)
            ids.remove(sld_id)
    for slide in prs.slides:
        for t in slide._element.iter(A + "t"):
            t.text = (t.text or "").replace("\u2011", "-")
        for font in slide._element.iter(A + "buFont"):
            if "," in font.get("typeface", ""):
                font.set("typeface", "Arial")


def paragraph_chars(p_el):
    """[(character, highlight colour or None)] of a paragraph. A line break is a newline."""
    chars = []
    for el in p_el:
        if el.tag == A + "br":
            chars.append(("\n", None))
        elif el.tag in (A + "r", A + "fld"):
            clr = el.find(f"{A}rPr/{A}highlight/{A}srgbClr")
            text = (el.findtext(A + "t") or "").replace("\x0b", "\n").replace("\xa0", " ")
            chars += [(c, clr.get("val") if clr is not None else None) for c in text]
    return chars


def set_area(box, slide):
    """Columns and bottom edge of the box's text area, in points. Unset values come from the layout, then the master."""
    shape, chain = box["shape"], [box["shape"]]
    if shape.is_placeholder:
        ph = shape.element.ph
        chain += [p for p in slide.slide_layout.placeholders if p.element.ph.get("idx", "0") == ph.get("idx", "0")][:1]
        kind = "title" if chain[-1].element.ph.get("type") in ("title", "ctrTitle") else "body"
        chain += [p for p in slide.slide_layout.slide_master.placeholders if p.element.ph.get("type") == kind][:1]

    def get(name, default):
        values = (s._element.txBody.find(A + "bodyPr").get(name) for s in chain)
        return int(next((v for v in values if v is not None), default))

    left, right = shape.left + get("lIns", 91440), shape.left + shape.width - get("rIns", 91440)
    count, gap = get("numCol", 1), get("spcCol", 0)
    width = (right - left - gap * (count - 1)) / count
    box["cols"] = [[(left + i * (width + gap)) / 12700, (left + i * (width + gap) + width) / 12700] for i in range(count)]
    box["bottom"] = (shape.top + shape.height - get("bIns", 45720)) / 12700


def set_cell_area(box, table_shape, row, col):
    table, tc_pr = table_shape.table, box["cell"]._tc.tcPr
    left = table_shape.left + sum(c.width for c in list(table.columns)[:col])
    right = left + table.columns[col].width - int(tc_pr.get("marR", 91440))
    box["cols"] = [[(left + int(tc_pr.get("marL", 91440))) / 12700, right / 12700]]
    box["bottom"] = (table_shape.top + sum(r.height for r in list(table.rows)[:row + 1])) / 12700
    aligns = {p.alignment for p in box["cell"].text_frame.paragraphs}
    if aligns - {None, PP_ALIGN.LEFT, PP_ALIGN.CENTER} or len(aligns) > 1:
        raise ValueError(f"Slide {box['slide']}, {box['name']}: table text must be left-aligned or centred")
    box["center"] = PP_ALIGN.CENTER in aligns
    box["middle"] = tc_pr.get("anchor") == "ctr"


def find_boxes(prs):
    """Text boxes and table cells with at least one company name to fill."""
    boxes = []

    def add(n, shape, owner):
        paras = [paragraph_chars(p._p) for p in owner.text_frame.paragraphs]
        if not any(COMPANY.search("".join(c for c, _ in p)) for p in paras):
            return None
        boxes.append({"slide": n, "id": shape.shape_id, "name": shape.name, "element": owner.text_frame._txBody, "paras": paras})
        return boxes[-1]

    for n, slide in enumerate(prs.slides, 1):
        for shape in slide.shapes:
            if shape.has_text_frame:
                box = add(n, shape, shape)
                if box:
                    box["shape"] = shape
                    set_area(box, slide)
            elif getattr(shape, "has_table", False) and shape.has_table:
                for i, row in enumerate(shape.table.rows):
                    for j, cell in enumerate(row.cells):
                        box = add(n, shape, cell)
                        if box:
                            box["cell"] = cell
                            set_cell_area(box, shape, i, j)
    return boxes


def export(src, dst, boxes=None):
    """Save src as PDF. With boxes, also check that their text can be laid out here."""
    import win32com.client
    app = win32com.client.DispatchEx("PowerPoint.Application")  # a new one each time: WPS quits with its last file
    pres = app.Presentations.Open(str(src), True, False, False)
    try:
        for box in boxes or []:
            if "cell" in box:
                continue
            shape = next(s for s in pres.Slides(box["slide"]).Shapes if s.Id == box["id"])
            frame = shape.TextFrame
            if frame.VerticalAnchor != 1 or any(
                    frame.TextRange.Paragraphs(i + 1).ParagraphFormat.Alignment != 1
                    for i in range(frame.TextRange.Paragraphs().Count)):
                raise ValueError(f"Slide {box['slide']}, {shape.Name}: only left-aligned text at the top is supported")
        pres.SaveAs(str(dst), 32)  # ppSaveAsPDF
    finally:
        pres.Close()
        try:
            if app.Presentations.Count == 0:
                app.Quit()
        except Exception:
            pass  # already closed


# --------------------------------------------------------------------------- layout
def page_chars(page):
    """Visible characters of a page in drawing order, and its bullets."""
    chars, bullets = [], []
    for block in page.get_text("rawdict", flags=0)["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                font = span["font"].split("+")[-1]
                for c in span["chars"]:
                    if c["c"].isspace() or c["c"] == "\u200b":
                        continue
                    item = {"c": c["c"], "x": c["origin"][0], "y": c["origin"][1], "size": round(span["size"], 2),
                            "font": font if font.startswith("Montserrat-") else "Montserrat-Regular",
                            "color": "%06X" % span["color"]}
                    (bullets if c["c"] in BULLETS else chars).append(item)
    return chars, bullets


def split_lines(chars):
    """Group characters into printed lines: a new one starts when x jumps back or the column changes."""
    lines = []
    for c in chars:
        if lines and c["x"] > lines[-1][-1]["x"] and abs(c["y"] - lines[-1][-1]["y"]) < c["size"]:
            lines[-1].append(c)
        else:
            lines.append([c])
    return lines


def baseline(line):
    return Counter(round(c["y"], 1) for c in line).most_common(1)[0][0]


def describe_box(box, page):
    chars, bullets = page_chars(page)
    wanted = "".join(c for p in box["paras"] for c, _ in p if not c.isspace())
    start = "".join(c["c"] for c in chars).find(wanted)
    if start < 0:
        raise ValueError(f"Slide {box['slide']}, {box['name']}: its text was not found in the PDF")
    pos, prev, last_col, paras = start, None, 0, []
    for source in box["paras"]:
        count = sum(not c.isspace() for c, _ in source)
        if not count:
            continue
        drawn = chars[pos:pos + count]
        pos += count
        lines = split_lines(drawn)
        base = [baseline(line) for line in lines]
        rise = {id(c): round(b - c["y"], 2) for line, b in zip(lines, base) for c in line}
        col = max(i for i, (x0, _) in enumerate(box["cols"]) if drawn[0]["x"] > x0 - 5)

        # Style each source character from the one drawn for it; spaces take the style before them
        text, styles, it, style = "", [], iter(drawn), None
        for c, hl in source:
            if not c.isspace():
                d = next(it)
                style = {"font": d["font"][11:], "size": d["size"], "color": d["color"], "rise": rise[id(d)]}
            text += c
            styles.append({**(style or {"font": drawn[0]["font"][11:], "size": drawn[0]["size"],
                                        "color": drawn[0]["color"], "rise": 0}), "hl": hl})

        fields = {m.start(): m.end() for m in COMPANY.finditer(text)}
        # The name loses its highlight, so it takes the colour of the plain text around it
        plain = next((st["color"] for c, st in zip(text, styles) if not st["hl"] and not c.isspace()), None)
        runs, i = [], 0
        while i < len(text):
            if i in fields:
                runs.append({"field": "COMPANY", **styles[i], "color": plain if styles[i]["hl"] and plain else styles[i]["color"], "hl": None})
                i = fields[i]
                continue
            if runs and "text" in runs[-1] and all(runs[-1][k] == v for k, v in styles[i].items()):
                runs[-1]["text"] += text[i]
            else:
                runs.append({"text": text[i], **styles[i]})
            i += 1
        for r in runs:
            for k in ("rise", "hl"):
                if not r[k]:
                    del r[k]

        steps = [b - a for a, b in zip(base, base[1:]) if b > a]
        x0 = box["cols"][col][0]
        second = lines[1] if len(lines) > 1 else lines[0]
        # The second line may be in the next column, so measure it from its own column
        second_x0 = max(x for x, _ in box["cols"] if second[0]["x"] > x - 5)
        para = {"first": round(lines[0][0]["x"] - x0, 2), "left": round(second[0]["x"] - second_x0, 2),
                "step": round(min(steps) if steps else drawn[0]["size"] * LINE_HEIGHT, 2),
                # Distance from the paragraph above; a paragraph that starts a column gets the usual one
                "gap": round(base[0] - prev, 2) if prev is not None and base[0] > prev else None, "runs": runs}
        if box.get("center"):
            para["first"] = para["left"] = 0
        for b in bullets:
            if abs(b["y"] - base[0]) < 1.5 and x0 - 5 < b["x"] < lines[0][0]["x"]:
                para["bullet"] = {"text": b["c"], "x": round(b["x"] - x0, 2), "font": "Regular", "size": b["size"], "color": b["color"]}
        if col > last_col:
            para["newCol"] = round(base[0], 2)  # height it starts at
        paras.append(para)
        prev = base[-1]
        box["last"] = prev
        last_col = max(i for i, (x, _) in enumerate(box["cols"]) if lines[-1][0]["x"] > x - 5)
        box.setdefault("top", base[0])
    usual = Counter(p["gap"] for p in paras if p["gap"]).most_common(1)
    for p in paras[1:]:
        p["gap"] = p["gap"] or (usual[0][0] if usual else p["step"])
    paras[0]["gap"] = 0
    extra = {"center": True} if box.get("center") else {}
    if box.get("middle"):
        extra["middle"] = round((box["top"] + box["last"]) / 2, 2)  # the text stays centred on this height
    return {**extra, "page": box["slide"], "top": round(box["top"], 2), "bottom": round(box["bottom"], 2),
            "cols": [[round(v, 2) for v in c] for c in box["cols"]], "paras": paras}


def small_font(path):
    """The font without layout tables and rare characters, so the PDF stays small."""
    font = TTFont(path)
    options = subset.Options()
    options.layout_features, options.hinting, options.notdef_outline = [], False, True
    s = subset.Subsetter(options)
    s.populate(unicodes=UNICODES)
    s.subset(font)
    out = io.BytesIO()
    font.save(out)
    return out.getvalue()


# --------------------------------------------------------------------------- main
def build(template, font_dir, out_zip):
    fonts = {f.stem[11:]: f.resolve() for f in Path(font_dir).glob("Montserrat-*.ttf")}
    prs = Presentation(template)
    tidy(prs)
    boxes = find_boxes(prs)
    gdi = ctypes.windll.gdi32
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp).resolve()
        prs.save(tmp / "full.pptx")
        for box in boxes:
            for t in box["element"].iter(A + "t"):
                t.text = ""
        prs.save(tmp / "blank.pptx")
        for f in fonts.values():  # available to PowerPoint until removed below; nothing is installed
            gdi.AddFontResourceW(str(f))
        try:
            export(tmp / "full.pptx", tmp / "full.pdf", boxes)
            export(tmp / "blank.pptx", tmp / "blank.pdf")
        finally:
            for f in fonts.values():
                gdi.RemoveFontResourceW(str(f))
        with pymupdf.open(tmp / "full.pdf") as full:
            used = {f[3].split("+")[-1] for page in full for f in page.get_fonts()}
            if not any(name.startswith("Montserrat") for name in used):
                raise ValueError("The PDF was exported without Montserrat")
            layout = {"boxes": [describe_box(b, full[b["slide"] - 1]) for b in boxes]}
        with pymupdf.open(tmp / "blank.pdf") as blank:
            pdf = blank.tobytes(garbage=3, deflate=True)
    names = sorted({x["font"] for b in layout["boxes"] for p in b["paras"] for x in [*p["runs"], p.get("bullet")] if x})
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("template.pdf", pdf)
        z.writestr("layout.json", json.dumps(layout, ensure_ascii=False, indent=1))
        for name in names:
            z.writestr(f"fonts/{name}.ttf", small_font(fonts[name]))
    count = sum("field" in r for b in layout["boxes"] for p in b["paras"] for r in p["runs"])
    print(f"{out_zip}: {count} company names in {len(boxes)} text boxes, fonts {names}")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    build(*sys.argv[1:])
