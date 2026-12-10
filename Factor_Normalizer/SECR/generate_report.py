"""Fill the Inspired ESG SECR template from JSON and export to PDF."""
import copy
import json
import re
from pathlib import Path

from lxml import etree
from pptx import Presentation

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"a": A, "p": P}
EMU_IN = 914400


def qa(tag):
    return "{%s}%s" % (A, tag)


def qp(tag):
    return "{%s}%s" % (P, tag)


HERE = Path(__file__).resolve().parent


class SafeDict(dict):
    """format_map helper that keeps unknown {KEYS} visible and records them."""

    missing = set()

    def __missing__(self, key):
        SafeDict.missing.add(key)
        return "{%s}" % key


def fmt(template, ctx):
    if not isinstance(template, str):
        return template
    return template.format_map(SafeDict(ctx))


# --------------------------------------------------------------------------- data
def load_data(data_dir, files):
    """Return (merged context, {file stem: dict}). Scalars of every file are merged;
    later files in `files` win. Lists/dicts stay addressable by key in the merged dict too."""
    per_file, ctx = {}, {}
    for name in files:
        path = data_dir / name
        if not path.exists():
            print(f"WARNING: data file missing: {name}")
            continue
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        per_file[name] = d
        for k, v in d.items():
            if k in ctx and ctx[k] != v and isinstance(v, (str, int, float)):
                print(f"WARNING: {k!r} differs between data files ({ctx[k]!r} vs {v!r} in {name}); using the later one")
            ctx[k] = v
    return ctx, per_file


# --------------------------------------------------------------------------- highlight helpers
def is_hl(run):
    rpr = run.find(qa("rPr"))
    return rpr is not None and rpr.find(qa("highlight")) is not None


def strip_hl(run):
    rpr = run.find(qa("rPr"))
    if rpr is not None:
        for h in rpr.findall(qa("highlight")):
            rpr.remove(h)


def run_text(run):
    t = run.find(qa("t"))
    return (t.text or "") if t is not None else ""


def hl_groups(p_el):
    """Contiguous highlighted runs of a paragraph, as lists of run elements."""
    groups, cur = [], []
    for ch in p_el:
        if ch.tag == qa("r") and is_hl(ch):
            cur.append(ch)
        else:
            if cur:
                groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def group_text(g):
    return "".join(run_text(r) for r in g)


def _sib_run(el, direction):
    sib = el.getprevious() if direction < 0 else el.getnext()
    return sib if sib is not None and sib.tag == qa("r") else None


def _set_run_text(run, text):
    t = run.find(qa("t"))
    if t is not None:
        t.text = text


def replace_group(g, new_text):
    """Replace a highlighted group. Brackets that belong to the placeholder but sit in
    neighbouring unhighlighted runs ("[" + HL "COMPANY" + "]") are removed with it."""
    first, last = g[0], g[-1]
    old = group_text(g)
    prev, nxt = _sib_run(first, -1), _sib_run(last, 1)
    net = old.count("[") - old.count("]")
    if net > 0 and nxt is not None:
        txt = run_text(nxt)
        while net > 0 and txt.startswith("]"):
            txt, net = txt[1:], net - 1
        _set_run_text(nxt, txt)
    elif net < 0 and prev is not None:
        txt = run_text(prev)
        while net < 0 and txt.endswith("["):
            txt, net = txt[:-1], net + 1
        _set_run_text(prev, txt)
    elif net == 0 and "[" not in old and prev is not None and nxt is not None             and run_text(prev).endswith("[") and run_text(nxt).startswith("]"):
        _set_run_text(prev, run_text(prev)[:-1])
        _set_run_text(nxt, run_text(nxt)[1:])
    if new_text.endswith("%") and nxt is not None and run_text(nxt).startswith("%"):
        _set_run_text(nxt, run_text(nxt)[1:])
    t = first.find(qa("t"))
    if t is None:
        t = etree.SubElement(first, qa("t"))
    t.text = new_text
    for extra in g[1:]:
        extra.getparent().remove(extra)
    strip_hl(first)


def paragraph_text(p_el):
    return "".join(run_text(r) for r in p_el.iter(qa("r")))


