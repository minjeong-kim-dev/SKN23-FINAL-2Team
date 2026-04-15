"""
ArchitectureAgent 아키텍처 다이어그램 생성 (원본 이미지 스타일)
Usage: python backend/scripts/generate_arch_diagram.py
Output: arch_agent_diagram.pdf
"""

import matplotlib
matplotlib.rcParams['font.family'] = ['Malgun Gothic', 'DejaVu Sans']
matplotlib.rcParams['axes.unicode_minus'] = False

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch
from matplotlib.backends.backend_pdf import PdfPages

# ── 색상 ─────────────────────────────────────────────────────────────────────
BG        = '#272822'
PANEL1    = '#383830'
PANEL2    = '#44443c'
PANEL3    = '#3a3a35'
PANEL_RAG = '#2a3530'   # RagEngine 패널
BOX_F     = '#1e1e1a'
BOX_E     = '#888880'
DICT_F    = '#1a3030'
DICT_E    = '#4ecdc4'
RAG_F     = '#1a2820'
RAG_E     = '#52c97a'   # 초록 (RagEngine)
CAD_F     = '#1a1a30'
CAD_E     = '#8888cc'
WHITE     = '#f8f8f2'
GRAY      = '#999990'
LTGRAY    = '#ccccbb'
TEAL      = '#4ecdc4'
GREEN     = '#52c97a'
ARROW_C   = '#aaaaaa'
PANEL_LBL = '#bbbbaa'
TITLE_C   = '#f8f8f2'


def make_figure():
    fig, ax = plt.subplots(figsize=(13.0, 18.0))
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(BG)
    ax.set_xlim(0, 13)
    ax.set_ylim(0, 18)
    ax.axis('off')
    return fig, ax


def draw_box(ax, x, y, w, h, fill=BOX_F, ec=BOX_E, lw=1.0, radius=0.12, zorder=3):
    p = FancyBboxPatch((x, y), w, h,
        boxstyle=f"round,pad=0,rounding_size={radius}",
        facecolor=fill, edgecolor=ec, linewidth=lw, zorder=zorder)
    ax.add_patch(p)


def draw_panel(ax, x, y, w, h, fill=PANEL1, ec='none', lw=0, radius=0.18, zorder=1):
    p = FancyBboxPatch((x, y), w, h,
        boxstyle=f"round,pad=0,rounding_size={radius}",
        facecolor=fill, edgecolor=ec, linewidth=lw, zorder=zorder)
    ax.add_patch(p)


def txt(ax, x, y, s, size=8.5, color=WHITE, ha='center', va='center',
        weight='normal', zorder=6, ls=1.35):
    ax.text(x, y, s, fontsize=size, color=color, ha=ha, va=va,
            fontweight=weight, zorder=zorder, linespacing=ls)


def arrow(ax, x1, y1, x2, y2, color=ARROW_C, lw=1.0, zorder=5,
          hw=0.12, hl=0.18):
    ax.annotate('', xy=(x2, y2), xytext=(x1, y1),
        arrowprops=dict(
            arrowstyle=f'->,head_width={hw},head_length={hl}',
            color=color, lw=lw),
        zorder=zorder)


def line(ax, x1, y1, x2, y2, color=ARROW_C, lw=0.9, zorder=4, ls='-'):
    ax.plot([x1, x2], [y1, y2], color=color, lw=lw, zorder=zorder,
            linestyle=ls, solid_capstyle='round')


