"""Build Group 6 Final Defense PPT (19 slides, 16:9 widescreen) + synchronized speaker script & Q&A.

Outputs:
  - docs/第6组_结题答辩PPT_升级终版.pptx
  - docs/第6组_结题答辩逐页讲稿与QA预案_升级终版.md

Design principles:
  - Assertion-evidence layout, classroom-projector high contrast, zero leaked secrets
  - Every metric traced strictly to real repo experiments, ledgers, and test runs
  - Embedded slide notes synchronized 1:1 with the standalone Markdown defense script
"""
from pathlib import Path
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

REPO_ROOT = Path(__file__).resolve().parents[1]
CHART_DIR = REPO_ROOT / 'docs' / 'assets' / 'defense_v2'
OUT_PPTX = REPO_ROOT / 'docs' / '第6组_结题答辩PPT_升级终版.pptx'
OUT_SCRIPT = REPO_ROOT / 'docs' / '第6组_结题答辩逐页讲稿与QA预案_升级终版.md'

# Palette
C_NAVY = RGBColor(0x0F, 0x29, 0x4A)
C_NAVY_DEEP = RGBColor(0x0A, 0x1D, 0x36)
C_BLUE = RGBColor(0x00, 0x66, 0xB3)
C_CYAN = RGBColor(0x00, 0x97, 0xA7)
C_EMERALD = RGBColor(0x0D, 0x94, 0x88)
C_AMBER = RGBColor(0xD9, 0x77, 0x06)
C_CORAL = RGBColor(0xD9, 0x48, 0x48)
C_TEXT = RGBColor(0x1E, 0x29, 0x3B)
C_MUTED = RGBColor(0x47, 0x55, 0x69)
C_LIGHT_TEXT = RGBColor(0xCB, 0xD5, 0xE1)
C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
C_BG = RGBColor(0xF7, 0xF9, 0xFC)
C_CARD = RGBColor(0xFF, 0xFF, 0xFF)
C_BORDER = RGBColor(0xD6, 0xE1, 0xEE)
C_BLUE_BG = RGBColor(0xEE, 0xF5, 0xFC)
C_EMERALD_BG = RGBColor(0xEC, 0xFD, 0xF5)
C_AMBER_BG = RGBColor(0xFF, 0xFB, 0xEB)
C_CORAL_BG = RGBColor(0xFE, 0xF2, 0xF2)
C_CODE_BG = RGBColor(0x13, 0x20, 0x33)

FONT_CN = 'Microsoft YaHei'
FONT_MONO = 'Consolas'
TOTAL_SLIDES = 19

SCRIPT_RECORDS = []


def set_bg(slide, color):
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


def add_rect(slide, x, y, w, h, *, fill=C_CARD, line=C_BORDER, line_w=1.0, rounded=True):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE
    sh = slide.shapes.add_shape(shape_type, Inches(x), Inches(y), Inches(w), Inches(h))
    if rounded:
        sh.adjustments[0] = 0.04
    if fill is not None:
        sh.fill.solid()
        sh.fill.fore_color.rgb = fill
    else:
        sh.fill.background()
    if line is not None:
        sh.line.color.rgb = line
        sh.line.width = Pt(line_w)
    else:
        sh.line.fill.background()
    sh.shadow.inherit = False
    return sh


def add_text(slide, x, y, w, h, text, *, size=12, bold=False, color=C_TEXT,
             align=PP_ALIGN.LEFT, valign=MSO_ANCHOR.TOP, font=FONT_CN, line_spacing=1.18):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = valign
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.04)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    lines = text.split('\n')
    for idx, line in enumerate(lines):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line_spacing
        r = p.add_run()
        r.text = line
        r.font.name = font
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = color
    return tb


def add_bullets(slide, x, y, w, h, items, *, size=11.5, color=C_TEXT, bullet_color=C_BLUE,
                lead_color=None, space_after=5, line_spacing=1.18):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.04)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    resolved_lead = lead_color if lead_color is not None else C_NAVY
    for idx, item in enumerate(items):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(space_after)
        p.line_spacing = line_spacing
        if isinstance(item, tuple):
            lead, rest = item
            r0 = p.add_run()
            r0.text = '▪ '
            r0.font.name = FONT_CN
            r0.font.size = Pt(size)
            r0.font.bold = True
            r0.font.color.rgb = bullet_color

            r1 = p.add_run()
            r1.text = lead
            r1.font.name = FONT_CN
            r1.font.size = Pt(size)
            r1.font.bold = True
            r1.font.color.rgb = resolved_lead

            r2 = p.add_run()
            r2.text = rest
            r2.font.name = FONT_CN
            r2.font.size = Pt(size)
            r2.font.color.rgb = color
        else:
            r0 = p.add_run()
            r0.text = '▪ '
            r0.font.name = FONT_CN
            r0.font.size = Pt(size)
            r0.font.bold = True
            r0.font.color.rgb = bullet_color

            r1 = p.add_run()
            r1.text = item
            r1.font.name = FONT_CN
            r1.font.size = Pt(size)
            r1.font.color.rgb = color
    return tb


def add_pill(slide, x, y, w, h, text, *, fill=C_BLUE, color=C_WHITE, size=10, bold=True):
    sh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.adjustments[0] = 0.45
    sh.fill.solid()
    sh.fill.fore_color.rgb = fill
    sh.line.fill.background()
    sh.shadow.inherit = False
    tf = sh.text_frame
    tf.word_wrap = False
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = text
    r.font.name = FONT_CN
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.color.rgb = color
    return sh


def add_header_footer(slide, page_num, section, title, subtitle):
    set_bg(slide, C_BG)
    # Top dual accent bar
    add_rect(slide, 0, 0, 10.2, 0.08, fill=C_NAVY, line=None, rounded=False)
    add_rect(slide, 10.2, 0, 3.133, 0.08, fill=C_CYAN, line=None, rounded=False)
    # Section pill
    add_pill(slide, 0.55, 0.25, 1.85, 0.30, section, fill=C_BLUE_BG, color=C_BLUE, size=9.5, bold=True)
    # Title & subtitle
    add_text(slide, 2.52, 0.19, 10.25, 0.42, title, size=22, bold=True, color=C_NAVY)
    add_text(slide, 0.55, 0.65, 12.23, 0.34, subtitle, size=11.5, color=C_MUTED)
    # Hairline divider
    add_rect(slide, 0.55, 1.03, 12.23, 0.015, fill=C_BORDER, line=None, rounded=False)
    # Footer
    add_rect(slide, 0.55, 7.08, 12.23, 0.01, fill=C_BORDER, line=None, rounded=False)
    add_text(slide, 0.55, 7.13, 9.5, 0.28,
             '福州大学 · 计算机与大数据学院  |  《大数据项目实践》结题答辩  ·  第6组 JiuwenSwarmPaperAgent',
             size=9, color=C_MUTED)
    add_pill(slide, 12.02, 7.13, 0.76, 0.25, f'{page_num:02d} / {TOTAL_SLIDES}',
             fill=C_NAVY, color=C_WHITE, size=9, bold=True)


def add_table(slide, x, y, w, h, headers, rows, *, col_widths=None, font_size=10.5, header_fill=C_NAVY):
    shape = slide.shapes.add_table(len(rows) + 1, len(headers), Inches(x), Inches(y), Inches(w), Inches(h))
    tbl = shape.table
    if col_widths:
        for i, cw in enumerate(col_widths):
            tbl.columns[i].width = Inches(cw)
    for c, head in enumerate(headers):
        cell = tbl.cell(0, c)
        cell.fill.solid()
        cell.fill.fore_color.rgb = header_fill
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = cell.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER if c > 0 else PP_ALIGN.LEFT
        r = p.add_run()
        r.text = head
        r.font.name = FONT_CN
        r.font.size = Pt(font_size)
        r.font.bold = True
        r.font.color.rgb = C_WHITE
    for r_idx, row in enumerate(rows):
        bg = C_WHITE if r_idx % 2 == 0 else C_BLUE_BG
        for c, val in enumerate(row):
            cell = tbl.cell(r_idx + 1, c)
            cell.fill.solid()
            cell.fill.fore_color.rgb = bg
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT
            r = p.add_run()
            r.text = str(val)
            r.font.name = FONT_CN
            r.font.size = Pt(font_size)
            r.font.bold = (c == 0)
            r.font.color.rgb = C_NAVY if c == 0 else C_TEXT
    return shape


def register_notes(slide, page_num, title, duration, script, transition, qa_list):
    note_lines = [
        f'【第 {page_num:02d} 页：{title}】（建议用时：{duration}）',
        '',
        '【逐字讲稿】',
        script,
        '',
        f'【换页过渡】{transition}',
        '',
        '【评委可能提问与应答】',
    ]
    for q, a in qa_list:
        note_lines.append(f'Q：{q}')
        note_lines.append(f'A：{a}')
    slide.notes_slide.notes_text_frame.text = '\n'.join(note_lines)
    SCRIPT_RECORDS.append({
        'page': page_num, 'title': title, 'duration': duration,
        'script': script, 'transition': transition, 'qa': qa_list,
    })


def add_kpi_card(slide, x, y, w, h, value, label, sub, accent=C_BLUE, bg=C_CARD):
    add_rect(slide, x, y, w, h, fill=bg, line=C_BORDER, line_w=1.0)
    add_rect(slide, x, y, w, 0.07, fill=accent, line=None, rounded=False)
    add_text(slide, x + 0.14, y + 0.14, w - 0.28, 0.48, value, size=24, bold=True, color=accent)
    add_text(slide, x + 0.14, y + 0.62, w - 0.28, 0.28, label, size=11.5, bold=True, color=C_NAVY)
    add_text(slide, x + 0.14, y + 0.89, w - 0.28, 0.30, sub, size=9.5, color=C_MUTED)