def walk_text_units(slide_el):
    """Yield (path, a:p element) for every paragraph in shapes/tables of a slide."""
    for sh in slide_el.iter(qp("sp"), qp("graphicFrame")):
        cnv = sh.find(".//p:cNvPr", NS)
        sid = cnv.get("id")
        tbl = sh.find(".//a:tbl", NS)
        if tbl is not None:
            for ri, tr in enumerate(tbl.findall("a:tr", NS)):
                for ci, tc in enumerate(tr.findall("a:tc", NS)):
                    for pi, p in enumerate(tc.findall("a:txBody/a:p", NS)):
                        yield f"id{sid}.r{ri}.c{ci}.p{pi}", p
        else:
            for pi, p in enumerate(sh.findall("p:txBody/a:p", NS)):
                yield f"id{sid}.p{pi}", p


def find_shape(slide_el, sid):
    for sh in slide_el.iter(qp("sp"), qp("graphicFrame")):
        if sh.find(".//p:cNvPr", NS).get("id") == str(sid):
            return sh
    raise KeyError(f"shape id {sid} not found")


# --------------------------------------------------------------------------- text replacement
def apply_text_rules(prs, mapping, ctx, report):
    for sk, rules in mapping.get("text", {}).items():
        slide = prs.slides[int(sk) - 1]
        el = slide._element
        units = dict(walk_text_units(el))
        for path, groups_map in rules.items():
            p = units.get(path)
            if p is None:
                report.append(f"slide {sk}: path {path} not found")
                continue
            groups = hl_groups(p)
            for gi, tpl in groups_map.items():
                gi = int(gi)
                if gi >= len(groups):
                    report.append(f"slide {sk}: {path} has no group g{gi}")
                    continue
                g = groups[gi]
                new = group_text(g) if tpl is None else fmt(tpl, ctx)
                replace_group(g, new)
    # whitespace-only highlights are cosmetic: drop the highlight, keep the text
    for slide in prs.slides:
        for _, p in walk_text_units(slide._element):
            for g in hl_groups(p):
                if not group_text(g).strip():
                    for r in g:
                        strip_hl(r)


def apply_literal_text(prs, mapping, ctx):
    """Whole-paragraph overrides {slide: {path: template}}: used for paragraphs where the
    highlight does not mark the full replaced text (e.g. conditional sentences)."""
    for sk, rules in mapping.get("paragraph_text", {}).items():
        slide = prs.slides[int(sk) - 1]
        units = dict(walk_text_units(slide._element))
        for path, tpl in rules.items():
            set_paragraph_text(units[path], fmt(tpl, ctx))


def set_paragraph_text(p_el, text):
    runs = [r for r in p_el if r.tag == qa("r")]
    if not runs:
        r = etree.SubElement(p_el, qa("r"))
        etree.SubElement(r, qa("t"))
        end = p_el.find(qa("endParaRPr"))
        if end is not None:
            p_el.remove(r)
            end.addprevious(r)
        runs = [r]
    first = runs[0]
    t = first.find(qa("t"))
    t.text = text
    for r in runs[1:]:
        p_el.remove(r)
    for r in p_el.findall(qa("br")):
        p_el.remove(r)
    strip_hl(first)


def truthy(v):
    return str(v).strip().lower() not in ("", "false", "no", "0", "none", "null")


def structural_ops(prs, mapping, ctx, report):
    """Conditional paragraph removal and repeated blocks. Paragraph paths are resolved once per
    slide before anything is added or removed so indices stay valid."""
    cache = {}

    def units(slide_no):
        if slide_no not in cache:
            cache[slide_no] = dict(walk_text_units(prs.slides[slide_no - 1]._element))
        return cache[slide_no]

    for cond in mapping.get("conditional", []):
        p = units(cond["slide"]).get(cond["path"])
        if p is None:
            report.append(f"conditional: slide {cond['slide']} path {cond['path']} not found")
            continue
        val = ctx.get(cond["key"], "")
        keep = (str(val) == str(cond["equals"])) if "equals" in cond else truthy(val)
        if not keep:
            p.getparent().remove(p)
    for spec in mapping.get("repeat", []):
        u = units(spec["slide"])
        paras = [u[p] for p in spec["paths"]]
        parent = paras[0].getparent()
        insert_after = paras[-1]
        for item in ctx.get(spec["data"], []):
            c = dict(ctx)
            c.update(item)
            for tpl_p, text_tpl in zip(paras, spec["templates"]):
                new_p = copy.deepcopy(tpl_p)
                set_paragraph_text(new_p, fmt(text_tpl, c))
                insert_after.addnext(new_p)
                insert_after = new_p
        for p in paras:
            parent.remove(p)


