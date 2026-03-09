"""
导出为格式化 Word 文档 (.docx)
"""

import io
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH


def _add_heading(doc, text, level=1):
    h = doc.add_heading(text, level=level)
    return h


def _add_para(doc, text, bold=False, color=None, size=11):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.size = Pt(size)
    if bold:
        run.bold = True
    if color:
        run.font.color.rgb = RGBColor(*color)
    return p


def _add_event_block(doc, events, event_type="suppress"):
    is_sup = event_type == "suppress"
    color = (220, 38, 38) if is_sup else (22, 163, 74)
    icon = "\u25bc" if is_sup else "\u25b2"

    for i, evt in enumerate(events):
        p = doc.add_paragraph()
        num_run = p.add_run(f"  {icon} #{i+1}  {evt.get('source', '?')}  ")
        num_run.font.size = Pt(11)
        num_run.bold = True
        num_run.font.color.rgb = RGBColor(*color)

        content_run = p.add_run(evt.get("content", ""))
        content_run.font.size = Pt(10.5)

        if evt.get("impact"):
            impact_p = doc.add_paragraph()
            impact_p.paragraph_format.left_indent = Inches(0.4)
            icon2 = "\U0001f4a5" if is_sup else "\u2728"
            r = impact_p.add_run(f"    {icon2} {evt['impact']}")
            r.font.size = Pt(10)
            r.font.color.rgb = RGBColor(100, 116, 139)


def generate_docx(data: dict) -> bytes:
    """
    接收完整的分析数据，生成 .docx 文件的字节流。
    data 结构:
      filename, total_word_count:{chinese_chars, total_chars},
      modules:[{module_id, title, word_count/chinese_chars, ...}],
      core_summary, module_summaries:[{title, summary, rhythm:{...}}]
    """
    doc = Document()

    style = doc.styles['Normal']
    style.font.name = 'PingFang SC'
    style.font.size = Pt(11)

    # ── Title ──
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title_p.add_run(f"{data.get('filename', '小说')} \u2014 \u5206\u6790\u62a5\u544a")
    title_run.font.size = Pt(22)
    title_run.bold = True

    doc.add_paragraph("")

    # ── Overview ──
    _add_heading(doc, "\u6982\u89c8", level=1)
    twc = data.get("total_word_count", {})
    modules = data.get("modules", [])
    ms_list = data.get("module_summaries", [])

    total_sup = sum(len(m.get("rhythm", {}).get("suppressions", [])) for m in ms_list)
    total_imp = sum(len(m.get("rhythm", {}).get("improvements", [])) for m in ms_list)
    emo = f"{total_sup / total_imp:.1f}" if total_imp > 0 else ("\u221e" if total_sup > 0 else "0")

    overview_items = [
        f"\u603b\u5b57\u6570\uff08\u4e2d\u6587\uff09\uff1a{twc.get('chinese_chars', 0):,}",
        f"\u6a21\u5757\u6570\uff1a{len(modules)}",
        f"\u6253\u538b\u603b\u6b21\u6570\uff1a{total_sup}",
        f"\u597d\u8f6c\u603b\u6b21\u6570\uff1a{total_imp}",
        f"\u60c5\u7eea\u7cfb\u6570\uff08\u6253\u538b/\u597d\u8f6c\uff09\uff1a{emo}\uff08\u7cfb\u6570\u8d8a\u5927\uff0c\u60c5\u7eea\u91ca\u653e\u8d8a\u5f3a\u70c8\uff09",
    ]
    for item in overview_items:
        doc.add_paragraph(item, style='List Bullet')

    doc.add_paragraph("")

    # ── Core Summary ──
    _add_heading(doc, "\u6838\u5fc3\u5185\u5bb9\u603b\u7ed3\uff08\u4eba\u7269\u5173\u7cfb + \u51b2\u7a81\uff09", level=1)
    core = data.get("core_summary", "")
    for line in core.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("### "):
            _add_heading(doc, stripped[4:], level=3)
        elif stripped.startswith("## "):
            _add_heading(doc, stripped[3:], level=2)
        elif stripped.startswith("# "):
            _add_heading(doc, stripped[2:], level=2)
        elif stripped.startswith("- "):
            doc.add_paragraph(stripped[2:], style='List Bullet')
        elif stripped == "---":
            doc.add_paragraph("").runs  # spacer
        else:
            _add_para(doc, stripped)

    doc.add_page_break()

    # ── Module Analysis ──
    _add_heading(doc, "\u6a21\u5757\u5206\u6790", level=1)

    rhythm_map = {m.get("module_id"): m for m in ms_list}

    for mod in modules:
        mid = mod.get("module_id", "")
        chars = mod.get("word_count", mod).get("chinese_chars", mod.get("chinese_chars", 0))
        title_text = mod.get("title", f"\u7b2c {mid} \u90e8\u5206")

        _add_heading(doc, f"{title_text}\uff08{chars:,} \u5b57\uff09", level=2)

        ms = rhythm_map.get(mid, {})
        rhythm = ms.get("rhythm", {})
        sups = rhythm.get("suppressions", [])
        imps = rhythm.get("improvements", [])

        # Summary
        if ms.get("summary"):
            _add_para(doc, "\u6897\u6982\uff1a", bold=True, size=11)
            _add_para(doc, ms["summary"], size=10.5)

        # Trend
        if rhythm.get("overall_trend"):
            _add_para(doc, f"\u6574\u4f53\u8d70\u5411\uff1a{rhythm['overall_trend']} \u2014 {rhythm.get('overall_summary', '')}",
                       bold=True, size=10.5)

        # Suppressions
        if sups:
            _add_para(doc, f"\u6253\u538b\u4e8b\u4ef6\uff08{len(sups)} \u6b21\uff09\uff1a", bold=True, color=(220, 38, 38))
            _add_event_block(doc, sups, "suppress")

        # Improvements
        if imps:
            _add_para(doc, f"\u597d\u8f6c\u4e8b\u4ef6\uff08{len(imps)} \u6b21\uff09\uff1a", bold=True, color=(22, 163, 74))
            _add_event_block(doc, imps, "improve")

        if not sups and not imps:
            _add_para(doc, "\u672c\u6a21\u5757\u672a\u68c0\u6d4b\u5230\u660e\u663e\u7684\u6253\u538b/\u597d\u8f6c\u4e8b\u4ef6", color=(100, 116, 139), size=10)

        doc.add_paragraph("")  # spacer

    # ── Save to bytes ──
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue()