def build_deck():
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # =========================================================================
    # SLIDE 1: HERO COVER (Deep Navy)
    # =========================================================================
    s = prs.slides.add_slide(blank)
    set_bg(s, C_NAVY_DEEP)
    # Decorative geometric strips
    add_rect(s, 0, 0, 0.22, 7.5, fill=C_CYAN, line=None, rounded=False)
    add_rect(s, 9.6, 0, 3.733, 7.5, fill=C_NAVY, line=None, rounded=False)
    add_rect(s, 9.6, 0, 0.04, 7.5, fill=C_BLUE, line=None, rounded=False)

    # Right decorative stat column on cover
    add_text(s, 10.0, 1.10, 2.9, 0.4, 'SYSTEM HIGHLIGHTS', size=10, bold=True, color=C_CYAN)
    cover_stats = [
        ('11 阶段', 'SHA-256 强绑定状态机', C_CYAN),
        ('3,024 组', 'Agent 双时间记忆实证', C_EMERALD),
        ('4.9 / 10', 'Stanford AI 盲审（两项 +1）', RGBColor(0x60, 0xA5, 0xFA)),
        ('293 / 293', '全仓离线测试 100% 通过', RGBColor(0x34, 0xD3, 0x99)),
    ]
    for i, (num, desc, col) in enumerate(cover_stats):
        cy = 1.65 + i * 1.25
        add_rect(s, 10.0, cy, 2.85, 1.05, fill=RGBColor(0x14, 0x33, 0x5B), line=RGBColor(0x25, 0x4E, 0x80), line_w=0.9)
        add_text(s, 10.18, cy + 0.12, 2.5, 0.45, num, size=22, bold=True, color=col)
        add_text(s, 10.18, cy + 0.62, 2.5, 0.30, desc, size=10.5, color=C_LIGHT_TEXT)

    # Left main title block
    add_pill(s, 0.85, 0.95, 4.15, 0.38, 'CCF BDCI 2026 × 华为 openJiuwen 赛题实战', fill=C_BLUE, color=C_WHITE, size=10.5)
    add_text(s, 0.85, 1.60, 8.3, 1.65,
             '基于 JiuwenSwarm 的\nAgent 科研论文自动生成系统',
             size=36, bold=True, color=C_WHITE, line_spacing=1.18)
    add_text(s, 0.85, 3.35, 8.2, 0.65,
             '从可信状态机、双时间版本化记忆到四层自动化出版质检的全链路工程实践',
             size=15, color=RGBColor(0x93, 0xC5, 0xFD))
    add_rect(s, 0.85, 4.15, 3.2, 0.05, fill=C_CYAN, line=None, rounded=False)

    # Course & School
    add_text(s, 0.85, 4.45, 8.2, 0.40,
             '福州大学 · 计算机与大数据学院    |    《大数据项目实践》课程结题答辩',
             size=13.5, bold=True, color=C_WHITE)

    # Group 6 Member strip
    add_rect(s, 0.85, 5.15, 8.25, 1.48, fill=RGBColor(0x13, 0x31, 0x58), line=RGBColor(0x27, 0x53, 0x87), line_w=1.0)
    add_text(s, 1.08, 5.28, 7.8, 0.32, '第 6 组（JiuwenSwarmPaperAgent）成员名单', size=11.5, bold=True, color=C_CYAN)
    add_text(s, 1.08, 5.66, 7.8, 0.82,
             '金若曦 102402127    ·    洪豊幀 102402124    ·    黄炜杰 102402126\n'
             '黄俊翔 102402125    ·    王智洋 102402136',
             size=13, bold=False, color=C_WHITE, line_spacing=1.45)

    register_notes(
        s, 1, '封面：基于 JiuwenSwarm 的 Agent 科研论文自动生成系统', '30 秒',
        '各位老师好，我们是第 6 组，来自福州大学计算机与大数据学院。今天汇报的《大数据项目实践》结题项目是：基于华为 openJiuwen / JiuwenSwarm 框架开发的 Agent 科研论文自动生成系统（JiuwenSwarmPaperAgent）。'
        '相比此前初版，我们刚刚完成了一轮面向赛题标准的深度工程升级：不仅有前期三轮探索和 4.9/10 的 Stanford AI 盲审实绩，还补齐了直击 Agent 方向的 3,024 组双时间记忆实证、L1–L4 四层自动出版质检、原生 JiuwenSwarm Team Skill 与 293 项全仓自动化测试。今天预计用 13 分钟向各位老师完整汇报。',
        '下面先请看本次答辩的五个主要篇章。',
        [('你们项目的核心定位是什么？',
          '我们的核心定位是“用严谨的软件工程契约约束大模型科研幻觉并控制算力成本”。让模型写出一篇看似通顺的文章不难，难的是确保每个数字可溯源、劣势方案能早停止损、框架扩展可复用、全链路离线可复现。')]
    )

    # =========================================================================
    # SLIDE 2: TABLE OF CONTENTS / ROADMAP
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 2, '答辩导航', '汇报脉络与核心议程（预计 13–14 分钟）',
                      '围绕「赛题需求 → 架构设计 → 防幻觉机制 → 四轮实证与成本 → 框架贡献与现场验证」五个维度层层展开')

    chapters = [
        ('01', '赛题剖析与痛点', 'P03', '100 分评价模型拆解\n对标 FARS 算力瓶颈\n工程定位与设计目标', C_NAVY),
        ('02', '系统架构与协作', 'P04–P05', '分层架构与双模运行\nLeader + 4 Teammate\n原生 Swarm Team Skill', C_BLUE),
        ('03', '四大核心工程机制', 'P06–P09', '11 阶段 SHA-256 状态机\n锦标赛与事前验收\nPilotGate + 隔离冷审\nL1–L4 四层出版质检', C_CYAN),
        ('04', '四轮实证与成本', 'P10–P14', 'Agent 双时间记忆基准\n3,024 条件结构消融\n4.9/10 盲审复盘\n全口径 Token 总账', C_EMERALD),
        ('05', '框架贡献与交付', 'P15–P19', '3 类 Rail 扩展与补丁\n293/293 全仓测试\n现场一键复现命令\n分工、边界与展望', C_AMBER),
    ]
    for i, (num, title, pages, desc, col) in enumerate(chapters):
        cx = 0.55 + i * 2.48
        cy = 1.45 + (0.28 if i % 2 == 1 else 0.0)
        add_rect(s, cx, cy, 2.30, 4.95, fill=C_CARD, line=C_BORDER, line_w=1.1)
        add_rect(s, cx, cy, 2.30, 0.12, fill=col, line=None, rounded=False)
        add_pill(s, cx + 0.18, cy + 0.30, 0.62, 0.34, num, fill=col, color=C_WHITE, size=13, bold=True)
        add_text(s, cx + 1.32, cy + 0.32, 0.85, 0.30, pages, size=10, bold=True, color=C_MUTED, align=PP_ALIGN.RIGHT)
        add_text(s, cx + 0.18, cy + 0.82, 1.94, 0.55, title, size=15, bold=True, color=C_NAVY)
        add_rect(s, cx + 0.18, cy + 1.44, 0.70, 0.04, fill=col, line=None, rounded=False)
        add_text(s, cx + 0.18, cy + 1.66, 1.94, 3.05, desc, size=11.5, color=C_TEXT, line_spacing=1.55)

    register_notes(
        s, 2, '答辩导航', '25 秒',
        '本次汇报分为五个部分：第一部分对照 CCF BDCI 与华为 openJiuwen 赛题评分标准剖析行业痛点；第二部分展示系统分层架构、五类角色与原生 JiuwenSwarm Skill；第三部分详解 11 阶段状态机、事前验收、PilotGate 早停与 L1–L4 四层质检；第四部分深入汇报四轮实证，重点剖析最新新增的 Agent 双时间记忆引擎实证与全口径成本总账；第五部分汇报三类 Rail 扩展、293 项全仓测试、现场演示命令以及团队分工与诚实边界。',
        '首先进入第一部分：赛题剖析与 100 分评价模型。',
        []
    )

    # =========================================================================
    # SLIDE 3: COMPETITION RUBRIC & PAIN POINTS
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 3, '01 赛题剖析', 'CCF BDCI × openJiuwen 100 分评价模型与标杆对照',
                      '赛题要求基于 openJiuwen 且必须修改 JiuwenSwarm 源码；标杆 FARS 单篇成本约 $1,000，亟需低消耗高可信工程方案')

    # Left Card: 100-pt rubric
    add_rect(s, 0.55, 1.25, 6.45, 5.55, fill=C_CARD, line=C_BORDER)
    add_text(s, 0.80, 1.42, 6.0, 0.38, '官方 100 分评审维度与本组工程响应', size=14.5, bold=True, color=C_NAVY)
    rubrics = [
        ('论文质量', 60, C_BLUE, 'Stanford Agentic Reviewer 40 分 + 论文评测 Agent 20 分（复赛含跨主题泛化 20 分）',
         '英文 ICLR 2026 模板 + 真实实验数据绑定 + 隔离冷审 + L1–L4 零孤立数字质检'),
        ('Agent 系统能力', 15, C_CYAN, '多角色分工、流程调度、容错恢复、工具调用与架构文档',
         '11 阶段契约状态机 + 选题锦标赛 + 可执行路由守门 + 双模诚实降级'),
        ('openJiuwen 贡献', 15, C_EMERALD, '硬性门槛：必须基于 openJiuwen 开发并修改 JiuwenSwarm 源码',
         '3 类可复用 Rail 扩展 + 528 行干净 Patch + 原生 Swarm Team Skill + 完整测试'),
        ('资源消耗控制', 10, C_AMBER, 'API 调用次数、总 Token 消耗、端到端耗时与成本治理',
         'PilotGate 事前早停 + Fail-Closed 预约账本 + SkillPack 提示词压降 50%'),
    ]
    for i, (name, pts, col, req, resp) in enumerate(rubrics):
        ry = 1.92 + i * 1.18
        add_text(s, 0.80, ry, 2.68, 0.30, f'{name}（{pts} 分）', size=11.8, bold=True, color=C_NAVY)
        # Progress bar
        bar_x, bar_w = 3.55, 3.15
        add_rect(s, bar_x, ry + 0.05, bar_w, 0.20, fill=C_BG, line=None, rounded=True)
        add_rect(s, bar_x, ry + 0.05, bar_w * (pts / 60.0), 0.20, fill=col, line=None, rounded=True)
        add_text(s, 0.80, ry + 0.34, 5.95, 0.28, f'要求：{req}', size=9.8, color=C_MUTED)
        add_text(s, 0.80, ry + 0.63, 5.95, 0.34, f'响应：{resp}', size=10.2, bold=True, color=col)

    # Right Top Card: FARS benchmark contrast
    add_rect(s, 7.25, 1.25, 5.53, 2.65, fill=C_NAVY, line=None)
    add_text(s, 7.50, 1.42, 5.0, 0.34, '行业标杆 FARS（Analemma）参考数据', size=13.5, bold=True, color=C_CYAN)
    fars_items = [
        ('5.05 / 10', 'ICLR 盲审均分（人类 4.21 / 录用 5.39）'),
        ('1.14 亿 Token', '单篇平均消耗（约 $1,000 / 篇）'),
        ('2h 17m · 160 卡', '依赖大规模算力集群，个人/高校难以复现'),
    ]
    for idx, (val, desc) in enumerate(fars_items):
        fy = 1.88 + idx * 0.62
        add_pill(s, 7.50, fy, 1.65, 0.38, val, fill=RGBColor(0x18, 0x3D, 0x6B), color=C_WHITE, size=10.5)
        add_text(s, 9.28, fy + 0.04, 3.30, 0.36, desc, size=10.2, color=C_LIGHT_TEXT)

    # Right Bottom Card: Core Pain Points Solved
    add_rect(s, 7.25, 4.10, 5.53, 2.70, fill=C_CARD, line=C_BORDER)
    add_text(s, 7.50, 4.26, 5.0, 0.34, '现有科研 Agent 的四大典型痛点', size=13.5, bold=True, color=C_NAVY)
    add_bullets(s, 7.50, 4.68, 5.05, 2.0, [
        ('数字幻觉与脱锚：', '模型写作容易编造未测指标或篡改统计口径'),
        ('盲目全量烧钱：', '劣势选题跑完昂贵实验才发现打不过强基线'),
        ('上下文记忆污染：', '长程科研对话中过时事实覆盖新结论、冲突被截断'),
        ('黑盒不可复现：', '缺乏调用账本、跨平台排版失败、私有凭据泄露'),
    ], size=10.8, bullet_color=C_CORAL, space_after=5)

    register_notes(
        s, 3, '赛题剖析与 100 分评价模型', '45 秒',
        '先看赛题评价模型：满分为 100 分，论文质量占 60 分，系统能力与 openJiuwen 贡献各占 15 分，资源消耗占 10 分，并且赛题明确要求必须基于 openJiuwen 开发且修改 JiuwenSwarm 源码。'
        '官方给出了 Analemma FARS 作为参考标杆：它在 ICLR 盲审均分 5.05，但单篇消耗 1.14 亿 Token、成本约 1,000 美元、依赖 160 卡集群。'
        '面向高校与中小团队场景，我们直击四大工程痛点——数字幻觉、盲目烧钱、长程记忆污染和黑盒不可复现，将系统定位为低消耗、高可信、全链路可审计的科研 Agent 工程框架。',
        '接下来向各位老师汇报我们针对这些痛点设计的总体分层架构。',
        [('复赛还有跨主题泛化测试，你们怎么应对？',
          '我们设计了统一的 routing.py 可执行路由与多执行器插件架构：目前已注册 agent_memory、pilot_pruning、missingness、digits、generic 五类研究执行器；面对完全陌生的题域，系统会输出可执行规格书 method_program.json 并诚实停在 implementation_required，绝不硬编实验结果。')]
    )

    # =========================================================================
    # SLIDE 4: OVERALL SYSTEM ARCHITECTURE (Native Vector Diagram)
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 4, '02 系统架构', '总体分层架构与「离线零费 + 在线真模型」双模链路',
                      '从选题锦标赛到四层质检交付全链路解耦，核心逻辑由状态机与哈希契约驱动，底座无缝对接 openJiuwen SDK 与 3 类 Rail')

    # Layer 1: Entry & Routing
    add_rect(s, 0.55, 1.22, 12.23, 1.02, fill=C_BLUE_BG, line=C_BLUE, line_w=1.1)
    add_pill(s, 0.72, 1.54, 1.65, 0.36, 'L1 入口与路由层', fill=C_BLUE, color=C_WHITE, size=10)
    l1_boxes = [
        ('文献包 / 检索输入', '带 reading_scope 溯源'),
        ('TopicTournament', '多候选评分 + 自动回退'),
        ('routing.py 边界守门', '匹配 5 类执行器 / 越界阻断'),
        ('paper_agent.py 双模CLI', 'offline 零费 / --enable-model'),
    ]
    for i, (t, d) in enumerate(l1_boxes):
        bx = 2.55 + i * 2.52
        add_rect(s, bx, 1.34, 2.36, 0.78, fill=C_WHITE, line=C_BORDER)
        add_text(s, bx + 0.10, 1.40, 2.16, 0.30, t, size=10.5, bold=True, color=C_NAVY)
        add_text(s, bx + 0.10, 1.72, 2.16, 0.30, d, size=9.2, color=C_MUTED)

    # Layer 2: 11-Stage FSM
    add_rect(s, 0.55, 2.40, 12.23, 1.52, fill=C_CARD, line=C_NAVY, line_w=1.2)
    add_pill(s, 0.72, 2.54, 2.05, 0.32, 'L2 11 阶段契约状态机', fill=C_NAVY, color=C_WHITE, size=10)
    add_text(s, 2.90, 2.56, 9.7, 0.30, 'Workflow Engine（research/workflow/engine.py）：每阶段落盘独立产物与 SHA-256 哈希链，支持暂停/恢复与中断对账',
             size=10, color=C_MUTED)
    fsm_groups = [
        ('前期冻结', 'topic → literature → question → design\n+ StructuredAcceptance 事前验收', C_BLUE),
        ('探针止损', 'implementation → pilot\n+ PilotGate (go / pivot / no_go)', C_AMBER),
        ('实验证据', 'experiment → analysis\nMetric & Claim Register 台账绑定', C_EMERALD),
        ('写作冷审', 'writing → review → export\n隔离冷审 + DeepRevision 深修', C_CYAN),
    ]
    for i, (t, d, col) in enumerate(fsm_groups):
        bx = 0.72 + i * 3.00
        add_rect(s, bx, 2.98, 2.84, 0.80, fill=C_BG, line=col, line_w=1.1)
        add_text(s, bx + 0.12, 3.03, 2.60, 0.28, t, size=10.8, bold=True, color=col)
        add_text(s, bx + 0.12, 3.31, 2.60, 0.44, d, size=9.2, color=C_TEXT)

    # Layer 3: Verification & Delivery
    add_rect(s, 0.55, 4.08, 12.23, 1.12, fill=C_EMERALD_BG, line=C_EMERALD, line_w=1.1)
    add_pill(s, 0.72, 4.44, 1.85, 0.36, 'L3 质检与交付层', fill=C_EMERALD, color=C_WHITE, size=10)
    l3_boxes = [
        ('L1 证据与孤立数字', 'orphan_count == 0 强门禁'),
        ('L2 摘要质量审计', '150–200 词单段无 AI 腔'),
        ('L3 审稿隔离合规', '验证排除 writing_history'),
        ('L4 TeX/PDF & ZIP', '跨平台 LaTeX + 赛题打包器'),
    ]
    for i, (t, d) in enumerate(l3_boxes):
        bx = 2.75 + i * 2.47
        add_rect(s, bx, 4.22, 2.32, 0.84, fill=C_WHITE, line=C_BORDER)
        add_text(s, bx + 0.10, 4.29, 2.12, 0.30, t, size=10.3, bold=True, color=C_NAVY)
        add_text(s, bx + 0.10, 4.62, 2.12, 0.36, d, size=9.2, color=C_MUTED)

    # Layer 4: openJiuwen / JiuwenSwarm Harness & Gateway Foundation
    add_rect(s, 0.55, 5.36, 12.23, 1.48, fill=C_NAVY, line=None)
    add_pill(s, 0.72, 5.50, 2.75, 0.32, 'L4 openJiuwen / JiuwenSwarm 底座', fill=C_CYAN, color=C_WHITE, size=10)
    add_text(s, 3.60, 5.52, 8.9, 0.30, '双布局兼容（submodule 优先，自动回退 upstream_jiuwen_rails/）+ 脱敏只读工作台 workbench/',
             size=9.8, color=C_LIGHT_TEXT)
    l4_boxes = [
        ('3 类自研 Rail', 'ContextBudget / VersionedMemory\nFrozenMessagesRail'),
        ('原生 Swarm Skill', 'skills/jiuwenswarm-paper-agent/\nLeader + 4 Teammate'),
        ('双传输网关', 'OpenJiuwenSDKGateway (--use-sdk)\nOpenAICompatibleGateway'),
        ('Fail-Closed 账本', 'ModelGateway + UsdBudgetGuard\nrequests/calls.jsonl 预约结算'),
    ]
    for i, (t, d) in enumerate(l4_boxes):
        bx = 0.72 + i * 3.00
        add_rect(s, bx, 5.92, 2.84, 0.78, fill=RGBColor(0x16, 0x39, 0x63), line=RGBColor(0x2B, 0x5B, 0x91), line_w=0.9)
        add_text(s, bx + 0.12, 5.98, 2.60, 0.28, t, size=10.5, bold=True, color=C_CYAN)
        add_text(s, bx + 0.12, 6.27, 2.60, 0.40, d, size=9.0, color=C_WHITE)

    register_notes(
        s, 4, '总体分层架构与双模运行链路', '55 秒',
        '这是系统的四层总体架构。第一层是入口与路由层：通过 TopicTournament 对候选课题排序，由 routing.py 匹配已注册执行器，越界课题直接停在 implementation_required，绝不编造实验。'
        '第二层是 11 阶段契约状态机：串联前期冻结、探针止损、实验台账和写作冷审，每步写入独立 SHA-256 哈希产物。'
        '第三层是本次重点补齐的 L1–L4 四层自动化出版质检与跨平台交付层。'
        '最底层是 openJiuwen 与 JiuwenSwarm 底座：包含 3 类自研 Rail、原生 Swarm Team Skill、支持 --use-sdk 的双传输网关，以及 Fail-Closed 预算账本。系统同时支持零费用离线复现与在线真模型调用，遇缺 Key 或缺 SDK 诚实降级并写入 fallback_reasons。',
        '下面细看多智能体的角色分工以及本次新增的原生 JiuwenSwarm Team Skill。',
        [('离线模式和在线真模型模式区别是什么？',
          '离线模式使用确定性本地研究执行器（如 VersionedMemoryStore 3,024 组条件回放或精确积分）与证据模板成稿，零网络零费用，用于秒级验证与回归测试；开启 --enable-model 后则调用真实大模型进行论文润色、隔离冷审与多轮修订，开启 --use-sdk 时经 openjiuwen ReActAgent + FrozenMessagesRail 传输。')]
    )

    # =========================================================================
    # SLIDE 5: FIVE ROLES & NATIVE JIUWENSWARM TEAM SKILL
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 5, '02 系统架构', '五类逻辑角色协作与原生 JiuwenSwarm Team Skill',
                      '由中央 Leader 经强类型产物契约驱动 4 类专职 Teammate，避免松散广播引发的上下文污染；本次新增标准 Team Skill 定义')

    # Left: Hub & Spoke Roles Card
    add_rect(s, 0.55, 1.25, 6.55, 5.55, fill=C_CARD, line=C_BORDER)
    add_text(s, 0.80, 1.40, 6.0, 0.34, 'Leader + 4 Teammate 契约协作拓扑（modes.team）', size=13.5, bold=True, color=C_NAVY)

    # Center Hub
    add_rect(s, 2.25, 3.25, 3.15, 1.25, fill=C_NAVY, line=C_CYAN, line_w=1.8)
    add_text(s, 2.38, 3.36, 2.90, 0.34, 'Leader: research_orchestrator', size=11.5, bold=True, color=C_CYAN, align=PP_ALIGN.CENTER)
    add_text(s, 2.38, 3.74, 2.90, 0.68, '11 阶段 FSM 调度 · 预算硬护栏\nSHA-256 哈希校验 · 准入与剪枝裁决',
             size=9.5, color=C_WHITE, align=PP_ALIGN.CENTER)

    roles_4 = [
        (0.75, 1.88, 'Literature Researcher', '文献调研角色', '检索与对比一手文献、记录 reading_scope\n与验证 ID，拒绝无依据新颖性宣称', C_BLUE),
        (4.02, 1.88, 'Experiment Engineer', '实验工程角色', '执行冻结协议（agent_memory / pilot_pruning 等）\n输出原始明细与 Metric/Claim 台账', C_EMERALD),
        (0.75, 4.78, 'Academic Writer', '学术写作角色', '基于冻结证据台账草拟 10 节 ICLR 英文正文\n与图表，禁止引入未登记孤立数字', C_CYAN),
        (4.02, 4.78, 'Cold Reviewer', '隔离冷审角色', '剥离写作历史与测试真值，执行冷审、顶会\n4 维面板、DeepRevision 与 L1–L4 质检', C_AMBER),
    ]
    for rx, ry, eng, cn, desc, col in roles_4:
        add_rect(s, rx, ry, 2.88, 1.18, fill=C_BG, line=col, line_w=1.2)
        add_rect(s, rx, ry, 0.10, 1.18, fill=col, line=None, rounded=False)
        add_text(s, rx + 0.18, ry + 0.08, 2.62, 0.28, f'{cn} ({eng})', size=10.2, bold=True, color=col)
        add_text(s, rx + 0.18, ry + 0.40, 2.62, 0.72, desc, size=9.2, color=C_TEXT)

    # Bottom clarification note on left card
    add_text(s, 0.80, 6.22, 6.05, 0.44,
             '诚实边界说明：逻辑上按 5 类角色隔离职责与工具白名单；本地单机运行时按阶段串行调度复用进程，不虚构分布式多节点集群。',
             size=9.3, color=C_MUTED)

    # Right: Native Skill Card
    add_rect(s, 7.32, 1.25, 5.46, 5.55, fill=C_CARD, line=C_BORDER)
    add_text(s, 7.56, 1.40, 5.0, 0.34, '新增原生 JiuwenSwarm 科研 Skill 资产', size=13.5, bold=True, color=C_NAVY)
    add_text(s, 7.56, 1.76, 5.05, 0.28, '路径：skills/jiuwenswarm-paper-agent/（SKILL.md + team_config.yaml）',
             size=8.8, color=C_BLUE, font=FONT_MONO)

    code_snippet = (
        "# skills/jiuwenswarm-paper-agent/config/team_config.yaml\n"
        "modes:\n"
        "  team:\n"
        "    team_name: jiuwenswarm-paper-agent\n"
        "    spawn_method: inprocess\n"
        "    skill_paths: [skills/jiuwenswarm-paper-agent]\n"
        "    rails:\n"
        "      - jiuwenswarm...rails.ContextBudgetRail\n"
        "      - jiuwenswarm...rails.VersionedMemoryRail\n"
        "      - jiuwenswarm...rails.FrozenMessagesRail\n"
        "    budget:\n"
        "      max_calls: 200  |  max_tokens: 250000\n"
        "      max_budget_usd: 0.50  |  max_revisions: 2\n"
        "    leader: research_orchestrator\n"
        "    teammates: [literature, experiment, writer, reviewer]"
    )
    add_rect(s, 7.56, 2.12, 4.98, 2.86, fill=C_CODE_BG, line=None)
    add_text(s, 7.70, 2.20, 4.72, 2.70, code_snippet, size=8.5, color=RGBColor(0xE2, 0xE8, 0xF0),
             font=FONT_MONO, line_spacing=1.12)

    add_bullets(s, 7.56, 5.10, 4.98, 1.55, [
        ('严格零密钥入库：', '仅引用环境变量 ${API_KEY} / ${MODEL_NAME}，适配多厂商 OpenAI 兼容接口'),
        ('工具最小权限白名单：', '每个 Teammate 显式限定工具集，冷审角色禁止读取写作草稿历史'),
        ('SkillPack 提示词瘦身：', '对 153 个上游质检规范文件逐字节校验 SHA-256 后自动精简约 50% 输入 Token'),
    ], size=10.2, bullet_color=C_EMERALD, space_after=4)

    register_notes(
        s, 5, '五类逻辑角色与原生 JiuwenSwarm Team Skill', '50 秒',
        '我们把科研全流程拆分为 1 个 Leader 总控与 4 个专职 Teammate：文献、实验、写作与冷审。它们之间不共享松散的全局聊天记录，而是由 Leader 校验前序产物哈希后按强类型契约交接，杜绝上下文污染。'
        '同时我们如实说明：这是单机进程内的逻辑角色隔离，不夸大成多机分布式集群。'
        '右侧展示的是本次升级新增的原生 JiuwenSwarm Team Skill（SKILL.md 与 team_config.yaml），显式声明了三类自研 Rail、预算护栏和工具白名单，并配合 SkillPack 提示词受控压缩，在保持 SHA-256 完整校验前提下把系统提示词 Token 压降约 50%。',
        '下面进入第三部分，逐一拆解保障科研可信度的四大核心工程机制。',
        [('为什么不让 4 个 Agent 自由对话辩论？',
          '自由对话式多 Agent 极易产生 Token 爆炸与“互相附和编造指标”。采用有限状态机 + 强类型契约交接，既保证了每角色职责单一、可插拔，又让任何一轮失败都能精准回退和审计。')]
    )

    # =========================================================================
    # SLIDE 6: CORE MECHANISM 1 - 11-STAGE FSM & HASH CHAIN
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 6, '03 核心机制', '核心机制一：11 阶段契约状态机与强哈希依赖链',
                      '全流程状态持久化于 workflow.json，任何中间产物被篡改立即停机拒绝续跑；修复跨小时断点续跑锁死与原子回滚')

    # Row 1 of stages (1..6)
    row1 = [
        ('01 topic', '选题冻结', C_NAVY),
        ('02 literature', '文献核验', C_BLUE),
        ('03 question', '假设与证伪', C_BLUE),
        ('04 design', '冻结协议', C_BLUE),
        ('05 impl', '能力检查', C_CYAN),
        ('06 pilot', '开发集探针', C_AMBER),
    ]
    for i, (st, cn, col) in enumerate(row1):
        sx = 0.55 + i * 2.06
        add_rect(s, sx, 1.38, 1.84, 0.92, fill=C_WHITE, line=col, line_w=1.5)
        add_rect(s, sx, 1.38, 1.84, 0.28, fill=col, line=None, rounded=False)
        add_text(s, sx + 0.06, 1.40, 1.72, 0.25, st, size=9.5, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER)
        add_text(s, sx + 0.06, 1.74, 1.72, 0.45, cn, size=11.5, bold=True, color=C_NAVY, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE)
        if i < 5:
            add_text(s, sx + 1.85, 1.66, 0.22, 0.34, '→', size=16, bold=True, color=C_MUTED, align=PP_ALIGN.CENTER)

    # Row 2 of stages (7..11) + Rollback note
    row2 = [
        ('07 experiment', '主实验执行', C_EMERALD),
        ('08 analysis', '指标与台账', C_EMERALD),
        ('09 writing', '证据驱动写作', C_CYAN),
        ('10 review', '隔离冷审裁决', C_AMBER),
        ('11 export', '四层质检交付', C_NAVY),
    ]
    for i, (st, cn, col) in enumerate(row2):
        sx = 0.55 + i * 2.06
        add_rect(s, sx, 2.66, 1.84, 0.92, fill=C_WHITE, line=col, line_w=1.5)
        add_rect(s, sx, 2.66, 1.84, 0.28, fill=col, line=None, rounded=False)
        add_text(s, sx + 0.06, 2.68, 1.72, 0.25, st, size=9.5, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER)
        add_text(s, sx + 0.06, 3.02, 1.72, 0.45, cn, size=11.5, bold=True, color=C_NAVY, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE)
        if i < 4:
            add_text(s, sx + 1.85, 2.94, 0.22, 0.34, '→', size=16, bold=True, color=C_MUTED, align=PP_ALIGN.CENTER)

    # Branch card on right of Row 2
    add_rect(s, 10.85, 2.66, 1.93, 0.92, fill=C_CORAL_BG, line=C_CORAL, line_w=1.2)
    add_text(s, 10.95, 2.74, 1.73, 0.28, '受控回退 / 剪枝', size=10.5, bold=True, color=C_CORAL, align=PP_ALIGN.CENTER)
    add_text(s, 10.95, 3.04, 1.73, 0.48, 'pilot pivot → 仅限前序\nreview revise → 限2轮',
             size=9.2, color=C_TEXT, align=PP_ALIGN.CENTER)

    # 3 Bottom Invariant Cards
    inv_cards = [
        ('SHA-256 防篡改产物链', C_BLUE, [
            ('强哈希绑定：', 'experiment 必须校验 protocol_hash == design.sha256；writing 必须绑定 analysis.sha256'),
            ('全链路复验：', 'Workflow.verify() 启动时重算全部已完成阶段哈希，篡改任一 JSON 即刻阻断'),
            ('导出文件锁：', 'export 核对每个输出文件的路径边界与 SHA-256，防止目录穿越或中途替换'),
        ]),
        ('原子校验与断点续跑', C_EMERALD, [
            ('校验前置防污染：', '本次修复 pilot 无效 pivot_target 在 _validate() 前置拦截，绝不提前写脏状态'),
            ('暂停 / 恢复：', '支持 pause/resume 与 active.json 异常中断检测，已完成阶段按哈希安全复用'),
            ('活跃墙钟模式：', '新增 wall_clock_mode="active"，仅累计真实调用耗时，修复暂停超 1 小时误锁死'),
        ]),
        ('防重复扣费与失败诚实上报', C_AMBER, [
            ('缓存零重复计费：', 'AgentExecutor 优先使用 gateway 差量 accounted_usage，命中缓存不再双扣预算'),
            ('拒绝伪造成功：', '修复 Orchestrator 在 needs_input / budget_exceeded 时误报 success 的缺陷'),
            ('强健 JSON 提取：', '自动剥离大模型 Markdown 代码块围栏与多余解释文字，降低格式抖动失败率'),
        ]),
    ]
    for i, (title, col, bullets) in enumerate(inv_cards):
        cx = 0.55 + i * 4.14
        add_rect(s, cx, 3.92, 3.95, 2.90, fill=C_CARD, line=C_BORDER)
        add_rect(s, cx, 3.92, 3.95, 0.08, fill=col, line=None, rounded=False)
        add_text(s, cx + 0.18, 4.10, 3.60, 0.34, title, size=13, bold=True, color=C_NAVY)
        add_bullets(s, cx + 0.16, 4.50, 3.65, 2.22, bullets, size=10.2, bullet_color=col, space_after=6)

    register_notes(
        s, 6, '核心机制一：11 阶段契约状态机与强哈希依赖链', '50 秒',
        '第一项核心机制是 11 阶段契约状态机，从 topic 到 export 每个阶段都有必填字段契约和独立 JSON 产物。'
        '核心设计在于强哈希依赖链：主实验必须绑定冻结设计的 SHA-256，论文写作必须绑定当前分析结果的 SHA-256；系统每次恢复执行都会重算哈希，确保没有事后偷改实验方案的行为。'
        '本次升级中，我们还修掉了三处非常隐蔽的工程隐患：一是把 pilot 的 pivot_target 合法性校验前置到 _validate 防止状态污染；二是新增活跃墙钟模式 active，解决科研任务暂停超过 1 小时后无法续跑的问题；三是修复缓存命中重复扣减预算以及编排器失败误报 success 的 Bug。',
        '光有状态机还不够，如何防止盲目开题和超出能力边界乱编实验？请看核心机制二。',
        [('为什么特别强调 wall_clock_mode="active"？',
          '原版 ModelGateway 用“当前时间减去首次请求时间”计算墙钟，导致一个科研项目如果晚上暂停、第二天早上恢复，哪怕只花了几十秒 API 时间也会被误判超时锁死。引入 active 模式后，仅累计真实调用耗时与本次会话时间，同时保留 strict 默认模式兼容原有单测。')]
    )

    # =========================================================================
    # SLIDE 7: CORE MECHANISM 2 - TOURNAMENT, ROUTING & ACCEPTANCE
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 7, '03 核心机制', '核心机制二：选题锦标赛、可执行路由守门与事前验收',
                      '事前把关三道防线：多候选量化排序 + 超能力边界拒编实验 + 锁定主指标与池外压制红线')

    # Col 1: TopicTournament
    add_rect(s, 0.55, 1.25, 3.92, 5.55, fill=C_CARD, line=C_BORDER)
    add_rect(s, 0.55, 1.25, 3.92, 0.44, fill=C_NAVY, line=None, rounded=False)
    add_text(s, 0.72, 1.32, 3.60, 0.30, '1. 选题锦标赛（TopicTournament）', size=12.5, bold=True, color=C_WHITE)
    add_bullets(s, 0.72, 1.84, 3.58, 2.35, [
        ('多维量化打分：', '综合新颖性、显著性、可行性与基线压制风险评估多个候选课题'),
        ('备选池自动回退：', '胜出课题若在 Pilot 阶段触发剪枝，编排器自动切换队列中的备选课题'),
        ('CLI 一键接入：', '本次已正式打通 python -m research.workflow tournament 子命令'),
    ], size=10.5, bullet_color=C_BLUE, space_after=6)
    add_rect(s, 0.72, 4.30, 3.58, 2.28, fill=C_CODE_BG, line=None)
    add_text(s, 0.84, 4.40, 3.36, 2.10,
             "# 实测 CLI 锦标赛输出（agent_memory 包）\n"
             "admitted : true\n"
             "winner   : am1 (score = 4.455)\n"
             "  Bitemporal Versioned Memory\n"
             "  Selection under Context Budgets\n"
             "reserve  : am2 (score = 3.975)\n"
             "  Pilot pruning cost audit\n"
             "rejected : []",
             size=9.2, color=RGBColor(0xA7, 0xF3, 0xD0), font=FONT_MONO, line_spacing=1.28)

    # Col 2: Executable Routing Guard
    add_rect(s, 4.70, 1.25, 3.92, 5.55, fill=C_CARD, line=C_BORDER)
    add_rect(s, 4.70, 1.25, 3.92, 0.44, fill=C_BLUE, line=None, rounded=False)
    add_text(s, 4.87, 1.32, 3.60, 0.30, '2. 可执行路由守门（routing.py）', size=12.5, bold=True, color=C_WHITE)
    add_bullets(s, 4.87, 1.84, 3.58, 2.35, [
        ('已注册真实执行器：', 'agent_memory（本次新增）、pilot_pruning、missingness、digits、generic'),
        ('拒绝越界伪造：', '若候选方法超出已注册执行器覆盖范围，绝不硬编假实验数据'),
        ('诚实规格书输出：', '返回 routing_status="implementation_required" 并输出可执行规格书 method_program.json'),
    ], size=10.5, bullet_color=C_CYAN, space_after=6)
    # Visual branch box
    add_rect(s, 4.87, 4.30, 3.58, 1.05, fill=C_EMERALD_BG, line=C_EMERALD)
    add_text(s, 5.00, 4.38, 3.32, 0.28, '命中已注册执行器 → executable', size=10.5, bold=True, color=C_EMERALD)
    add_text(s, 5.00, 4.68, 3.32, 0.56, '路由至 agent_memory / pilot_pruning 等真实代码执行，产出绑定哈希的实验证据', size=9.5, color=C_TEXT)
    add_rect(s, 4.87, 5.52, 3.58, 1.06, fill=C_AMBER_BG, line=C_AMBER)
    add_text(s, 5.00, 5.60, 3.32, 0.28, '超出边界 → implementation_required', size=10.5, bold=True, color=C_AMBER)
    add_text(s, 5.00, 5.90, 3.32, 0.58, '不生成虚假 paper.tex；落盘 method_program.json 供人工或后续代码代理实现', size=9.5, color=C_TEXT)

    # Col 3: StructuredAcceptance
    add_rect(s, 8.85, 1.25, 3.93, 5.55, fill=C_CARD, line=C_BORDER)
    add_rect(s, 8.85, 1.25, 3.93, 0.44, fill=C_EMERALD, line=None, rounded=False)
    add_text(s, 9.00, 1.33, 3.68, 0.30, '3. 事前验收（StructuredAcceptance）', size=11.8, bold=True, color=C_WHITE)
    add_bullets(s, 9.02, 1.84, 3.60, 2.35, [
        ('防事后挑指标：', '在 design 阶段即写入 frozen_protocol.json，实验结束后按原标准裁决'),
        ('池外强基线红线：', '显式设置 out_of_pool_domination_margin，防止“只跟弱基线比”'),
        ('全面生产接线：', '本次已在 profile.py、missingness_study.py 与 agent_memory_study.py 全部实装'),
    ], size=10.5, bullet_color=C_EMERALD, space_after=6)
    add_rect(s, 9.02, 4.30, 3.60, 2.28, fill=C_CODE_BG, line=None)
    add_text(s, 9.14, 4.40, 3.36, 2.10,
             "# agent_memory 事前验收契约实例\n"
             "primary_metric : evidence_exact_recall\n"
             "direction      : higher_is_better\n"
             "min_delta_vs_bm25 : 0.10\n"
             "oop_domination_margin : 0.05\n"
             "dev_budget     : 256 proxy tokens\n"
             "negative_result_policy :\n"
             "  '如实报告，禁止修改协议或删改指标'",
             size=9.2, color=RGBColor(0x93, 0xC5, 0xFD), font=FONT_MONO, line_spacing=1.28)

    register_notes(
        s, 7, '核心机制二：选题锦标赛、可执行路由与事前验收', '50 秒',
        '第二项核心机制是实验前的三道防线。第一道是 TopicTournament 选题锦标赛，对多个候选方案综合新颖性、显著性与可行性打分，我们在 CLI 中实测双时间记忆选题以 4.455 分胜出，并保留备选方案支持失败自动回退。'
        '第二道是 routing.py 可执行路由守门，命中已注册执行器才跑真实实验；一旦超出系统现有代码能力边界，立刻停在 implementation_required 并输出规格书，绝不伪造数据。'
        '第三道是 StructuredAcceptance 事前验收协议，已全面接入生产工作流：在实验运行前就冻结主指标、最小效应量与池外强基线压制红线，杜绝事后挑有利指标写论文。',
        '接下来看实验中和写稿后的两道闭环：PilotGate 三态早停与隔离冷审机制。',
        [('如果实验没达到事前验收标准，论文就不写了吗？',
          '分两种情况：在开发集 Pilot 阶段如果明显被池外强基线压制，PilotGate 会触发 no_go 提前止损省钱；如果已进入主实验但出现负结果或无显著提升，我们的契约允许并鼓励如实报告负结果，严禁篡改协议或编造增益。')]
    )

    # =========================================================================
    # SLIDE 8: CORE MECHANISM 3 - PILOTGATE, COLD REVIEW & DEEP REVISION
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 8, '03 核心机制', '核心机制三：PilotGate 三态早停与隔离冷审深修闭环',
                      '开发集小样本快速止损 + 剥离写作历史与测试真值的独立冷审 + 按缺陷严重度自动规划文字/实验深修')

    # Left: PilotGate
    add_rect(s, 0.55, 1.25, 5.85, 5.55, fill=C_CARD, line=C_BORDER)
    add_text(s, 0.80, 1.42, 5.35, 0.36, '事中探针门禁：PilotGate 三态早停机制', size=14, bold=True, color=C_NAVY)
    add_text(s, 0.80, 1.78, 5.35, 0.36, '仅在开发集（dev）执行低成本探针，对比候选方案与池内/池外强基线，严禁在测试集调参：',
             size=10.2, color=C_MUTED)

    states = [
        ('GO（放行全量实验）', C_EMERALD, C_EMERALD_BG,
         '候选方案达到事前最小效应量且未被池外强基线压制 → 锁定协议哈希进入 experiment 阶段'),
        ('PIVOT（定向回退修设计）', C_AMBER, C_AMBER_BG,
         '指标存在潜力但实现/设计有局部缺陷 → 附带诊断报告回退至 design 或 implementation（受最大轮次限制）'),
        ('NO_GO（剪枝止损 / 切换备选）', C_CORAL, C_CORAL_BG,
         '显著落后池外强基线超容忍阈值 → 状态置为 pruned 立即停止烧钱，并可由编排器切入备选课题'),
    ]
    for i, (st, col, bg, desc) in enumerate(states):
        sy = 2.30 + i * 1.38
        add_rect(s, 0.80, sy, 5.35, 1.20, fill=bg, line=col, line_w=1.2)
        add_pill(s, 0.96, sy + 0.14, 2.75, 0.32, st, fill=col, color=C_WHITE, size=10)
        add_text(s, 0.96, sy + 0.54, 5.05, 0.58, desc, size=10.2, color=C_TEXT)

    # Right: Cold Review + Conference Panel + DeepRevision
    add_rect(s, 6.65, 1.25, 6.13, 5.55, fill=C_CARD, line=C_BORDER)
    add_text(s, 6.90, 1.42, 5.65, 0.36, '事后双层审查与实验级深修闭环', size=14, bold=True, color=C_NAVY)

    rev_blocks = [
        ('1. 上下文隔离冷审（cold_review.py）', C_BLUE,
         '构建独立冷审沙箱，显式排除 writing_history、中间草稿与作者自我辩护，防止“既当运动员又当裁判”；L3 质检硬性核查隔离元数据。'),
        ('2. 领域中立顶会 4 维面板（conference_review.py）', C_CYAN,
         '理论家 / 实证专家 / 系统实践者三位审稿人按 ICLR/NeurIPS 10 分制评估 Soundness / Novelty / Significance / Empirical，设硬底线门禁；本次修复弱点去重失效并新增 _project_review_material() 彻底剥离数据集真值。'),
        ('3. 深度修订规划（DeepRevisionManager）', C_EMERALD,
         '本次接入 profile.py：自动解析审稿缺陷，区分「文字修订（patch_manuscript 扩展至全部 10 个标准章节）」与「实验增补（补强基线/消融/多种子）」，最多 2 轮防死循环。'),
    ]
    for i, (title, col, desc) in enumerate(rev_blocks):
        ry = 1.92 + i * 1.56
        add_rect(s, 6.90, ry, 5.63, 1.40, fill=C_BG, line=col, line_w=1.1)
        add_rect(s, 6.90, ry, 0.10, 1.40, fill=col, line=None, rounded=False)
        add_text(s, 7.12, ry + 0.10, 5.28, 0.30, title, size=11.5, bold=True, color=col)
        add_text(s, 7.12, ry + 0.44, 5.28, 0.88, desc, size=10.0, color=C_TEXT, line_spacing=1.22)

    register_notes(
        s, 8, '核心机制三：PilotGate 三态早停与隔离冷审闭环', '50 秒',
        '第三项机制覆盖事中止损与事后把关。左侧的 PilotGate 只在开发集做小规模探针，按事前标准输出 go、pivot 或 no_go 三态决策，我们在第二轮研究中正是靠它仅花 8,531 Token 就阻断了劣势方案。'
        '右侧是隔离冷审与深修闭环：冷审环节彻底剥离写作对话历史与草稿，防止模型自我吹捧；顶会面板由三位不同视角的审稿人按 ICLR 10 分制打分并设硬底线，本次我们还修复了弱点去重 Bug，并新增数据投影函数把测试集真值和大体积原始行剥离出审稿上下文；最后由 DeepRevisionManager 规划文字修订或实验增补，支持全 10 个论文标准章节的定向修补。',
        '论文定稿导出前，还有最后一道硬核防线：L1 到 L4 四层自动化出版质检。',
        [('隔离冷审怎么证明它真的没有看到写作历史？',
          '冷审执行时由 cold_review.py 在独立目录构造只含最终稿与聚合证据的投影包，并将排除清单（含 writing_history）写入 cold_review.json 的 isolation 字段；导出前的 L3 质检脚本会自动解析并校验该隔离记录，缺漏即判 FAIL。')]
    )

    # =========================================================================
    # SLIDE 9: CORE MECHANISM 4 - 4-LAYER VERIFICATION & CROSS-PLATFORM LATEX
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 9, '03 核心机制', '核心机制四：L1–L4 四层自动化出版质检与跨平台排版',
                      '出稿前自动执行 4 项只读校验脚本，任一层不通过即标记告警或失败；agent_memory 实测 4/4 全 PASS（0 孤立数字）')

    layers = [
        ('L1', '证据与统计一致性', 'PASS', C_BLUE,
         '核心检查项：\n▪ 校验 analysis_register.json 完整结构\n▪ 全文正则扫描 paper.md 与 paper.tex 中每一个出现数字\n▪ 核对所有数值均锚定于证据台账或协议常量\n\n实测结果：\norphan_count = 0（零孤立幻觉数字）'),
        ('L2', '摘要结构与质量', 'PASS', C_CYAN,
         '核心检查项：\n▪ 自动抽取论文 Abstract 段落\n▪ 校验单段结构与 150–200 词标准会议长度区间\n▪ 扫描夸大宣称与典型 AI 模板套话\n\n实测结果：\n157 words · 单段规范 · 0 告警'),
        ('L3', '审稿合规与隔离', 'PASS', C_EMERALD,
         '核心检查项：\n▪ 校验 review_report.json 符合标准审稿 Schema\n▪ 核查 cold_review.json 隔离元数据\n▪ 确认 writing_history 已从审稿上下文中显式剔除\n\n实测结果：\nisolation_recorded = True · exit_code = 0'),
        ('L4', 'ICLR 源码与出版审计', 'PASS', C_NAVY,
         '核心检查项：\n▪ 按 ICLR 2026 匿名投稿规则运行 audit_tex.py\n▪ 检查引用键一致性、图件路径存在性与匿名合规\n▪ 若已编译 PDF 则追加执行 audit_pdf.py 视觉与空页检查\n\n实测结果：\naudit_tex PASS · 耗时 0.31s 全量通过'),
    ]
    for i, (code, name, badge, col, body) in enumerate(layers):
        lx = 0.55 + i * 3.12
        add_rect(s, lx, 1.25, 2.94, 4.10, fill=C_CARD, line=C_BORDER)
        add_rect(s, lx, 1.25, 2.94, 0.50, fill=col, line=None, rounded=False)
        add_text(s, lx + 0.14, 1.33, 2.0, 0.34, f'{code}  {name}', size=11.5, bold=True, color=C_WHITE)
        add_pill(s, lx + 2.22, 1.35, 0.60, 0.28, badge, fill=C_EMERALD_BG, color=C_EMERALD, size=9)
        add_text(s, lx + 0.16, 1.90, 2.62, 3.30, body, size=10.0, color=C_TEXT, line_spacing=1.28)

    # Bottom bar: Cross-platform LaTeX engineering
    add_rect(s, 0.55, 5.55, 12.23, 1.30, fill=C_BLUE_BG, line=C_BLUE, line_w=1.1)
    add_text(s, 0.78, 5.66, 11.8, 0.32, '跨平台排版与引用可靠性升级（新建 research/workflow/latex_utils.py）',
             size=12.5, bold=True, color=C_NAVY)
    add_bullets(s, 0.78, 6.02, 5.75, 0.78, [
        ('自动识别 TeX 发行版：', 'pdflatex_command() 仅在 MiKTeX 下追加 -disable-installer，彻底修复 Linux/macOS TeX Live 编译崩毁'),
        ('行内公式与货币双安全：', '精确区分 $\\alpha=0.05$ 与 $100 / $10-$20，防跨 $ 误匹配'),
    ], size=9.8, bullet_color=C_BLUE, space_after=3)
    add_bullets(s, 6.75, 6.02, 5.80, 0.78, [
        ('Unicode 数学安全映射：', '自动将 ≥ ≤ ± × Δ α σ “” — 转为标准 LaTeX 命令'),
        ('引用无断链：', 'render_citations() 同时兼容 [arXivID]、去版本号 ID 与 \\citep{ID}，匿名作者默认 Anonymous Authors'),
    ], size=9.8, bullet_color=C_EMERALD, space_after=3)

    register_notes(
        s, 9, '核心机制四：L1–L4 四层自动化出版质检与跨平台排版', '50 秒',
        '第四项机制是出稿前的四层自动化出版质检，由只读验证引擎依次执行四层检查：L1 扫描 paper.md 和 paper.tex 里的每一个数字，保证没有脱离证据台账的孤立数字；L2 校验摘要单段结构、150 到 200 词长度与 AI 腔；L3 校验冷审隔离元数据；L4 按 ICLR 2026 匿名模板执行 TeX 与可选 PDF 审计。'
        '在我们的最新 agent_memory 端到端运行中，四层全部 PASS，orphan_count 严格为 0，全程仅耗时 0.31 秒。'
        '底部是我们新建的跨平台 LaTeX 工具模块：原版代码硬编码了 Windows MiKTeX 专属参数 -disable-installer，在 Linux 评测机上会直接报错，现已改为自动检测发行版并安全处理行内公式与 Unicode 符号。',
        '介绍完架构与四大机制后，接下来进入第四部分：通过四轮真实实证数据展示系统效果。',
        [('L1 检查“孤立数字为 0”具体是怎么做到的？',
          '我们先把实验分析指标、任务数、预算常量和文献年份提取成白名单集合，再用正则提取正文和 TeX 中的所有数值做集合差集；任何未在白名单中出现的数字都会被抓出来判 FAIL，从而硬性堵死模型编造数值。')]
    )

    # =========================================================================
    # SLIDE 10: FOUR-ROUND EMPIRICAL EVOLUTION OVERVIEW
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 10, '04 实证研究', '四轮实证演进：从基线探索到 Agent 方向核心突破',
                      '坚持问题驱动迭代——每轮暴露的评审短板直接转化为下一轮的工程与科学升级，最终闭环于赛题核心 Agent 记忆方向')

    rounds = [
        ('Round 1', '长上下文配置基线', '2026-10', '3.7 / 10 外部盲审', C_MUTED,
         '▪ 24 任务 × 4 策略 = 96 条件\n▪ 实测 131 次调用 / 114,297 Token\n▪ 窗口基线 25%，检索 100%\n\n暴露短板：\n合成任务偏理想、窗口基线过弱 → 驱动全面重构强基线与探针机制'),
        ('Round 2', '特征缺失探针止损', '2026-11', '8,531 Token 剪枝', C_AMBER,
         '▪ 接入 StructuredAcceptance 与 PilotGate\n▪ 候选 MSE 0.3901 vs 池外强基线 0.0498\n▪ 差距 0.34 > 0.05 阈值触发 no_go\n\n核心收获：\n相对 10 万预算省 91.5%，验证事前早停止损机制真实可用'),
        ('Round 3', 'Pilot 剪枝决策审计', '2026-11', '4.9 / 10（两项 +1）', C_BLUE,
         '▪ 420 合成精确积分 + 540 实证重放\n▪ 系统研究显式 DEFER 与成本损失\n▪ Claims Support +1 & Soundness +1\n\n暴露短板：\n选题偏统计决策而非 Agent 核心、部分模块未接线、缺少跨平台验证'),
        ('Round 4（本次升级）', 'Agent 双时间记忆引擎', '2026-12', 'L1–L4 全 PASS', C_EMERALD,
         '▪ 直击赛题 Agent 核心方向！\n▪ 直接评测自研 VersionedMemoryStore\n▪ 144 留出任务 / 3,024 评测条件\n▪ B=256 精确召回 1.00、压缩 90.7%\n\n核心突破：\n打通全流程接线、原生 Skill、293/293 测试通过，做好终稿送审准备'),
    ]
    for i, (rd, title, dt, badge, col, body) in enumerate(rounds):
        rx = 0.55 + i * 3.12
        add_rect(s, rx, 1.32, 2.94, 5.42, fill=C_CARD, line=col if i == 3 else C_BORDER, line_w=1.8 if i == 3 else 1.0)
        add_rect(s, rx, 1.32, 2.94, 0.74, fill=col, line=None, rounded=False)
        add_text(s, rx + 0.14, 1.38, 2.66, 0.24, f'{rd}  ·  {dt}', size=9.5, color=C_WHITE)
        add_text(s, rx + 0.14, 1.64, 2.66, 0.34, title, size=13, bold=True, color=C_WHITE)
        add_pill(s, rx + 0.22, 2.22, 2.50, 0.34, badge, fill=C_BG, color=col, size=10.5, bold=True)
        add_text(s, rx + 0.16, 2.72, 2.62, 3.85, body, size=10.2, color=C_TEXT, line_spacing=1.32)

    register_notes(
        s, 10, '四轮实证演进总览', '45 秒',
        '我们的研究经历了扎实的四轮迭代，而非一蹴而就。第一轮长上下文基线跑出 3.7 分，暴露了合成任务理想化和弱基线的问题；第二轮据此引入 PilotGate 探针，在特征缺失任务上仅花 8,531 Token 就阻断了打不过强基线的方案；第三轮深耕 Pilot 剪枝与推迟决策成本审计，在 960 组条件上把 Stanford AI 盲审得分拉升到 4.9 分并拿到两项加一；'
        '而本次第四轮升级，我们直面老师与赛题对“Agent 核心技术方向”的要求，打造了直接评测自研 VersionedMemoryStore 的 agent_memory 执行器，跑出 3,024 组条件且 L1–L4 四层质检全绿。',
        '下面先用两页篇幅，重点深入汇报第四轮最新 Agent 双时间记忆引擎的实证设计与消融分析。',
        []
    )

    # =========================================================================
    # SLIDE 11: EMPIRICAL STUDY 1 (NEW) - AGENT MEMORY MAIN RESULTS
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 11, '04 实证研究', '重点实证一（最新）：Agent 双时间记忆基准与主结果',
                      '直接评测自研 JiuwenSwarm VersionedMemoryStore（144 留出任务 × 7 策略 × 3 预算 = 3,024 条件），4 类典型演化场景全覆盖')

    # Top 4 KPI Cards
    add_kpi_card(s, 0.55, 1.18, 2.90, 1.18, '144 / 3,024', '留出任务 / 评测条件', '4 独立随机种子 × 4 演化机制', C_NAVY)
    add_kpi_card(s, 3.66, 1.18, 2.90, 1.18, '1.0000', '可采纳精确召回率 (B=256)', 'BM25 / Lexical / Recent 均为 0.0000', C_BLUE)
    add_kpi_card(s, 6.77, 1.18, 2.90, 1.18, '1.0000', '原子冲突保留率 (B=256)', '同最大 valid_at 竞争事实绝不拆散', C_EMERALD)
    add_kpi_card(s, 9.88, 1.18, 2.90, 1.18, '0.0000', '过时事实泄露率 (B=256)', '无界 full 与近期滑窗泄露 0.50–1.00', C_CORAL)

    # Main Chart
    add_rect(s, 0.55, 2.48, 8.65, 4.42, fill=C_WHITE, line=C_BORDER)
    s.shapes.add_picture(str(CHART_DIR / 'chart1_memory_main.png'), Inches(0.65), Inches(2.55), width=Inches(8.45))

    # Right Side Analysis Card
    add_rect(s, 9.38, 2.48, 3.40, 4.42, fill=C_CARD, line=C_BORDER)
    add_text(s, 9.56, 2.62, 3.05, 0.34, '基准覆盖的四类核心失效机制', size=12, bold=True, color=C_NAVY)
    add_bullets(s, 9.56, 3.02, 3.08, 3.78, [
        ('时序更新（Updates）：', '新事实覆盖旧值，要求准确返回截止点最新生效版本'),
        ('迟到旧事实（Late Stale）：', '旧事件晚于新事件才被系统观测（observed_at 更大但 valid_at 更小），普通时间窗口必然误覆盖'),
        ('同刻未决冲突（Tied Conflict）：', '两个不同来源在同一最大 valid_at 报告冲突值，必须整体保留供下游诚实拒答'),
        ('墓碑删除（Tombstones）：', '显式 delete 记录不可被旧版本复活，防止已撤回信息污染回答'),
    ], size=9.8, bullet_color=C_BLUE, space_after=6)

    register_notes(
        s, 11, '重点实证一：Agent 双时间记忆基准设计与主结果', '60 秒',
        '这是本次升级最重要的新实证，直接对应华为 openJiuwen 赛题的 Agent 记忆与上下文工程核心方向。'
        '我们直接以自研的 VersionedMemoryStore 为评测对象，构建了 4 个独立留出种子、144 个任务、7 种策略、3 档上下文预算、共计 3,024 组评测条件，系统覆盖时序更新、迟到旧事实、同刻未决冲突和墓碑删除四类长程 Agent 记忆难题。'
        '从主结果图可以看到，在 256 proxy tokens 预算下，我们的 versioned 策略同时实现 1.0000 可采纳精确召回、1.0000 原子冲突保留和 0.0000 过时事实泄露；而传统 BM25、词汇匹配和近期滑窗在严格可采纳口径下精确召回均为 0；无界 full 历史虽然覆盖了目标记录，但因必然混入全部过时记录导致过时泄露率高达 1.00。',
        '进一步地，我们通过结构消融与跨预算分析，拆解双时间与原子冲突两个组件各自的独立贡献。',
        [('为什么 full 无界全量的可采纳精确召回也是 0？',
          '因为“可采纳精确召回（admissible exact recall）”的严格定义是：既要选全目标截止时点的全部必需证据，又必须做到零过时事实与零未来事实泄露。full 把整条历史全塞进上下文，100% 混入过时/失效记录，会诱发下游模型读错旧值，因此严格可采纳率为 0。')]
    )

    # =========================================================================
    # SLIDE 12: EMPIRICAL STUDY 1 (CONT.) - ABLATION & EFFICIENCY FRONTIER
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 12, '04 实证研究', '重点实证一（续）：结构消融分析与上下文效率前沿',
                      '双时间过滤与原子冲突打包缺一不可：versioned 仅耗 73.58 proxy tokens（较 full 压缩 90.7%），跨 B=128/256/512 稳定保持 1.00')

    # Full width chart 2
    add_rect(s, 0.55, 1.18, 12.23, 4.20, fill=C_WHITE, line=C_BORDER)
    s.shapes.add_picture(str(CHART_DIR / 'chart2_memory_efficiency.png'), Inches(1.74), Inches(1.26), width=Inches(9.85))

    # Bottom 3 Ablation Insight Cards
    abl_cards = [
        ('消融一：移除 valid_at（no_time）', C_AMBER, C_AMBER_BG,
         '仅按系统观测时间 observed_at 过滤后，可采纳精确召回从 1.00 暴跌至 0.25，过时事实泄露率飙升至 0.50——证明双时间语义对抵抗“迟到旧事实”不可或缺。'),
        ('消融二：移除原子冲突组（no_conflict）', C_BLUE, C_BLUE_BG,
         '若按观测序打破同刻平局，精确召回降至 0.75，原子冲突保留率直接归零（1.00 → 0.00）——下游模型将失去识别证据分歧的能力，极易自信编造。'),
        ('上下文效率与跨预算鲁棒性', C_EMERALD, C_EMERALD_BG,
         'versioned 平均仅注入 73.58 proxy tokens（相对 full 794.37 压缩 90.7%，不到 BM25 的 1/3），且在极紧预算 B=128 到宽松预算 B=512 均稳定保持 1.00。'),
    ]
    for i, (title, col, bg, desc) in enumerate(abl_cards):
        cx = 0.55 + i * 4.14
        add_rect(s, cx, 5.50, 3.95, 1.44, fill=bg, line=col, line_w=1.1)
        add_text(s, cx + 0.14, 5.58, 3.68, 0.30, title, size=11.5, bold=True, color=col)
        add_text(s, cx + 0.14, 5.90, 3.68, 0.96, desc, size=9.8, color=C_TEXT, line_spacing=1.22)

    register_notes(
        s, 12, '结构消融分析与上下文效率前沿', '55 秒',
        '这一页展示的是效率前沿与双因素消融。左图横轴是注入上下文的平均 proxy tokens，纵轴是可采纳精确召回率：可以看到 versioned 稳居左上角最优前沿，仅用 73.58 tokens 就达到 1.00 召回，比全量历史 794.37 tokens 压缩了 90.7%，也远低于 BM25 的 236.75 tokens。'
        '右图是跨越 128、256、512 三档预算的消融曲线：去掉 valid_at 的 no_time 召回暴跌到 0.25 且过时泄露升到 0.50；去掉原子冲突保留的 no_conflict 冲突保留率直接清零；传统 BM25 即使放宽到 512 tokens 召回也只有 0.23。'
        '我们也诚实界定该基准边界：它评估的是结构化记录选择层的确定性正确性，不替代开放域自由文本抽取，下一步可叠加真实大模型阅读端到端评测。',
        '看完最新的 Agent 记忆引擎实证，下面复盘历史三轮中的 PilotGate 早停实测与 4.9/10 外部盲审结果。',
        [('这个基准是确定性合成的，老师如果质疑真实性怎么办？',
          '我们在论文和讲稿中都明确披露边界：该基准专门把“证据选择层失效”与“大模型阅读误差”解耦，类似于系统领域的受控微基准（microbenchmark），所有 144 任务随机种子与代码哈希冻结可完全复现；在仓库 R2 升级轮次中也已结合 LongMemEval 公开数据与真实 DeepSeek API 跑过 3,688 次模型调用验证。')]
    )

    # =========================================================================
    # SLIDE 13: EMPIRICAL STUDY 2 - PILOTGATE STOP & 4.9/10 EXTERNAL REVIEW
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 13, '04 实证研究', '重点实证二：PilotGate 早停止损与 4.9/10 外部盲审复盘',
                      'Stanford Agentic Reviewer 评分从 3.7 跃升至 4.9/10（超过 ICLR 人类均分 4.21，逼近 FARS 5.05），并如实吸收评审改进建议')

    # Top chart 3
    add_rect(s, 0.55, 1.18, 12.23, 3.94, fill=C_WHITE, line=C_BORDER)
    s.shapes.add_picture(str(CHART_DIR / 'chart3_historical_progress.png'), Inches(1.94), Inches(1.26), width=Inches(9.45))

    # Bottom Left: Reviewer Strengths
    add_rect(s, 0.55, 5.26, 6.00, 1.66, fill=C_EMERALD_BG, line=C_EMERALD, line_w=1.1)
    add_text(s, 0.75, 5.35, 5.60, 0.30, 'Stanford Agentic Reviewer 4.9/10 核心肯定（两项指标 +1）',
             size=11.5, bold=True, color=C_EMERALD)
    add_bullets(s, 0.75, 5.70, 5.65, 1.15, [
        ('Claims Support (+1) & Experimental Soundness (+1)：', '420 合成精确积分 + 540 实证重放消除模拟噪声，结论与证据严密对应'),
        ('工程透明与显式 DEFER：', '完整公开种子、协议与代码哈希，清晰揭示推迟判断（DEFER）的收益与代价'),
    ], size=10.0, bullet_color=C_EMERALD, space_after=4)

    # Bottom Right: Reviewer Critiques & Response
    add_rect(s, 6.78, 5.26, 6.00, 1.66, fill=C_AMBER_BG, line=C_AMBER, line_w=1.1)
    add_text(s, 6.98, 5.35, 5.60, 0.30, '外部评审指出的改进空间与本组落地响应', size=11.5, bold=True, color=C_AMBER)
    add_bullets(s, 6.98, 5.70, 5.65, 1.15, [
        ('评审建议：', '补充 Newcombe 等更强配对区间基线、按代价校准阈值、在真实 Agent 轨迹上检验'),
        ('本组落地与安全整改：', '已新建 agent_memory 面向真实 Agent 记忆组件并完成四层质检；且本次已将此前文档与脚本中泄露的私有盲审 Token 彻底脱敏'),
    ], size=10.0, bullet_color=C_AMBER, space_after=4)

    register_notes(
        s, 13, 'PilotGate 早停与 4.9/10 外部盲审复盘', '55 秒',
        '这一页复盘我们前期最重要的两项实证资产。左图是 Stanford Agentic Reviewer 外部 AI 盲审得分演进：第一轮长上下文基线只有 3.7 分，第三轮《Pilot 剪枝与决策成本审计》在 420 组精确积分加 540 组实证重放上跃升至 4.9 分，超过 ICLR 人类均分 4.21，距离 FARS 标杆 5.05 仅差 0.15 分，且在 Claims Support 和 Experimental Soundness 两项核心维度获得 +1。'
        '右图是第二轮特征缺失研究的 PilotGate 早停实测：候选方案 MSE 0.3901 远差于池外强基线 0.0498，仅耗 8,531 Token 就果断剪枝，相对 10 万预估预算节约约 91.5%（我们明确披露分母为预算上限而非全量实测）。'
        '同时我们完整保留了评审提出的配对区间基线与真实 Agent 轨迹建议，这也是推动我们完成第四轮 Agent 记忆升级的直接原因。',
        '接下来向老师汇报大家非常关心的资源消耗全口径总账与成本控制机制。',
        [('4.9 分能直接拿去提交比赛吗？',
          '不能直接冒用——4.9 分是第三轮统计决策方向论文的真实历史盲审记录，不代表 ICLR 最终录用，也还未涵盖最新的 Agent 记忆方向。下一步我们会用真模型跑出最新 agent_memory 终稿 PDF 重新送 paperreview.ai 评测，争取冲击 5.2+ 更高分。')]
    )

    # =========================================================================
    # SLIDE 14: RESOURCE LEDGER & COST CONTROL (VS FARS)
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 14, '04 资源与成本', '全口径资源总账与成本治理机制（较 FARS 降低 2–4 个数量级）',
                      '坚持全口径真实披露，绝不以单次写作局部消耗冒充整轮总开销；单篇完整研究控制在 8 万–44 万 Token，离线回归 0 消耗')

    # Left: Chart 4
    add_rect(s, 0.55, 1.18, 7.25, 4.18, fill=C_WHITE, line=C_BORDER)
    s.shapes.add_picture(str(CHART_DIR / 'chart4_resource_comparison.png'), Inches(0.62), Inches(1.42), width=Inches(7.10))

    # Right: Compact Ledger Table
    add_text(s, 7.98, 1.18, 4.80, 0.30, '历次运行全口径审计台账（resource_report.md）', size=11.5, bold=True, color=C_NAVY)
    add_table(
        s, 7.98, 1.52, 4.80, 3.84,
        ['轮次 / 课题', '调用', '总 Token', '备注'],
        [
            ['R1 长上下文基线', '131', '114,297', '含写作 4,052'],
            ['R2 记忆全面升级', '3,688', '2,331,472', '大规模多模评测'],
            ['R3 统一框架冷审', '12(新)', '275,319', '复用前轮实验'],
            ['R4 数字抗干扰', '6', '84,129', '本地 CPU 训练'],
            ['R5 缺失探针剪枝', '12', '8,531', '早停省 91.5%'],
            ['R6 Pilot 审计', '17', '436,410', '4.9 分全口径'],
            ['R7 Agent 记忆', '0(离线)', '0(离线)', '真模上限 $0.50'],
        ],
        col_widths=[1.55, 0.68, 1.12, 1.45],
        font_size=9.2,
    )

    # Bottom 4 Cost Control Mechanisms
    cost_pills = [
        ('Fail-Closed 预约账本', '请求前先写 requests.jsonl 预约，响应到达立即 fsync 结算；usage 缺失即触发 UnknownSpend 停机', C_NAVY),
        ('UsdBudgetGuard 硬上限', 'OpenAICompatibleGateway 与 OpenJiuwenSDKGateway 统一执行 --max-budget-usd（默认 $0.50）', C_BLUE),
        ('SkillPack 提示词瘦身', 'SHA-256 校验后受控压缩 153 个技能规范文件，单次系统提示 Token 压降约 50%', C_EMERALD),
        ('审稿输入投影裁剪', '_project_review_material 剔除大体积原始行与真值标签，既防泄露又压降审稿成本', C_CYAN),
    ]
    for i, (t, d, col) in enumerate(cost_pills):
        cx = 0.55 + i * 3.12
        add_rect(s, cx, 5.52, 2.94, 1.38, fill=C_CARD, line=col, line_w=1.1)
        add_rect(s, cx, 5.52, 2.94, 0.07, fill=col, line=None, rounded=False)
        add_text(s, cx + 0.14, 5.66, 2.66, 0.28, t, size=10.8, bold=True, color=col)
        add_text(s, cx + 0.14, 5.96, 2.66, 0.86, d, size=9.2, color=C_TEXT, line_spacing=1.2)

    register_notes(
        s, 14, '全口径资源总账与成本控制机制', '50 秒',
        '资源控制占赛题 10 分，也是工程落地的关键。左侧对数坐标柱状图对比了赛题标杆 FARS 的 1.14 亿 Token 与我们各轮实测总消耗：除 R2 大规模多模型实验外，单篇完整研究的真实全口径开销在 8.4 万到 43.6 万 Token 之间，较标杆降低 2 到 3 个数量级；触发探针早停的 R5 更是只有 8,531 Token。'
        '右侧表格坚持全口径披露——比如 4.9 分的 R6 我们如实披露含选题、写作与多轮评审在内的 436,410 Token，绝不拿单次写作的 6,500 Token 来鱼目混珠。'
        '底部四项成本治理机制——预约结算 Fail-Closed 账本、美元硬上限护栏、SkillPack 提示词压缩和审稿数据投影——已在全部源码中实装。',
        '下面进入第五部分，汇报我们对 openJiuwen / JiuwenSwarm 框架的源码级扩展、全仓测试与现场演示方案。',
        [('为什么 R2 的 Token 有 233 万那么多？',
          'R2 是 11 月初专门做的大规模多模型对照升级实验，跑了 2,770 个回答条件加 850 次语义评审，属于批量消融科研实验账单，而非单篇自动写论文的开销。我们同样如实记入总账，确保所有花费有据可查。')]
    )

    # =========================================================================
    # SLIDE 15: OPENJIUWEN / JIUWENSWARM FRAMEWORK CONTRIBUTION (3 RAILS)
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 15, '05 框架贡献', 'openJiuwen / JiuwenSwarm 源码扩展：3 类可复用 Rail',
                      '基于 AgentRail 生命周期开发并验证 3 类 Harness Rail 与干净统一补丁（8 文件 / +528 行），并打通 --use-sdk 真传输')

    rails = [
        ('ContextBudgetRail', 'context_budget.py + rails/context_budget_rail.py', C_BLUE, [
            ('生命周期挂载：', 'before_invoke 按预算筛选历史证据，after_model_call 同步落盘响应与 usage'),
            ('四种策略：', '支持 full / recent / retrieve / retrieve_summary 受控注入'),
            ('严格边界：', '仅约束当前注入的历史上下文，不篡改持久化原始会话历史'),
        ]),
        ('VersionedMemoryRail', 'versioned_memory.py + rails/versioned_memory_rail.py', C_EMERALD, [
            ('双时间语义：', '严格区分 valid_at（生效时间）与 observed_at（获知时间）双截止过滤'),
            ('原子冲突与墓碑：', '同最大 valid_at 的竞争值与 delete 墓碑作为不可分割原子组打包'),
            ('实证闭环：', '已被 agent_memory_study.py 直接评测（3,024 条件）并通过 13 项专项单测'),
        ]),
        ('FrozenMessagesRail', 'rails/frozen_messages_rail.py + rails/__init__.py', C_CYAN, [
            ('传输前逐字核验：', '拦截 _CheckedModel 与 _FrozenContext，校验发往模型的消息零改写'),
            ('防隐式工具/重呼：', '禁止未授权工具调用与隐式二次调用，响应即刻触发计费回调'),
            ('本次关键修复：', '补齐 rails/__init__.py 导出、移除全局 logging.disable(CRITICAL) 副作用'),
        ]),
    ]
    for i, (name, path_str, col, bullets) in enumerate(rails):
        rx = 0.55 + i * 4.14
        add_rect(s, rx, 1.25, 3.95, 3.72, fill=C_CARD, line=col, line_w=1.2)
        add_rect(s, rx, 1.25, 3.95, 0.64, fill=col, line=None, rounded=False)
        add_text(s, rx + 0.16, 1.31, 3.64, 0.30, name, size=13.5, bold=True, color=C_WHITE)
        add_text(s, rx + 0.16, 1.62, 3.64, 0.24, path_str, size=8.5, color=C_WHITE, font=FONT_MONO)
        add_bullets(s, rx + 0.16, 2.02, 3.64, 2.82, bullets, size=10.2, bullet_color=col, space_after=7)

    # Bottom Patch + SDK + Honest Boundary Bar
    add_rect(s, 0.55, 5.16, 12.23, 1.74, fill=C_NAVY, line=None)
    add_text(s, 0.78, 5.28, 11.75, 0.32, '补丁资产、SDK 真接线与诚实状态声明', size=12.5, bold=True, color=C_CYAN)
    add_bullets(s, 0.78, 5.66, 5.75, 1.15, [
        ('统一干净补丁：', 'output/framework_contribution.patch 已通过 git apply --stat 验证（8 文件 / +528 行），并保留 upstream_jiuwen_rails/ 精简离线镜像'),
        ('--use-sdk 真接线：', 'paper_agent.py 新增 OpenJiuwenSDKGateway，检测到 openjiuwen 后真实经 ReActAgent + FrozenMessagesRail 调用'),
    ], size=9.8, color=C_WHITE, bullet_color=C_CYAN, lead_color=RGBColor(0x67, 0xE8, 0xF9), space_after=5)
    add_bullets(s, 6.72, 5.66, 5.85, 1.15, [
        ('多模型兼容修复：', '取消对 OpenAI / deepseek-chat 硬编码厂商私有 extra_body，提升跨平台可用性'),
        ('诚实状态声明：', '当前已备好完整 PR 模板（见 framework_contribution.md 第五节），尚未正式合并至 openJiuwen 上游主干，不夸大宣称已被官方合入'),
    ], size=9.8, color=C_WHITE, bullet_color=RGBColor(0xFB, 0xBF, 0x24), lead_color=RGBColor(0xFD, 0xE6, 0x8A), space_after=5)

    register_notes(
        s, 15, 'openJiuwen / JiuwenSwarm 框架扩展与三类 Rail', '55 秒',
        '这一页专门汇报对华为 openJiuwen 与 JiuwenSwarm 的源码扩展。我们基于 AgentRail 生命周期开发了三类按需挂载的 Harness Rail：'
        '第一是 ContextBudgetRail，在模型调用前做预算内上下文筛选并在调用后立即落盘账单；第二是 VersionedMemoryRail，实现双时间过滤与原子冲突打包，已由我们的 agent_memory 基准直接实证；第三是 FrozenMessagesRail，在传输前逐字核对消息并禁止隐式工具和二次调用。'
        '本次升级中，我们修掉了补丁里遗漏导出 FrozenMessagesRail 以及导入即全局关闭 logging 的严重隐患，并在 paper_agent.py 中新增 OpenJiuwenSDKGateway 让 --use-sdk 真正走通 SDK 传输。补丁共 8 文件 528 行已通过 git apply 校验。我们也诚实说明，目前尚未向上游官方仓库正式提交合并 PR，待答辩后由队长用个人账号按文档模板提交。',
        '如此多的模块和补丁如何保证改完不出错？请看下一张全仓自动化测试与质量整改成果。',
        [('你们修掉的全局 logging.disable(CRITICAL) 有什么危害？',
          '旧版代码在文件顶层写了 logging.disable(logging.CRITICAL)，只要宿主程序一 import 这个 Rail，整个 Python 进程的日志系统会被彻底静默，非常不利于上游框架复用。本次已完全移除，改为局部调整 SDK 命名空间日志级别，并同步更新到了 patch 补丁中。')]
    )

    # =========================================================================
    # SLIDE 16: ENGINEERING VERIFICATION & UPGRADE RESULTS
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 16, '05 工程验证', '全面自动化测试验证与本次代码质量整改成果',
                      '坚持「每次改动必跑真实测试」：离线核心与 E2E 61/61 通过、全仓非外部依赖套件 293/293 通过，测试中主动揪出 4 个真实隐患')

    # 4 Big KPIs
    add_kpi_card(s, 0.55, 1.18, 2.90, 1.20, '293 / 293', '全仓离线测试通过', '0 failed · 21 subtests passed (50.5s)', C_EMERALD)
    add_kpi_card(s, 3.66, 1.18, 2.90, 1.20, '61 / 61', '核心 + E2E 回归通过', '原 49 项 + 新增 12 项整改回归测试', C_BLUE)
    add_kpi_card(s, 6.77, 1.18, 2.90, 1.20, '153 / 153', 'SkillPack 完整性校验', 'SHA-256 逐字节通过 · 补丁 8 文件有效', C_CYAN)
    add_kpi_card(s, 9.88, 1.18, 2.90, 1.20, '-38.2 MB', '仓库瘦身与安全脱敏', '清理 13,331 冗余文件 · 0 残留 Token', C_NAVY)

    # Left Card: Concrete Bugs Caught & Fixed
    add_rect(s, 0.55, 2.55, 6.00, 4.30, fill=C_CARD, line=C_BORDER)
    add_text(s, 0.78, 2.70, 5.55, 0.34, '本次深度审计与实测中主动揪出并修复的典型问题', size=13, bold=True, color=C_NAVY)
    add_bullets(s, 0.78, 3.12, 5.58, 3.60, [
        ('LaTeX 公式正则跨 $ 吞货币：', '回归测试发现 "$100 ... $\\alpha=0.05$" 误跨 $ 匹配，改为 [^$\\n]+? 并拦截货币区间'),
        ('无效 pivot_target 写脏状态：', '将校验前置至 _validate()，确保非法回退原子抛错且 workflow 状态零污染'),
        ('干净克隆路径断裂：', '修复 memory_analysis.py / review_upgrade.py 硬编码 submodule 路径，30 项分析测试全绿'),
        ('敏感 Token 与笔误清零：', '全仓检索揪出盲审文档与 2 份 PPT 脚本中残留的明文 Token 并全部脱敏；修正 README 评分量表笔误（统一 10 分制）'),
        ('清理无关第三方代码：', '移除 38MB vendored ppt-master 与手机工具 xiaoyi_phone_tools，仓库聚焦核心代码'),
    ], size=10.2, bullet_color=C_BLUE, space_after=6)

    # Right Card: Transparent Scope & Verification Matrix
    add_rect(s, 6.78, 2.55, 6.00, 4.30, fill=C_CARD, line=C_BORDER)
    add_text(s, 7.00, 2.70, 5.55, 0.34, '真实测试矩阵与外部可选依赖透明口径', size=13, bold=True, color=C_NAVY)
    add_table(
        s, 7.00, 3.12, 5.56, 2.55,
        ['验证项', '覆盖范围', '真实结果'],
        [
            ['offline_core + e2e', '基线、记忆、剪枝、路由、新增回归', '61 passed (0 fail)'],
            ['全仓离线套件', '47 个测试文件（Python 3.13）', '293 passed, 3 skip'],
            ['compileall 语法', 'research / baseline / rails / tests', '退出码 0'],
            ['patch & skillpack', 'git apply --stat & SkillPack.verify', '8 文件 / 153 文件 OK'],
            ['agent_memory E2E', '144 任务 + 2 图 + L1–L4 质检', '4/4 PASS (0 告警)'],
        ],
        col_widths=[1.65, 2.38, 1.53],
        font_size=9.5,
    )
    add_rect(s, 7.00, 5.82, 5.56, 0.88, fill=C_AMBER_BG, line=C_AMBER, line_w=0.9)
    add_text(s, 7.14, 5.90, 5.30, 0.74,
             '本机未装可选依赖而跳过的 4 个测试文件（透明披露）：test_proxy_tokenizer.py（需 tiktoken）、test_agent_invocation.py 与 test_response_logging.py（需 openjiuwen）、test_workflow_delivery.py（需 pdflatex；交付打包已离线实测通过）。',
             size=8.8, color=C_TEXT, line_spacing=1.22)

    register_notes(
        s, 16, '全面自动化测试验证与本次代码质量整改成果', '50 秒',
        '工程质量不能靠嘴说，要靠真实测试说话。本机 Python 3.13 环境下，离线核心与端到端套件 61 项全部通过，全仓库 47 个非外部依赖测试文件共 293 项全部通过、零失败；SkillPack 153 个文件和 8 文件 patch 全部校验通过。'
        '更重要的是，我们在写回归测试的过程中主动抓出了 4 类真实隐患：比如 LaTeX 行内公式正则跨美元符号误吞货币、无效回退目标污染状态机、干净克隆路径断裂，以及两份旧 PPT 脚本里隐藏的盲审 Token，已全部彻底修复并把仓库瘦身了 38MB。'
        '同时我们坦诚披露右下角说明：因本机未装 tiktoken、openjiuwen 和 pdflatex，依赖这三者的 4 个测试文件需在完整环境中补跑，其余交付打包逻辑均已离线实测通过。',
        '如果评委老师想现场检查运行效果，我们准备了 4 条秒级可复现命令与标准交付目录树。',
        [('测试通过率 100% 就能证明系统没有 Bug 吗？',
          '我们非常清醒：293 项通过证明核心契约、状态机、账本和确定性实验回归无破坏，但它不等同于 100% 分支覆盖率，也不替代真实大模型联网环境下的长尾异常处理；因此我们额外设计了 Fail-Closed 账本和 --strict-live 严格模式兜底。')]
    )

    # =========================================================================
    # SLIDE 17: LIVE DEMO WORKFLOW & OFFICIAL SUBMISSION STRUCTURE
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 17, '05 演示与交付', '现场复现演示流程与 CCF BDCI 官方标准交付结构',
                      '无需 API Key、零网络费用即可在 30 秒内现场复现环境自检、选题锦标赛、端到端论文生成与四层质检')

    # Left: 4 Live Demo Commands
    add_rect(s, 0.55, 1.25, 6.75, 5.55, fill=C_CARD, line=C_BORDER)
    add_text(s, 0.78, 1.40, 6.3, 0.34, '现场答辩可一键演示的 4 条真实命令（零费用秒级出结果）', size=13, bold=True, color=C_NAVY)

    cmds = [
        ('Step 1 · 环境与能力只读自检（~1s）',
         'python -m research doctor --skip-api-probe',
         '输出 Python、openjiuwen SDK、API Key 与 pdflatex 可用状态，不花任何费用'),
        ('Step 2 · 选题锦标赛与排序裁决（~1s）',
         'python -m research.workflow --project runtime/demo_t tournament \\\n  --literature-file tests/fixtures/agent_memory_literature_pack.json --auto-fallback',
         '量化比较候选方案，输出胜出者 am1 (4.455) 与备选队列 am2 (3.975)'),
        ('Step 3 · 一键端到端生成 Agent 记忆论文 + 四层质检（~2s）',
         'python -m research generate --study agent_memory \\\n  --literature-file tests/fixtures/agent_memory_literature_pack.json \\\n  --output-dir output/runs/demo_agent_memory',
         '产出 paper.tex、2 张图件、证据台账与 L1–L4 全 PASS 质检报告（加 --enable-model --use-sdk 切真模型）'),
        ('Step 4 · 运行全量离线自动化回归测试（~45s）',
         'python -m pytest -m "offline_core or e2e_offline" -q --tb=short',
         '离线复核 61 项核心与端到端测试（全仓 293 项）100% 绿灯通过'),
    ]
    for i, (title, cmd, desc) in enumerate(cmds):
        cy = 1.85 + i * 1.20
        add_text(s, 0.78, cy, 6.3, 0.24, title, size=10.5, bold=True, color=C_BLUE)
        add_rect(s, 0.78, cy + 0.26, 6.30, 0.56, fill=C_CODE_BG, line=None)
        add_text(s, 0.90, cy + 0.30, 6.08, 0.48, cmd, size=8.6, color=RGBColor(0xA7, 0xF3, 0xD0), font=FONT_MONO, line_spacing=1.12)
        add_text(s, 0.78, cy + 0.85, 6.3, 0.26, desc, size=9.0, color=C_MUTED)

    # Right: Official Submission Tree
    add_rect(s, 7.52, 1.25, 5.26, 5.55, fill=C_CARD, line=C_BORDER)
    add_text(s, 7.75, 1.40, 4.85, 0.34, '严格对齐官方约定的交付目录结构', size=13, bold=True, color=C_NAVY)

    tree_txt = (
        "JiuwenSwarmPaperAgent.zip\n"
        "└── JiuwenSwarmPaperAgent/\n"
        "    ├── paper/\n"
        "    │   └── paper.pdf                # 英文 ICLR 2026 终稿\n"
        "    ├── AgenticReviewer/\n"
        "    │   └── PaperReview-AccessToken.txt  # 私有凭据(不入Git)\n"
        "    ├── code/\n"
        "    │   ├── research/                # 11阶段FSM/双模/质检\n"
        "    │   ├── skills/jiuwenswarm-paper-agent/ # 原生Skill\n"
        "    │   ├── upstream_jiuwen_rails/   # 3类Rail离线副本\n"
        "    │   └── baseline/ & tests/       # 基线与自动化测试\n"
        "    ├── docs/\n"
        "    │   ├── architecture.md          # 系统架构设计\n"
        "    │   ├── module_call.md           # openJiuwen调用清单\n"
        "    │   └── innovation.md            # 核心创新点说明\n"
        "    ├── framework_contribution.md    # 框架贡献与PR指引\n"
        "    ├── framework_contribution.patch # 8文件干净补丁\n"
        "    ├── resource_report.md           # 全口径资源总账\n"
        "    └── 提交说明.md                   # 复现与核对清单"
    )
    add_rect(s, 7.75, 1.86, 4.80, 4.02, fill=C_CODE_BG, line=None)
    add_text(s, 7.88, 1.96, 4.55, 3.84, tree_txt, size=8.9, color=RGBColor(0xE2, 0xE8, 0xF0),
             font=FONT_MONO, line_spacing=1.22)

    add_rect(s, 7.75, 6.02, 4.80, 0.62, fill=C_EMERALD_BG, line=C_EMERALD, line_w=0.9)
    add_text(s, 7.88, 6.08, 4.55, 0.50,
             'delivery.py 打包器已同步升级：白名单拷贝上述全部 6 份正式文档、原生 Skill 与 6 个 Rail 源码，绝不混入密钥与缓存。',
             size=9.2, bold=True, color=C_EMERALD)

    register_notes(
        s, 17, '现场复现演示流程与官方标准交付目录', '45 秒',
        '这一页方便各位老师课后或现场直接检验我们的系统。左侧 4 条命令全部支持零费用离线运行，我们也打包成了一键脚本 scripts/run_live_demo.ps1：第一步用 doctor 自检环境；第二步跑选题锦标赛；第三步 2 秒内产出完整英文 Agent 记忆论文 TeX、2 张高清图件与 L1–L4 全 PASS 质检报告；第四步用 pytest 复核测试套件。'
        '同时我们已经用本机 LaTeX 引擎真实编译出了 4 页双盲 ICLR 2026 PDF 成品（docs/papers/agent_memory_iclr2026_preview.pdf，含 audit_pdf 5/5 全 PASS），也编译好了本地中文 Web 工作台（scripts/start_workbench.ps1），随时可以切换展示。右侧是严格按 CCF BDCI 赛题约定整理好的最终提交包目录树，6 份官方必需文档与 delivery.py 白名单打包器全部就绪。',
        '接下来向老师汇报第 6 组五位成员的分工产出，以及我们对项目局限和后续行动的诚实规划。',
        [('现场演示如果断网了能跑吗？',
          '完全可以！run_live_demo.ps1 里的全部演示步骤与 start_workbench.ps1 本地中文工作台都不需要外网和 API Key，在断网的答辩教室里 20 秒内就能跑完并直接打开编译好的 4 页 ICLR PDF、定量图件与 verification_report.json。')]
    )

    # =========================================================================
    # SLIDE 18: TEAM DIVISION & HONEST NEXT STEPS
    # =========================================================================
    s = prs.slides.add_slide(blank)
    add_header_footer(s, 18, '05 分工与反思', '第 6 组成员分工产出与诚实局限 / 后续行动计划',
                      '五位成员职责清晰、均有真实仓库工程产出；如实区分“已完成验证项”与“答辩后需队长账号完成的外部动作”')

    # Left: Team Table
    add_text(s, 0.55, 1.24, 6.65, 0.32, '第 6 组成员分工与对应工程产出（福州大学 计算机与大数据学院）',
             size=12.5, bold=True, color=C_NAVY)
    add_table(
        s, 0.55, 1.62, 6.75, 4.35,
        ['成员与学号', '负责方向', '核心工程与文档产出'],
        [
            ['金若曦\n102402127', '文档与答辩统筹', '6 份官方赛题交付文档、系统使用说明书、课程报告、答辩 PPT 与逐页讲稿 Q&A'],
            ['洪豊幀\n102402124', '任务与实验审计', '双时间记忆与多轮对照任务数据、3,024 条件实证统计、全口径 Token 资源总账'],
            ['黄炜杰\n102402126', '论文与排版工程', '证据台账驱动英文写作、matplotlib 定量出图、跨平台 latex_utils 与 ICLR 排版'],
            ['黄俊翔\n102402125', '测试与质量保障', '293 项离线自动化测试套件、新增 12 项整改回归、L1–L4 质检与安全脱敏复核'],
            ['王智洋\n102402136', '架构与框架集成', '11 阶段 FSM 状态机、门禁与路由、3 类 JiuwenSwarm Rail、SDK 网关与原生 Skill'],
        ],
        col_widths=[1.42, 1.48, 3.85],
        font_size=9.8,
    )
    add_text(s, 0.55, 6.12, 6.75, 0.65,
             '开发过程说明：本组开发合理借助大模型与 AI 编程工具辅助编码与文档整理；团队全程负责赛题拆解、架构决策、真实实验组织、代码审查、全量测试复核与结果边界把关。',
             size=9.5, color=C_MUTED, line_spacing=1.25)

    # Right: Honest Limitations & 4 Concrete Next Actions
    add_rect(s, 7.52, 1.24, 5.26, 5.58, fill=C_CARD, line=C_BORDER)
    add_text(s, 7.75, 1.40, 4.85, 0.34, '诚实局限与答辩后 4 项收尾清单', size=13, bold=True, color=C_NAVY)
    todos = [
        ('01 · 已完成代码合主干与 PDF / 工作台交付', C_EMERALD,
         '全部升级已通过 PR #5 合入 GitHub main；已完成 4 页 ICLR 2026 PDF 编译（5/5 审计 PASS）与中文 Web 工作台构建，随时可现场演示。'),
        ('02 · 接入真模型润色并送审 paperreview.ai', C_BLUE,
         '当前 PDF 为离线确定性基准版；配置真实 API_KEY 与 --use-sdk 产出最终润色稿后，上传 Stanford Agentic Reviewer 获取对应私有 Access Token。'),
        ('03 · 提交 openJiuwen 官方上游 PR', C_CYAN,
         '按 framework_contribution.md 第五节模板，由队长用个人账号基于 8 文件干净补丁向 openJiuwen/jiuwenswarm 提 PR 并回填真实 PR 链接。'),
        ('04 · 赛后 AtomGit 开源与开放域实证扩展', C_AMBER,
         '按赛题约定开源至 AtomGit openJiuwen/agent-store；学术上继续补充 Newcombe 配对区间与真实 Agent 开放域对话轨迹验证。'),
    ]
    for i, (t, col, desc) in enumerate(todos):
        ty = 1.88 + i * 1.20
        add_rect(s, 7.75, ty, 4.80, 1.06, fill=C_BG, line=col, line_w=1.0)
        add_rect(s, 7.75, ty, 0.09, 1.06, fill=col, line=None, rounded=False)
        add_text(s, 7.94, ty + 0.08, 4.50, 0.28, t, size=10.5, bold=True, color=col)
        add_text(s, 7.94, ty + 0.38, 4.50, 0.62, desc, size=9.3, color=C_TEXT, line_spacing=1.18)

    register_notes(
        s, 18, '第 6 组成员分工产出与诚实局限/后续计划', '45 秒',
        '左侧是第 6 组五位同学的具体分工与对应代码、测试、文档产出，每位同学的工作都落在仓库实处；我们也如实说明开发过程合理使用了大模型与开发工具辅助，团队负责核心设计、实验组织与严格复核。'
        '右侧是我们对当前完成状态与赛后收尾的透明清单：第一，全部工程升级已通过 PR #5 合并至 GitHub 主干，并已完成 4 页 ICLR 2026 PDF 真实编译（含 audit_pdf 5/5 通过）与本地中文 Web 工作台构建；第二，当前 PDF 为离线确定性基准版，若用于正式赛题终稿提报，还需接入真实 API_KEY 润色并上传 Stanford Agentic Reviewer 获取新论文一一对应的私有 Access Token；第三，由队长用个人账号基于 8 文件干净补丁向 openJiuwen 提交上游 PR；第四，赛后开源至 AtomGit 并继续扩展开放域真实 Agent 轨迹评测。',
        '最后用一页总结本次项目的核心工程收获，感谢各位老师。',
        [('老师问：你们现在这份 PDF 已经送过 Stanford Agentic Reviewer 了吗？',
          '非常诚实向老师汇报：目前有 4.9/10 官方盲审实绩的是第三轮 Pilot 剪枝论文，而第四轮最新编好的 4 页 agent_memory ICLR PDF 已通过全部 5 项本地出版质检（含 audit_pdf），它是离线确定性基准版，尚未做真模型润色和上传 paperreview.ai，我们绝不把旧论文的 Token 张冠李戴到新论文上。')]
    )

    # =========================================================================
    # SLIDE 19: CLOSING / Q&A (Deep Navy Hero)
    # =========================================================================
    s = prs.slides.add_slide(blank)
    set_bg(s, C_NAVY_DEEP)
    add_rect(s, 0, 0, 13.333, 0.14, fill=C_CYAN, line=None, rounded=False)
    add_rect(s, 0, 7.36, 13.333, 0.14, fill=C_BLUE, line=None, rounded=False)

    add_pill(s, 5.42, 0.72, 2.50, 0.36, 'SUMMARY  &  Q&A', fill=C_BLUE, color=C_WHITE, size=10.5)
    add_text(s, 0.85, 1.25, 11.63, 0.68, '项目总结：用严谨的软件工程，让科研 Agent 可信、经济、可复现',
             size=25, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER)

    pillars = [
        ('可信防幻觉', C_CYAN,
         '11 阶段 SHA-256 契约状态机\n可执行路由越界即停绝不编造\n隔离冷审 + L1–L4 零孤立数字质检'),
        ('经济低消耗', C_EMERALD,
         'PilotGate 开发集探针早停止损\n双时间记忆上下文压缩 90.7%\n全口径 Token 较标杆降 2–4 个数量级'),
        ('开放可复现', RGBColor(0x60, 0xA5, 0xFA),
         '3 类 JiuwenSwarm Rail + 528 行补丁\n原生 Team Skill + 6 份官方标准文档\n293/293 全仓离线测试零费用秒级复核'),
    ]
    for i, (t, col, desc) in enumerate(pillars):
        px = 0.85 + i * 3.98
        add_rect(s, px, 2.25, 3.66, 2.38, fill=RGBColor(0x13, 0x31, 0x58), line=col, line_w=1.4)
        add_rect(s, px, 2.25, 3.66, 0.08, fill=col, line=None, rounded=False)
        add_text(s, px + 0.22, 2.48, 3.22, 0.42, t, size=18, bold=True, color=col, align=PP_ALIGN.CENTER)
        add_text(s, px + 0.22, 3.04, 3.22, 1.40, desc, size=12, color=C_WHITE, align=PP_ALIGN.CENTER, line_spacing=1.55)

    add_text(s, 0.85, 5.15, 11.63, 0.65, '感谢各位评委老师聆听与指导 · 欢迎提问！',
             size=26, bold=True, color=C_CYAN, align=PP_ALIGN.CENTER)
    add_text(s, 0.85, 6.02, 11.63, 0.72,
             '福州大学 计算机与大数据学院 · 《大数据项目实践》第 6 组\n'
             '金若曦 · 洪豊幀 · 黄炜杰 · 黄俊翔 · 王智洋    |    GitHub: MieSheeeep/JiuwenSwarmPaperAgent',
             size=12, color=C_LIGHT_TEXT, align=PP_ALIGN.CENTER, line_spacing=1.45)

    register_notes(
        s, 19, '项目总结与致谢', '30 秒',
        '总结我们的全部工作，可以归结为三个关键词：第一是“可信防幻觉”，通过 11 阶段 SHA-256 状态机、路由越界阻断、隔离冷审与 L1–L4 零孤立数字质检，约束大模型不编造结论；第二是“经济低消耗”，通过 PilotGate 探针早停、双时间记忆 90.7% 上下文压缩与 Fail-Closed 预算账本，将科研开销较标杆降低 2 到 4 个数量级；第三是“开放可复现”，交付 3 类 JiuwenSwarm Rail 干净补丁、原生 Team Skill、6 份标准赛题文档与 293 项全仓自动化测试。'
        '以上就是第 6 组的全部结题汇报，恳请各位老师批评指正，欢迎提问！',
        '汇报完毕，进入评委提问环节。',
        [('做完这个项目，你们最大的工程体会是什么？',
          '最大的体会是：科研 Agent 的核心难点从来不是“让大模型生成华丽英文”，而是“用确定性的软件工程契约管住大模型的盲目自信”。只有把状态机、事前验收、探针早停、代码级账本和只读自动质检真正串成闭环，科研智能体才具备可信落地的价值。')]
    )

    OUT_PPTX.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(OUT_PPTX))
    print(f'Saved PPTX ({len(prs.slides)} slides): {OUT_PPTX}')