def sweep_tokens(prs, mapping, ctx):
    """Replace leftover single-run bracket tokens (e.g. unhighlighted [COMPANY])."""
    tokens = mapping.get("token_sweep", {})
    for slide in prs.slides:
        for r in slide._element.iter(qa("r")):
            t = r.find(qa("t"))
            if t is None or not t.text or "[" not in t.text:
                continue
            for tok, key in tokens.items():
                if tok in t.text and key in ctx:
                    t.text = t.text.replace(tok, str(ctx[key]))


def apply_logo(prs, mapping, ctx, report):
    """Swap the [CLIENT LOGO] text box for a picture when CLIENT_LOGO_PATH points to a file."""
    spec = mapping.get("logo")
    if not spec:
        return
    path = ctx.get(spec["data"], "")
    if not path:
        return
    path = Path(path)
    if not path.is_absolute():
        path = HERE / path
    if not path.exists():
        report.append(f"logo file not found: {path}")
        return
    slide = prs.slides[spec["slide"] - 1]
    box = next(sh for sh in slide.shapes if sh.shape_id == spec["shape_id"])
    pic = slide.shapes.add_picture(str(path), box.left, box.top)
    scale = min(box.width / pic.width, box.height / pic.height)
    pic.width, pic.height = int(pic.width * scale), int(pic.height * scale)
    box._element.getparent().remove(box._element)


def replace_charts(prs, mapping, ctx, report):
    from pptx.chart.data import CategoryChartData
    for spec in mapping.get("charts", []):
        slide = prs.slides[spec["slide"] - 1]
        shape = next(s for s in slide.shapes if s.shape_id == spec["shape_id"])
        data = ctx.get(spec["data"])
        if not data:
            report.append(f"chart on slide {spec['slide']}: no data for {spec['data']}")
            continue
        cd = CategoryChartData()
        cd.categories = [fmt(c, ctx) for c in data["CATEGORIES"]]
        for ser in data["SERIES"]:
            vals = [float(str(v).replace(",", "")) if str(v).strip() else None for v in ser["VALUES"]]
            cd.add_series(ser["NAME"], vals)
        chart = shape.chart
        ext = chart._chartSpace.find("{http://schemas.openxmlformats.org/drawingml/2006/chart}externalData")
        if ext is not None:  # template links an external workbook; switch to an embedded one
            rid = ext.get("{%s}id" % R)
            chart._chartSpace.remove(ext)
            if rid in chart.part.rels:
                chart.part.rels.pop(rid)
        C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
        for cat_ax in chart._chartSpace.iter(C + "catAx"):  # template fakes year labels with a spaced axis title
            title = cat_ax.find(C + "title")
            if title is not None:
                cat_ax.remove(title)
        us = chart._chartSpace.find("{http://schemas.openxmlformats.org/drawingml/2006/chart}userShapes")
        if us is not None:  # hand-placed FY labels from the template would overlap the real categories
            rid = us.get("{%s}id" % R)
            chart._chartSpace.remove(us)
            if rid in chart.part.rels:
                chart.part.rels.pop(rid)
        chart.replace_data(cd)