def draw_diagram(ax):

    # ── 제목 ─────────────────────────────────────────────────────────────────
    txt(ax, 0.35, 17.65, '1. 전체 구조도',
        size=14, color=TITLE_C, ha='left', weight='bold')

    # ══════════════════════════════════════════════════════════════════════════
    # 사용자 메시지
    # ══════════════════════════════════════════════════════════════════════════
    draw_box(ax, 4.5, 16.55, 4.0, 0.75)
    txt(ax, 6.5, 16.93, '사용자 메시지', size=10)
    arrow(ax, 6.5, 16.55, 6.5, 15.95)

    # ══════════════════════════════════════════════════════════════════════════
    # ArchitectureAgent 패널
    # ══════════════════════════════════════════════════════════════════════════
    draw_panel(ax, 0.3, 12.85, 12.4, 3.1, fill=PANEL1, zorder=1)
    txt(ax, 0.55, 15.82, 'ArchitectureAgent  (architecture_agent.py)',
        size=7.8, color=PANEL_LBL, ha='left', va='top')

    # ArchitectureAgent 메인 박스
    draw_box(ax, 4.2, 14.7, 4.6, 0.85)
    txt(ax, 6.5, 15.13, 'ArchitectureAgent\narchitecture_agent.py', size=9)

    # 사전 청크 박스 (오른쪽)
    draw_box(ax, 9.3, 14.7, 2.9, 0.85, fill=DICT_F, ec=DICT_E, lw=1.3)
    txt(ax, 10.75, 15.13, '사전 청크\ndata/dictionaries/', size=8.2, color=TEAL)
    txt(ax, 10.75, 15.72,
        'call_review_agent 시 주입\n레이어·블록명 사전',
        size=7.0, color=GRAY)
    line(ax, 8.8, 15.13, 9.3, 15.13, color=TEAL, lw=0.8)

    # ArchAgent → LLM 박스
    arrow(ax, 6.5, 14.7, 6.5, 14.1)

    draw_box(ax, 3.5, 13.25, 6.0, 0.78)
    txt(ax, 6.5, 13.64, 'LLM  tool_choice="auto"  →  툴 선택', size=9)

    arrow(ax, 6.5, 13.25, 6.5, 12.85)

    # ══════════════════════════════════════════════════════════════════════════
    # ArchWorkflowHandler 박스
    # ══════════════════════════════════════════════════════════════════════════
    draw_box(ax, 3.2, 12.1, 6.6, 0.75)
    txt(ax, 6.5, 12.48, 'ArchWorkflowHandler\nworkflow_handler.py', size=9)

    # ══════════════════════════════════════════════════════════════════════════
    # WorkflowHandler 패널
    # ══════════════════════════════════════════════════════════════════════════
    draw_panel(ax, 0.3, 8.35, 12.4, 3.75, fill=PANEL1, zorder=1)

    # 브랜치 레이블 + 선
    branches = [
        (2.6,  'call_query_agent'),
        (6.5,  'call_review_agent'),
        (10.8, 'call_action_agent'),
    ]
    for bx, lbl in branches:
        txt(ax, bx, 11.85, lbl, size=7.8, color=LTGRAY)
        line(ax, bx, 12.1, bx, 11.5, lw=0.9)

    # 내부 패널
    draw_panel(ax, 0.55, 8.55, 11.9, 2.95, fill=PANEL2, zorder=2)
    txt(ax, 0.75, 11.38, 'ArchWorkflowHandler (workflow_handler.py)',
        size=7.5, color=PANEL_LBL, ha='left', va='top')

    # 서브 박스 3개
    sub_boxes = [
        (0.75,  9.0, 3.4, 1.1, 'QueryAgent\nRagEngine (멀티쿼리 RAG)'),
        (4.65,  9.0, 3.7, 1.1, 'Review Pipeline'),
        (8.75,  9.0, 3.2, 1.1, 'ActionAgent\nC# 제어 명령 JSON'),
    ]
    for sx, sy, sw, sh, lbl in sub_boxes:
        draw_box(ax, sx, sy, sw, sh, zorder=3)
        txt(ax, sx + sw/2, sy + sh/2, lbl, size=8.8)

    # 브랜치 → 박스 연결
    targets_x = [2.45, 6.5, 10.35]
    box_cx    = [2.45, 6.5, 10.35]
    for i, (bx, _) in enumerate(branches):
        tx = box_cx[i]
        line(ax, bx, 11.5, bx, 11.2, lw=0.9)
        if abs(bx - tx) > 0.05:
            line(ax, bx, 11.2, tx, 11.2, lw=0.9)
            line(ax, tx, 11.2, tx, 10.1, lw=0.9)
        else:
            line(ax, bx, 11.2, bx, 10.1, lw=0.9)

    # ══════════════════════════════════════════════════════════════════════════
    # RagEngine 패널 (QueryAgent 아래)
    # ══════════════════════════════════════════════════════════════════════════
    draw_panel(ax, 0.3, 4.85, 7.1, 3.5, fill=PANEL_RAG, zorder=1)
    txt(ax, 0.55, 8.23, 'RagEngine  (services/rag/engine.py)',
        size=7.8, color='#88ccaa', ha='left', va='top')

    # QueryAgent → RagEngine 화살표
    arrow(ax, 2.45, 9.0, 2.45, 8.35)

    # RagEngine 내부: 쿼리 구성
    draw_box(ax, 0.55, 7.35, 6.65, 0.75, fill=RAG_F, ec=RAG_E, lw=1.0, zorder=3)
    txt(ax, 3.88, 7.73,
        '메인 쿼리  +  arch 고정 서브쿼리 10개  =  총 11개 쿼리',
        size=8.0, color=GREEN)

    # 병렬 화살표 표현
    for xi in [1.05, 2.2, 3.88, 5.55, 6.7]:
        line(ax, xi, 7.35, xi, 7.0, lw=0.7, color=GREEN, ls='--')
    line(ax, 1.05, 7.0, 6.7, 7.0, lw=0.7, color=GREEN, ls='--')

    txt(ax, 3.88, 6.78, '병렬 하이브리드 검색  (asyncio.gather)',
        size=7.5, color=GRAY)

    # 검색 단계 박스
    search_steps = [
        (0.55, 'Dense 검색\n(BGE-M3)'),
        (2.45, 'Sparse 검색\n(Lexical)'),
        (4.35, 'RRF 취합\n+ 중복 제거'),
        (5.45, 'Reranker\n(1회)'),
    ]
    step_w = 1.7
    for i, (sx, lbl) in enumerate(search_steps):
        draw_box(ax, sx, 5.65, step_w, 0.82, fill=BOX_F, ec=RAG_E, lw=0.8, zorder=3)
        txt(ax, sx + step_w/2, 5.65 + 0.41, lbl, size=7.5, color=WHITE)
        if i < len(search_steps) - 1:
            nx = sx + step_w
            arrow(ax, nx, 5.65 + 0.41,
                  nx + (search_steps[i+1][0] - nx) * 0.5 + 0.0,
                  5.65 + 0.41, color=RAG_E, lw=0.7, hw=0.08, hl=0.12)

    txt(ax, 3.88, 5.3, '최종 8개 법규 청크 반환', size=7.8, color=GREEN)

    # RagEngine → document_chunks 표시
    draw_box(ax, 0.55, 4.98, 6.65, 0.27,
             fill='#1a2015', ec='#446644', lw=0.7, radius=0.06, zorder=3)
    txt(ax, 3.88, 5.12,
        'document_chunks  (domain="arch")  |  temp_document_chunks',
        size=7.2, color='#88aa88')

    # ══════════════════════════════════════════════════════════════════════════
    # Review Pipeline 패널
    # ══════════════════════════════════════════════════════════════════════════
    draw_panel(ax, 0.3, 0.85, 8.3, 4.0, fill=PANEL3, zorder=1)
    txt(ax, 0.55, 4.73, 'Review Pipeline  (sub/review)',
        size=7.8, color=PANEL_LBL, ha='left', va='top')

    # Review Pipeline 박스 → ArchParserAgent 화살표
    arrow(ax, 6.5, 9.0, 5.4, 4.85)

    # ArchParserAgent
    draw_box(ax, 3.3, 3.85, 4.0, 0.85, zorder=3)
    txt(ax, 5.3, 4.28, 'ArchParserAgent\nparser.py  /  도면 엔티티 분류', size=8.2)

    # Parser → Compliance
    arrow(ax, 5.3, 3.85, 5.3, 3.1)

    # 사전 청크 주입
    draw_box(ax, 0.5, 2.68, 2.1, 0.82, fill=DICT_F, ec=DICT_E, lw=1.2, zorder=3)
    txt(ax, 1.55, 3.09, '사전 청크\n주입', size=8.2, color=TEAL)
    arrow(ax, 2.6, 3.09, 3.3, 3.09, color=TEAL, lw=0.9, hw=0.1, hl=0.15)

    # ComplianceAgent
    draw_box(ax, 3.3, 2.68, 4.0, 0.82, zorder=3)
    txt(ax, 5.3, 3.09, 'ComplianceAgent\ncompliance.py  /  법규+사전 위반 검증',
        size=8.0)

    # Compliance → Report / Revision 분기
    line(ax, 5.3, 2.68, 5.3, 2.35)
    line(ax, 1.75, 2.35, 6.0, 2.35)
    arrow(ax, 1.75, 2.35, 1.75, 1.88)
    arrow(ax, 6.0,  2.35, 6.0,  1.88)

    # ReportAgent
    draw_box(ax, 0.5, 0.98, 2.5, 0.85, zorder=3)
    txt(ax, 1.75, 1.41, 'ReportAgent\nreport.py', size=8.2)

    # RevisionAgent
    draw_box(ax, 4.65, 0.98, 2.7, 0.85, zorder=3)
    txt(ax, 6.0, 1.41, 'RevisionAgent\nrevision.py  /  AutoFix 계산', size=8.2)

    # ══════════════════════════════════════════════════════════════════════════
    # JSON 명령 + C# CAD 클라이언트
    # ══════════════════════════════════════════════════════════════════════════
    line(ax, 10.35, 9.0, 10.35, 6.2)
    txt(ax, 10.85, 7.7, 'JSON 명령', size=8.0, color=LTGRAY, ha='left')
    arrow(ax, 10.35, 6.2, 10.35, 5.55)

    draw_box(ax, 8.7, 4.72, 3.9, 0.78, fill=CAD_F, ec=CAD_E, lw=1.3)
    txt(ax, 10.65, 5.11, 'C# CAD 클라이언트\n(DrawingPatcher)', size=8.5, color='#aaaadd')


def main():
    output = 'arch_agent_diagram.pdf'
    with PdfPages(output) as pdf:
        fig, ax = make_figure()
        draw_diagram(ax)
        plt.tight_layout(pad=0)
        pdf.savefig(fig, facecolor=BG, bbox_inches='tight', dpi=200)
        plt.close(fig)
    print(f'saved: {output}')


if __name__ == '__main__':
    main()
