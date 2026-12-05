"""Export synchronized Markdown speaker script into a clean printable Word (.docx) handout."""
from pathlib import Path
import re
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_MD = REPO_ROOT / 'docs' / '第6组_结题答辩逐页讲稿与QA预案_升级终版.md'
OUT_DOCX = REPO_ROOT / 'docs' / '第6组_结题答辩逐页讲稿与QA预案_升级终版.docx'

NAVY = RGBColor(0x0F, 0x29, 0x4A)
BLUE = RGBColor(0x00, 0x66, 0xB3)
EMERALD = RGBColor(0x0D, 0x94, 0x88)
MUTED = RGBColor(0x47, 0x55, 0x69)
TEXT = RGBColor(0x1E, 0x29, 0x3B)


def set_font(run, *, size=11, bold=False, color=TEXT, name='Microsoft YaHei'):
    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn('w:rFonts'))
    if rfonts is None:
        rfonts = OxmlElement('w:rFonts')
        rpr.insert(0, rfonts)
    rfonts.set(qn('w:eastAsia'), name)


def shade_paragraph(paragraph, fill_hex):
    ppr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), fill_hex)
    ppr.append(shd)


def build_docx():
    raw = SRC_MD.read_text(encoding='utf-8')
    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Inches(0.75)
        sec.bottom_margin = Inches(0.75)
        sec.left_margin = Inches(0.85)
        sec.right_margin = Inches(0.85)

    # Title block
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(4)
    r = p.add_run('第 6 组《大数据项目实践》结题答辩逐页讲稿与 Q&A 预案')
    set_font(r, size=18, bold=True, color=NAVY)

    p2 = doc.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p2.paragraph_format.space_after = Pt(10)
    r2 = p2.add_run('福州大学 计算机与大数据学院  |  基于 JiuwenSwarm 的 Agent 科研论文自动生成系统  |  对应 19 页升级终版 PPT（约 13–14 分钟）')
    set_font(r2, size=9.5, color=MUTED)

    # Split into header metadata and slide sections
    parts = re.split(r'\n(?=## 第 \d+ 页：)', raw)
    # Render metadata bullets
    meta_box = doc.add_paragraph()
    meta_box.paragraph_format.space_before = Pt(2)
    meta_box.paragraph_format.space_after = Pt(10)
    meta_box.paragraph_format.line_spacing = 1.25
    shade_paragraph(meta_box, 'EEF5FC')
    for line in parts[0].splitlines():
        if line.startswith('- '):
            clean = re.sub(r'\*\*(.*?)\*\*', r'\1', line[2:].replace('`', ''))
            r = meta_box.add_run('▪ ' + clean + '\n')
            set_font(r, size=9.5, color=NAVY)

    for block in parts[1:]:
        lines = [ln.rstrip() for ln in block.splitlines()]
        heading = lines[0].lstrip('# ').strip()
        duration = ''
        script_lines = []
        transition = ''
        qa_pairs = []
        mode = None
        for ln in lines[1:]:
            if ln.startswith('- **建议用时**：'):
                duration = ln.split('：', 1)[1].strip()
            elif ln.startswith('### 逐字答辩讲稿'):
                mode = 'script'
            elif ln.startswith('### 换页过渡语'):
                mode = 'trans'
            elif ln.startswith('### 评委可能提问与应答预案'):
                mode = 'qa'
            elif ln.strip() == '---':
                continue
            elif mode == 'script' and ln.strip():
                script_lines.append(ln.strip())
            elif mode == 'trans' and ln.startswith('>'):
                transition = ln.lstrip('> ').strip()
            elif mode == 'qa' and ln.startswith('- **问**：'):
                qa_pairs.append([ln.split('：', 1)[1].strip(), ''])
            elif mode == 'qa' and ln.startswith('- **答**：') and qa_pairs:
                qa_pairs[-1][1] = ln.split('：', 1)[1].strip()

        # Slide header banner
        hp = doc.add_paragraph()
        hp.paragraph_format.space_before = Pt(10)
        hp.paragraph_format.space_after = Pt(4)
        hp.paragraph_format.keep_with_next = True
        shade_paragraph(hp, '0F294A')
        hr = hp.add_run(f'  {heading}    （建议用时：{duration}）')
        set_font(hr, size=12, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))

        # Script body
        sp = doc.add_paragraph()
        sp.paragraph_format.space_before = Pt(3)
        sp.paragraph_format.space_after = Pt(5)
        sp.paragraph_format.line_spacing = 1.38
        sp.paragraph_format.first_line_indent = Inches(0.28)
        sr = sp.add_run(' '.join(script_lines))
        set_font(sr, size=11, color=TEXT)

        # Transition
        if transition:
            tp = doc.add_paragraph()
            tp.paragraph_format.space_before = Pt(1)
            tp.paragraph_format.space_after = Pt(5)
            tr1 = tp.add_run('【换页过渡】')
            set_font(tr1, size=10, bold=True, color=BLUE)
            tr2 = tp.add_run(transition)
            set_font(tr2, size=10, color=MUTED)

        # Q&A box
        for q, a in qa_pairs:
            qp = doc.add_paragraph()
            qp.paragraph_format.space_before = Pt(2)
            qp.paragraph_format.space_after = Pt(6)
            qp.paragraph_format.line_spacing = 1.28
            shade_paragraph(qp, 'ECFDF5')
            qr1 = qp.add_run('【评委可能提问】')
            set_font(qr1, size=9.8, bold=True, color=EMERALD)
            qr2 = qp.add_run(q + '\n')
            set_font(qr2, size=9.8, bold=True, color=NAVY)
            ar1 = qp.add_run('【应答要点】')
            set_font(ar1, size=9.8, bold=True, color=BLUE)
            ar2 = qp.add_run(a)
            set_font(ar2, size=9.8, color=TEXT)

    doc.save(str(OUT_DOCX))
    print(f'Saved printable Word speaker script ({len(parts)-1} slides): {OUT_DOCX}')


if __name__ == '__main__':
    build_docx()