# --------------------------------------------------------------------------- tables
def cell_set_text(tc, text, fallback_rpr=None):
    p = tc.find("a:txBody/a:p", NS)
    for extra_p in tc.findall("a:txBody/a:p", NS)[1:]:
        extra_p.getparent().remove(extra_p)
    runs = [r for r in p if r.tag == qa("r")]
    rpr = None
    if runs:
        rpr_src = runs[0].find(qa("rPr"))
        rpr = copy.deepcopy(rpr_src) if rpr_src is not None else None
    for r in runs:
        p.remove(r)
    for br in p.findall(qa("br")):
        p.remove(br)
    end = p.find(qa("endParaRPr"))
    if rpr is None:
        src = end if end is not None else fallback_rpr
        if src is not None:
            rpr = copy.deepcopy(src)
            rpr.tag = qa("rPr")
    if rpr is not None:
        for h in rpr.findall(qa("highlight")):
            rpr.remove(h)
    text = "" if text is None else str(text).replace("₂", "2")
    pieces = re.split(r"(?<=CO)(2)", text)  # CO2 -> CO with a subscript 2, as in the template
    new_runs = []
    for piece in pieces:
        if piece == "":
            continue
        r = etree.Element(qa("r"))
        piece_rpr = copy.deepcopy(rpr) if rpr is not None else None
        if piece_rpr is not None:
            if piece == "2" and new_runs and run_text(new_runs[-1]).endswith("CO"):
                piece_rpr.set("baseline", "-25000")
            r.append(piece_rpr)
        t = etree.SubElement(r, qa("t"))
        t.text = piece
        new_runs.append(r)
    if not new_runs:
        r = etree.Element(qa("r"))
        if rpr is not None:
            r.append(rpr)
        etree.SubElement(r, qa("t")).text = ""
        new_runs.append(r)
    for r in new_runs:
        if end is not None:
            end.addprevious(r)
        else:
            p.append(r)


def row_cells(tr):
    return tr.findall("a:tc", NS)


def build_rows(spec, ctx):
    """Return [(prototype row index, [cell strings or None])] for a table spec."""
    kind = spec["builder"]
    cols = spec["columns"]
    out = []
    if kind == "rows":
        for row in ctx[spec["data"]]:
            proto = spec["kinds"].get(row.get(spec.get("kind_field", "type")), spec.get("default_kind"))
            if proto is None:
                raise KeyError(f"no row kind for {row} in table {spec['data']}")
            out.append((proto, [fmt(row.get(c), ctx) for c in cols]))
    elif kind == "scope":
        data = ctx[spec["data"]]
        for sc in data["SCOPES"]:
            tot = sc["TOTAL"]
            out.append((spec["kinds"]["scope"], [fmt(sc["LABEL"], ctx)] + [tot.get(c) for c in cols[1:]]))
            for u in sc["UTILITIES"]:
                out.append((spec["kinds"]["utility"], [fmt(u["NAME"], ctx)] + [u.get(c) for c in cols[1:]]))
        gt = data["GRAND_TOTAL"]
        out.append((spec["kinds"]["total"], [fmt(data.get("GRAND_TOTAL_LABEL", "Total"), ctx)]
                    + [gt.get(c) for c in cols[1:]]))
    else:
        raise ValueError(kind)
    return out


def apply_tables(prs, mapping, ctx, report):
    for spec in mapping.get("tables", []):
        slide = prs.slides[spec["slide"] - 1]
        frame = find_shape(slide._element, spec["shape_id"])
        tbl = frame.find(".//a:tbl", NS)
        rows = tbl.findall("a:tr", NS)
        hdr = spec["header_rows"]
        protos = [copy.deepcopy(r) for r in rows]
        orig_h = sum(int(r.get("h")) for r in rows)
        for r in rows[hdr:]:
            tbl.remove(r)
        new_rows = build_rows(spec, ctx)
        blank = spec.get("blank_kind")
        while blank is not None and len(new_rows) < spec.get("min_rows", 0):
            new_rows.append((blank, ["" for _ in spec["columns"]]))
        for proto_idx, cells in new_rows:
            tr = copy.deepcopy(protos[proto_idx])
            tcs = row_cells(tr)
            # first column label cell supplies fallback run properties
            fb = None
            lab_r = tcs[0].find(".//a:r/a:rPr", NS)
            if lab_r is not None:
                fb = lab_r
            for ci, val in enumerate(cells):
                if val is None or ci >= len(tcs):
                    continue
                cell_set_text(tcs[ci], val, fb)
            for tc in tcs:  # clear any leftover highlights in untouched cells
                for r in tc.iter(qa("r")):
                    strip_hl(r)
            tbl.append(tr)
        grow_layout(slide, frame, tbl, orig_h, spec, report)