def write_script_markdown():
    lines = [
        '# 第 6 组《大数据项目实践》结题答辩逐页讲稿与 Q&A 预案（升级终版）',
        '',
        '- **对应 PPT**：`docs/第6组_结题答辩PPT_升级终版.pptx`（19 页，16:9 宽屏，内嵌同步备注）',
        '- **答辩团队**：福州大学 计算机与大数据学院 第 6 组（金若曦、洪豊幀、黄炜杰、黄俊翔、王智洋）',
        '- **预计总时长**：约 13 分 30 秒 – 14 分 30 秒（契合 12–15 分钟结题答辩节奏）',
        '- **口径声明**：全篇数据均直接来自真实实验账本与最新代码实测（`agent_memory` 3,024 条件 L1–L4 全 `PASS`、历次全口径 Token 总账、全仓离线测试 293/293 通过、核心与端到端 61/61 通过）；历史外部盲审 4.9/10 仅归属第三轮 Pilot 剪枝论文，不代表 ICLR 录用或最终赛题总分；上游 PR 尚未合并，所有私有 Token 已全仓脱敏。',
        '',
        '---',
        '',
    ]
    for rec in SCRIPT_RECORDS:
        lines.append(f"## 第 {rec['page']:02d} 页：{rec['title']}")
        lines.append('')
        lines.append(f"- **建议用时**：{rec['duration']}")
        lines.append('')
        lines.append('### 逐字答辩讲稿')
        lines.append(rec['script'])
        lines.append('')
        lines.append(f"### 换页过渡语\n> {rec['transition']}")
        lines.append('')
        if rec['qa']:
            lines.append('### 评委可能提问与应答预案')
            for q, a in rec['qa']:
                lines.append(f'- **问**：{q}')
                lines.append(f'- **答**：{a}')
            lines.append('')
        lines.append('---')
        lines.append('')
    OUT_SCRIPT.write_text('\n'.join(lines), encoding='utf-8')
    print(f'Saved synchronized script: {OUT_SCRIPT}')


if __name__ == '__main__':
    build_deck()
    write_script_markdown()