def grow_layout(slide, frame, tbl, orig_h, spec, report):
    """Resize the table frame and push shapes below it down when rows were added."""
    rows = tbl.findall("a:tr", NS)
    new_h = sum(int(r.get("h")) for r in rows)
    off = frame.find("p:xfrm/a:off", NS)
    ext = frame.find("p:xfrm/a:ext", NS)
    if off is None or ext is None:
        return
    top = int(off.get("y"))
    old_bottom = top + orig_h
    slide_h = slide.part.package.presentation_part.presentation.slide_height
    limit = slide_h - int(0.35 * EMU_IN)
    delta = new_h - orig_h
    below, backdrops = [], []
    for sh in slide._element.iter(qp("sp"), qp("graphicFrame")):
        if sh is frame:
            continue
        o = sh.find("p:xfrm/a:off", NS)
        if o is None:
            o = sh.find("p:spPr/a:xfrm/a:off", NS)
        if o is None:
            continue
        ext_s = sh.find("p:xfrm/a:ext", NS)
        if ext_s is None:
            ext_s = sh.find("p:spPr/a:xfrm/a:ext", NS)
        w = int(ext_s.get("cx")) if ext_s is not None else 10**9
        y = int(o.get("y"))
        if w < 400000:  # page-number boxes
            continue
        if y == top and ext_s is not None and abs(int(ext_s.get("cy")) - orig_h) < 20000:
            backdrops.append(ext_s)  # panel drawn behind the table
        elif y >= top + int(orig_h * 0.8):
            below.append(o)
    max_bottom = top + new_h
    if delta > 0:
        for o in below:
            max_bottom = max(max_bottom, int(o.get("y")) + delta)
    if delta > 0 and max_bottom > limit:
        # not enough room: squeeze row heights down to a 0.2in minimum
        min_h = int(0.2 * EMU_IN)
        need = max_bottom - limit
        for r in rows:
            h = int(r.get("h"))
            cut = min(need // len(rows) + 1, max(0, h - min_h))
            r.set("h", str(h - cut))
        new_h = sum(int(r.get("h")) for r in rows)
        delta = new_h - orig_h
        report.append(f"slide {spec['slide']}: table grew, row heights reduced to fit")
    ext.set("cy", str(new_h))
    for b in backdrops:
        b.set("cy", str(int(b.get("cy")) + delta))
    if delta > 0:
        for o in below:
            o.set("y", str(int(o.get("y")) + delta))


# --------------------------------------------------------------------------- slide removal
def delete_slides(prs, numbers):
    sld_ids = prs.slides._sldIdLst
    ids = list(sld_ids)
    for n in sorted(numbers, reverse=True):
        sld = ids[n - 1]
        prs.part.drop_rel(sld.get("{%s}id" % R))
        sld_ids.remove(sld)


# --------------------------------------------------------------------------- validation
TOKEN_RE = re.compile(r"\[[^\]]*\]|XX|DELETE|DD/MM/YYYY|\{[A-Za-z_0-9]+\}|\{\{")


def validate(prs):
    problems = []
    for n, slide in enumerate(prs.slides, 1):
        for path, p in walk_text_units(slide._element):
            if hl_groups(p):
                problems.append((n, path, "highlight remains", group_text(hl_groups(p)[0])[:60]))
            txt = paragraph_text(p)
            m = TOKEN_RE.search(txt)
            if m:
                problems.append((n, path, "unresolved token", m.group(0)))
    return problems


# --------------------------------------------------------------------------- pdf
def export_pdf(pptx_path):
    pdf_path = pptx_path.with_suffix(".pdf")
    try:
        import win32com.client
    except ImportError:
        print("pywin32 not installed: pip install pywin32")
        return None
    app = pres = None
    try:
        app = win32com.client.Dispatch("PowerPoint.Application")
        pres = app.Presentations.Open(str(pptx_path.resolve()), WithWindow=False)
        pres.SaveAs(str(pdf_path.resolve()), 32)  # ppSaveAsPDF
    except Exception as exc:  # COM errors are varied
        print(f"PDF export failed ({exc}). PowerPoint is required; the .pptx was still written.")
        return None
    finally:
        if pres is not None:
            pres.Close()
        if app is not None:
            app.Quit()
    return pdf_path


# --------------------------------------------------------------------------- main

def generate_report(input_dict: dict) -> str:
    """Generate a report from a dictionary of configuration values.

    Args:
        input_dict (dict): Mapping containing the report inputs and CLI options.

    Returns:
        str: JSON string describing the success or failure of the generation.
    """
    try:
        template = input_dict.get("template", str(HERE / "Inspired ESG_SECR_Report_TEMPLATE.pptx"))
        data_dir = input_dict.get("data_dir", str(HERE))
        mapping_path = input_dict.get("mapping", str(HERE / "mapping.json"))
        out_dir = input_dict.get("out_dir", str(HERE / "output"))
        out_name = input_dict.get("out_name")
        should_list_fields = bool(input_dict.get("list_fields", False))
        no_pdf = bool(input_dict.get("no_pdf", False))
        allow_unresolved = bool(input_dict.get("allow_unresolved", False))

        prs = Presentation(template)
        if should_list_fields:
            fields = []
            for n, slide in enumerate(prs.slides, 1):
                for path, p in walk_text_units(slide._element):
                    groups = hl_groups(p)
                    if groups:
                        fields.append({"slide": n, "path": path, "groups": [group_text(g) for g in groups]})
            return json.dumps({"status": "success", "result": {"mode": "list_fields", "fields": fields}})

        with open(mapping_path, encoding="utf-8") as fh:
            mapping = json.load(fh)
        ctx, _ = load_data(Path(data_dir), mapping["data_files"])
        report = []

        apply_text_rules(prs, mapping, ctx, report)
        apply_literal_text(prs, mapping, ctx)
        apply_tables(prs, mapping, ctx, report)
        replace_charts(prs, mapping, ctx, report)
        apply_logo(prs, mapping, ctx, report)
        structural_ops(prs, mapping, ctx, report)
        sweep_tokens(prs, mapping, ctx)

        remove = set(mapping.get("remove_slides", []))
        for flag, slides in mapping.get("optional_slides", {}).items():
            if str(ctx.get(flag, "true")).lower() in ("false", "no", "0"):
                remove.update(slides)
        problems = validate(prs)
        problems = [p for p in problems if p[0] not in remove]
        delete_slides(prs, remove)

        out_dir_path = Path(out_dir)
        out_dir_path.mkdir(parents=True, exist_ok=True)
        name = out_name or fmt(mapping.get("output_name", "SECR_Report"), ctx)
        out = out_dir_path / f"{name}.pptx"
        prs.save(out)

        summary = {}
        for n, path, kind, sample in problems:
            e = summary.setdefault((n, kind, sample), [0, path])
            e[0] += 1
        problem_summary = [{
            "slide": n,
            "kind": kind,
            "sample": sample,
            "count": count,
            "first_path": first,
        } for (n, kind, sample), (count, first) in sorted(summary.items())]

        pdf_path = None
        if not no_pdf:
            pdf_path = export_pdf(out)

        result = {
            "status": "success",
            "pptx_path": str(out),
            "pdf_path": str(pdf_path) if pdf_path else None,
            "report": report,
            "missing_data_keys": sorted(SafeDict.missing),
            "problems": problem_summary,
            "allow_unresolved": allow_unresolved,
        }

        if (problems or SafeDict.missing) and not allow_unresolved:
            result["status"] = "warning"
            result["warning"] = f"{len(problems)} unresolved item(s). Re-run with allow_unresolved=True to export anyway."

        return json.dumps(result)
    except Exception as exc:
        return json.dumps({"status": "error", "error": str(exc)})


if __name__ == "__main__":
    print(generate_report({
        "template": r"X:\Automation Anywhere\Automation Processes\Environmental Social and Governance\Streamlined Energy & Carbon Reporting\Template\Inspired ESG_SECR_Report_TEMPLATE.pptx",
        "data_dir": r"X:\Automation Anywhere\Automation Processes\Environmental Social and Governance\Streamlined Energy & Carbon Reporting\Input\Report\Data",
        "mapping": r"X:\Automation Anywhere\Automation Processes\Environmental Social and Governance\Streamlined Energy & Carbon Reporting\Config\secr_report_mapping.json",
        "out_dir": r"X:\Automation Anywhere\Automation Processes\Environmental Social and Governance\Streamlined Energy & Carbon Reporting\Input\Report",
        "allow_unresolved": True,
    }))
