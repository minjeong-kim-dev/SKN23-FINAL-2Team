"""
건축 에이전트 아키텍처 PDF 생성 스크립트
Usage: conda run -n final_env python backend/scripts/generate_arch_pdf.py
"""

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

# ── 폰트 등록 ──────────────────────────────────────────────────────────────
pdfmetrics.registerFont(TTFont("Malgun", "C:/Windows/Fonts/malgun.ttf"))
pdfmetrics.registerFont(TTFont("MalgunBd", "C:/Windows/Fonts/malgunbd.ttf"))

# ── 색상 팔레트 ─────────────────────────────────────────────────────────────
BG       = colors.HexColor("#1a1a2e")   # 페이지 배경 (진한 네이비)
PANEL    = colors.HexColor("#16213e")   # 패널 배경
BOX_DARK = colors.HexColor("#0f3460")   # 다크 박스
BOX_MID  = colors.HexColor("#1a4a6b")   # 미드 박스
BOX_BLUE = colors.HexColor("#1e6091")   # 블루 박스
BOX_TEAL = colors.HexColor("#0d7377")   # 틸 박스 (사전)
BOX_GOLD = colors.HexColor("#c9a84c")   # 골드 (강조)
ARROW    = colors.HexColor("#4ecdc4")   # 화살표
TEXT_W   = colors.white
TEXT_G   = colors.HexColor("#a0aec0")   # 회색 텍스트
TEXT_Y   = colors.HexColor("#f6e05e")   # 노란 텍스트
BORDER   = colors.HexColor("#2d3748")

W, H = A4  # 595 x 842 pt


def draw_rect(c, x, y, w, h, fill=BOX_DARK, stroke=BORDER, radius=4):
    c.setFillColor(fill)
    c.setStrokeColor(stroke)
    c.setLineWidth(0.8)
    c.roundRect(x, y, w, h, radius, fill=1, stroke=1)


def draw_text(c, text, x, y, font="Malgun", size=8, color=TEXT_W, align="center", width=0):
    c.setFont(font, size)
    c.setFillColor(color)
    if align == "center" and width:
        c.drawCentredString(x + width / 2, y, text)
    elif align == "right":
        c.drawRightString(x, y, text)
    else:
        c.drawString(x, y, text)


def arrow(c, x1, y1, x2, y2, label="", color=ARROW):
    c.setStrokeColor(color)
    c.setFillColor(color)
    c.setLineWidth(1.2)
    c.line(x1, y1, x2, y2)
    # 화살표 머리
    import math
    angle = math.atan2(y2 - y1, x2 - x1)
    size = 5
    c.setFillColor(color)
    p = c.beginPath()
    p.moveTo(x2, y2)
    p.lineTo(x2 - size * math.cos(angle - 0.4), y2 - size * math.sin(angle - 0.4))
    p.lineTo(x2 - size * math.cos(angle + 0.4), y2 - size * math.sin(angle + 0.4))
    p.close()
    c.drawPath(p, fill=1, stroke=0)
    if label:
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        c.setFont("Malgun", 6.5)
        c.setFillColor(TEXT_Y)
        c.drawCentredString(mx, my + 4, label)


def page_bg(c):
    c.setFillColor(BG)
    c.rect(0, 0, W, H, fill=1, stroke=0)


# ═══════════════════════════════════════════════════════════════════════════
# PDF 생성
# ═══════════════════════════════════════════════════════════════════════════
def generate(output="arch_agent_architecture.pdf"):
    c = canvas.Canvas(output, pagesize=A4)

    # ── PAGE 1: 전체 구조도 ──────────────────────────────────────────────────
    page_bg(c)

    # 제목
    draw_text(c, "건축 에이전트 (ArchitectureAgent) — 전체 구조도",
              0, H - 22*mm, font="MalgunBd", size=13, color=TEXT_W, align="center", width=W)
    draw_text(c, "CAD-SLLM Agent  |  AI-05  |  2026-04-15",
              0, H - 29*mm, font="Malgun", size=8, color=TEXT_G, align="center", width=W)

    # 구분선
    c.setStrokeColor(BOX_BLUE)
    c.setLineWidth(0.5)
    c.line(20*mm, H - 31*mm, W - 20*mm, H - 31*mm)

    # ── 섹션 1 레이블 ─────────────────────────────────────────────────────
    draw_text(c, "1. 전체 구조도", 20*mm, H - 38*mm, font="MalgunBd", size=10, color=TEXT_Y)

    # ── 사용자 메시지 박스 ────────────────────────────────────────────────
    ux, uy, uw, uh = W/2 - 35*mm, H - 52*mm, 70*mm, 10*mm
    draw_rect(c, ux, uy, uw, uh, fill=BOX_GOLD)
    draw_text(c, "👤  사용자 메시지 / CAD JSON (C#)", ux, uy + 3*mm, size=8.5, color=colors.black, align="center", width=uw)

    # 아래 화살표
    arrow(c, W/2, uy, W/2, uy - 8*mm)

    # ── ArchitectureAgent 박스 ────────────────────────────────────────────
    ax, ay, aw, ah = 20*mm, H - 80*mm, W - 40*mm, 22*mm
    draw_rect(c, ax, ay, aw, ah, fill=BOX_DARK, stroke=BOX_BLUE)
    draw_text(c, "ArchitectureAgent  (architecture_agent.py)",
              ax, ay + 14*mm, font="MalgunBd", size=9.5, color=TEXT_W, align="center", width=aw)
    draw_text(c, "LLM  tool_choice=\"auto\"  →  ARCH_SUB_AGENT_TOOLS 중 하나 선택",
              ax, ay + 8*mm, size=8, color=TEXT_G, align="center", width=aw)
    draw_text(c, "MappingAgent 없음 — 임베딩 검색 + 사전 청크가 자동 처리",
              ax, ay + 3*mm, size=7.5, color=colors.HexColor("#68d391"), align="center", width=aw)

    # 아래 화살표
    arrow(c, W/2, ay, W/2, ay - 8*mm)

    # ── ArchWorkflowHandler 박스 ─────────────────────────────────────────
    wx, wy, ww, wh = 20*mm, H - 108*mm, W - 40*mm, 14*mm
    draw_rect(c, wx, wy, ww, wh, fill=BOX_MID, stroke=BOX_BLUE)
    draw_text(c, "ArchWorkflowHandler  (workflow_handler.py)",
              wx, wy + 8*mm, font="MalgunBd", size=9, color=TEXT_W, align="center", width=ww)
    draw_text(c, "툴 라우팅:  call_query_agent  |  call_review_agent  |  call_action_agent",
              wx, wy + 3*mm, size=8, color=TEXT_G, align="center", width=ww)

    # 3갈래 화살표
    branches = [
        (W/2 - 75*mm, "call_query_agent"),
        (W/2,          "call_review_agent"),
        (W/2 + 75*mm,  "call_action_agent"),
    ]
    start_y = wy
    end_y   = wy - 35*mm

    for bx, label in branches:
        arrow(c, W/2, start_y, bx, end_y, label=label)

    # ── 3개 서브 박스 ─────────────────────────────────────────────────────
    sub_y = end_y - 14*mm
    sub_h = 14*mm
    sub_w = 50*mm

    # QueryAgent
    qx = W/2 - 75*mm - sub_w/2
    draw_rect(c, qx, sub_y, sub_w, sub_h, fill=BOX_BLUE)
    draw_text(c, "QueryAgent", qx, sub_y + 9*mm, font="MalgunBd", size=8.5, color=TEXT_W, align="center", width=sub_w)
    draw_text(c, "sub/query.py", qx, sub_y + 5*mm, size=7.5, color=TEXT_G, align="center", width=sub_w)
    draw_text(c, "하이브리드 RAG", qx, sub_y + 1.5*mm, size=7, color=ARROW, align="center", width=sub_w)

    # Review Pipeline
    rx = W/2 - sub_w/2
    draw_rect(c, rx, sub_y, sub_w, sub_h, fill=BOX_BLUE)
    draw_text(c, "Review Pipeline", rx, sub_y + 9*mm, font="MalgunBd", size=8.5, color=TEXT_W, align="center", width=sub_w)
    draw_text(c, "sub/review/", rx, sub_y + 5*mm, size=7.5, color=TEXT_G, align="center", width=sub_w)
    draw_text(c, "Parser→Compliance→Report→Revision", rx, sub_y + 1.5*mm, size=6.5, color=ARROW, align="center", width=sub_w)

    # ActionAgent
    acx = W/2 + 75*mm - sub_w/2
    draw_rect(c, acx, sub_y, sub_w, sub_h, fill=BOX_BLUE)
    draw_text(c, "ActionAgent", acx, sub_y + 9*mm, font="MalgunBd", size=8.5, color=TEXT_W, align="center", width=sub_w)
    draw_text(c, "sub/action.py", acx, sub_y + 5*mm, size=7.5, color=TEXT_G, align="center", width=sub_w)
    draw_text(c, "C# 제어 명령 JSON", acx, sub_y + 1.5*mm, size=7, color=ARROW, align="center", width=sub_w)

    # QueryAgent 아래 화살표 → RAG 상세
    arrow(c, W/2 - 75*mm, sub_y, W/2 - 75*mm, sub_y - 10*mm)

    # ── RAG 파이프라인 박스 ───────────────────────────────────────────────
    rr_y = sub_y - 26*mm
    rr_x = W/2 - 75*mm - 33*mm
    rr_w = 66*mm
    rr_h = 16*mm
    draw_rect(c, rr_x, rr_y, rr_w, rr_h, fill=BOX_DARK, stroke=colors.HexColor("#4ecdc4"))
    draw_text(c, "RAG 파이프라인 (3단계)", rr_x, rr_y + 11*mm, font="MalgunBd", size=8, color=ARROW, align="center", width=rr_w)
    draw_text(c, "Dense + Sparse  →  RRF (k=60, n=20)", rr_x, rr_y + 7*mm, size=7.5, color=TEXT_G, align="center", width=rr_w)
    draw_text(c, "→  Reranker (BGE-Reranker-v2-m3, top-5)", rr_x, rr_y + 3*mm, size=7.5, color=TEXT_G, align="center", width=rr_w)

    # Review Pipeline 아래 화살표
    arrow(c, W/2, sub_y, W/2, sub_y - 10*mm)

    # ── Review Pipeline 상세 박스 ─────────────────────────────────────────
    rp_x = W/2 - 55*mm
    rp_y = sub_y - 46*mm
    rp_w = 110*mm
    rp_h = 36*mm
    draw_rect(c, rp_x, rp_y, rp_w, rp_h, fill=colors.HexColor("#0a1628"), stroke=BOX_BLUE)
    draw_text(c, "Review Pipeline  (sub/review/)", rp_x, rp_y + 31*mm, font="MalgunBd", size=8.5, color=TEXT_Y, align="center", width=rp_w)

    steps = [
        ("ArchParserAgent", "parser.py", "entities → walls/spaces/openings/dims"),
        ("ComplianceAgent", "compliance.py", "LLM: 법규 + 사전 → 위반 항목 추출"),
        ("ReportAgent",     "report.py",     "severity 통계 + 위반 리포트"),
        ("RevisionAgent",   "revision.py",   "위반 → DrawingPatcher 수정 대안"),
    ]
    step_w = 24*mm
    gap    = 2*mm
    total  = len(steps) * step_w + (len(steps)-1) * gap
    sx0    = rp_x + (rp_w - total) / 2

    for i, (name, fname, desc) in enumerate(steps):
        sx = sx0 + i * (step_w + gap)
        sy = rp_y + 4*mm
        sh = 22*mm
        draw_rect(c, sx, sy, step_w, sh, fill=BOX_MID, stroke=BOX_BLUE, radius=3)
        draw_text(c, name, sx, sy + 17*mm, font="MalgunBd", size=7, color=TEXT_W, align="center", width=step_w)
        draw_text(c, fname, sx, sy + 13*mm, size=6.5, color=TEXT_G, align="center", width=step_w)
        draw_text(c, desc, sx, sy + 9*mm, size=5.8, color=ARROW, align="center", width=step_w)
        # 사전 주입 표시 (ComplianceAgent만)
        if name == "ComplianceAgent":
            draw_text(c, "▲ 사전 청크", sx, sy + 4*mm, size=6, color=BOX_TEAL, align="center", width=step_w)
        if i < len(steps) - 1:
            ax_ = sx + step_w + 0.3*mm
            ay_ = sy + sh/2
            arrow(c, ax_, ay_, ax_ + gap - 0.6*mm, ay_)

    # 사전 청크 박스 (별도 강조)
    dict_x = rp_x - 38*mm
    dict_y = rp_y + 8*mm
    dict_w = 34*mm
    dict_h = 18*mm
    draw_rect(c, dict_x, dict_y, dict_w, dict_h, fill=BOX_TEAL, stroke=colors.HexColor("#14a085"))
    draw_text(c, "사전 청크", dict_x, dict_y + 13*mm, font="MalgunBd", size=8.5, color=TEXT_W, align="center", width=dict_w)
    draw_text(c, "document_chunks", dict_x, dict_y + 9*mm, size=7, color=TEXT_G, align="center", width=dict_w)
    draw_text(c, "category=dictionary", dict_x, dict_y + 5*mm, size=7, color=TEXT_G, align="center", width=dict_w)
    draw_text(c, "arch_layer / arch_block", dict_x, dict_y + 1.5*mm, size=6.5, color=TEXT_Y, align="center", width=dict_w)

    arrow(c, dict_x + dict_w, dict_y + dict_h/2,
             sx0 + step_w + gap - 1*mm, rp_y + 4*mm + 10*mm,
             label="주입", color=BOX_TEAL)

    # ActionAgent 아래 → C# CAD
    arrow(c, W/2 + 75*mm, sub_y, W/2 + 75*mm, sub_y - 24*mm)
    cad_x = W/2 + 75*mm - 30*mm
    cad_y = sub_y - 38*mm
    draw_rect(c, cad_x, cad_y, 60*mm, 12*mm, fill=colors.HexColor("#2d3748"), stroke=BOX_GOLD)
    draw_text(c, "🖥  C# CAD 클라이언트 (DrawingPatcher)", cad_x, cad_y + 4*mm, size=7.5, color=BOX_GOLD, align="center", width=60*mm)

    # 하단 footer
    c.setFont("Malgun", 7)
    c.setFillColor(TEXT_G)
    c.drawCentredString(W/2, 10*mm, "CAD-SLLM Agent  —  ArchitectureAgent 아키텍처  |  AI-05")

    c.showPage()

    # ── PAGE 2: 서브 에이전트 상세 ──────────────────────────────────────────
    page_bg(c)

    draw_text(c, "2. 서브 에이전트 상세 설명",
              0, H - 22*mm, font="MalgunBd", size=13, color=TEXT_W, align="center", width=W)
    c.setStrokeColor(BOX_BLUE)
    c.setLineWidth(0.5)
    c.line(20*mm, H - 27*mm, W - 20*mm, H - 27*mm)

    sections = [
        {
            "title": "① QueryAgent  (sub/query.py)",
            "color": BOX_BLUE,
            "rows": [
                ("역할",      "건축법 법규 + 사전 청크 하이브리드 RAG 검색"),
                ("단계",      "Dense(BGE-M3) + Sparse(Lexical) → RRF(k=60, n=20) → Reranker(top-5)"),
                ("도메인",    "domain=\"arch\" 필터로 다른 도메인 청크 격리"),
                ("임시시방서","spec_guid + org_id 있을 때 TempDocumentChunk도 병렬 검색"),
                ("반환",      "list[{source, document_id, content, category, doc_name}]"),
            ],
        },
        {
            "title": "② ArchParserAgent  (sub/review/parser.py)",
            "color": BOX_MID,
            "rows": [
                ("역할",      "CadDataExtractor JSON → ArchDrawingContext 변환"),
                ("입력",      "drawing_data: {drawing_unit, entities[], layers[]}"),
                ("단위변환",  "drawing_unit(mm/cm/m/inch/feet) → 모두 mm 기준으로 통일"),
                ("분류기준",  "LWPOLYLINE(constant_width>0 or WALL레이어)→벽 / HATCH→공간 / INSERT→개구부"),
                ("출력",      "{walls, spaces, openings, dimensions, annotations, raw_entity_count}"),
            ],
        },
        {
            "title": "③ ComplianceAgent  (sub/review/compliance.py)",
            "color": BOX_BLUE,
            "rows": [
                ("역할",      "RAG 법규 + 사전 청크 기반 LLM 위반 검증"),
                ("입력",      "drawing_context(파서 결과) + spec_context(법규 + 사전)"),
                ("사전주입",  "[레이어/블록명 사전] + [건축법 법규] 순서로 spec_context 구성"),
                ("출력포맷",  "{violations:[{handle, entity_type, layer, violation_type, reference_rule, current/required_value, severity, reason}]}"),
                ("handle",   "위반 엔티티 handle 필수 포함 → C# RevCloud 위치 특정에 사용"),
            ],
        },
        {
            "title": "④ RevisionAgent  (sub/review/revision.py)",
            "color": BOX_MID,
            "rows": [
                ("역할",      "위반 타입 → DrawingPatcher 12종 AutoFix 액션 매핑"),
                ("매핑표",    "CORRIDOR_WIDTH→SCALE / EXIT_DISTANCE→MOVE / FIRE_DOOR→ATTRIBUTE / LAYER_VIOLATION→LAYER 등"),
                ("SCALE",    "required_value 수치 파싱 → scale_factor 자동 계산 (req/cur)"),
                ("MANUAL",   "자동 수정 범위 초과 시 MANUAL_REVIEW → C#에서 HIGHLIGHT_WARNING"),
                ("출력",      "list[{handle, violation_type, proposed_fix:{action, scale_factor/angle_deg/new_layer...}}]"),
            ],
        },
        {
            "title": "⑤ 사전 청크 방어 전략  (data/dictionaries/)",
            "color": BOX_TEAL,
            "rows": [
                ("문제",      "실무 DWG의 비표준 레이어/블록명을 regex만으로 분류 불가"),
                ("해결",      "레이어/블록명 사전을 document_chunks(category=dictionary)로 인덱싱"),
                ("파일",      "arch_layer_dict.txt / arch_block_dict.txt  (data/dictionaries/)"),
                ("주입시점",  "call_review_agent 호출 시 RAG 결과 앞에 사전 전체 주입"),
                ("인덱싱",    "python -m backend.scripts.index_dictionaries --domain arch [--reset]"),
            ],
        },
    ]

    y_cursor = H - 34*mm
    for sec in sections:
        row_h = 6.5*mm
        total_h = 8*mm + len(sec["rows"]) * row_h + 3*mm
        if y_cursor - total_h < 12*mm:
            # 페이지 넘김
            c.setFont("Malgun", 7)
            c.setFillColor(TEXT_G)
            c.drawCentredString(W/2, 10*mm, "CAD-SLLM Agent  —  ArchitectureAgent 아키텍처  |  AI-05")
            c.showPage()
            page_bg(c)
            y_cursor = H - 20*mm

        box_x = 18*mm
        box_w = W - 36*mm
        draw_rect(c, box_x, y_cursor - total_h, box_w, total_h, fill=PANEL, stroke=sec["color"])

        # 섹션 제목 배경
        draw_rect(c, box_x, y_cursor - 8*mm, box_w, 8*mm, fill=sec["color"], stroke=sec["color"], radius=3)
        draw_text(c, sec["title"], box_x, y_cursor - 5.5*mm, font="MalgunBd", size=9, color=TEXT_W, align="left")

        # 행
        for i, (key, val) in enumerate(sec["rows"]):
            ry = y_cursor - 8*mm - (i + 1) * row_h + 1.5*mm
            # 짝수 행 배경
            if i % 2 == 0:
                draw_rect(c, box_x + 1, ry - 1, box_w - 2, row_h - 0.5, fill=colors.HexColor("#0e1a2e"), stroke=colors.HexColor("#0e1a2e"), radius=0)
            draw_text(c, key, box_x + 3*mm, ry + 1.5*mm, font="MalgunBd", size=7.5, color=TEXT_Y)
            draw_text(c, val, box_x + 23*mm, ry + 1.5*mm, font="Malgun", size=7.5, color=TEXT_W)

        y_cursor -= total_h + 5*mm

    c.setFont("Malgun", 7)
    c.setFillColor(TEXT_G)
    c.drawCentredString(W/2, 10*mm, "CAD-SLLM Agent  —  ArchitectureAgent 아키텍처  |  AI-05")
    c.showPage()

    # ── PAGE 3: 데이터 플로우 & PipingAgent 비교 ───────────────────────────
    page_bg(c)

    draw_text(c, "3. 데이터 플로우  &  PipingAgent 비교",
              0, H - 22*mm, font="MalgunBd", size=13, color=TEXT_W, align="center", width=W)
    c.setStrokeColor(BOX_BLUE)
    c.setLineWidth(0.5)
    c.line(20*mm, H - 27*mm, W - 20*mm, H - 27*mm)

    # 3-1 두 가지 진입 경로
    draw_text(c, "3-1. 진입 경로 (Route A / Route B)", 20*mm, H - 35*mm, font="MalgunBd", size=10, color=TEXT_Y)

    routes = [
        ("Route A  (채팅 기반)", BOX_BLUE,
         ["사용자 채팅 입력",
          "C# → EXTRACT_DATA → DWG JSON 추출",
          "POST /api/v1/cad/analyze",
          "CAD_DATA_READY WebSocket → React Zustand 저장",
          "사용자 검토 요청 채팅",
          "POST /api/v1/agent/execute  (drawing_data 포함)",
          "LangGraph → review_agent_node → ArchitectureAgent.run()",
          "REVIEW_RESULT_UI WebSocket → React 위반 카드"]),
        ("Route B  (자동 분석)", BOX_TEAL,
         ["C# 팔레트에서 건축 도메인 선택",
          "C# → EXTRACT_DATA → DWG JSON 추출",
          "POST /api/v1/cad/analyze  (session_id 포함)",
          "CAD_DATA_READY WebSocket → React 저장",
          "BackgroundTask: process_cad_analysis()",
          "ArchitectureAgent.run()  [자동 실행]",
          "REVIEW_RESULT WebSocket → C# RevCloud 생성",
          "REVIEW_RESULT_UI WebSocket → React 위반 카드"]),
    ]

    col_w = (W - 44*mm) / 2
    for ci, (title, col, steps_) in enumerate(routes):
        cx = 20*mm + ci * (col_w + 4*mm)
        cy = H - 44*mm
        rh = 10*mm + len(steps_) * 7*mm + 4*mm
        draw_rect(c, cx, cy - rh, col_w, rh, fill=PANEL, stroke=col)
        draw_rect(c, cx, cy - 8.5*mm, col_w, 8.5*mm, fill=col, stroke=col, radius=3)
        draw_text(c, title, cx, cy - 6*mm, font="MalgunBd", size=8.5, color=TEXT_W, align="center", width=col_w)
        for si, s in enumerate(steps_):
            sy_ = cy - 8.5*mm - (si+1)*7*mm + 2*mm
            if si % 2 == 0:
                draw_rect(c, cx+1, sy_-0.5, col_w-2, 6.5*mm, fill=colors.HexColor("#0e1a2e"), stroke=colors.HexColor("#0e1a2e"), radius=0)
            draw_text(c, f"{si+1}. {s}", cx + 3*mm, sy_ + 1.5*mm, font="Malgun", size=7.2, color=TEXT_W)

    # 3-2 PipingAgent vs ArchitectureAgent 비교표
    table_top = H - 44*mm - max(10*mm + len(routes[0][2])*7*mm + 4*mm,
                                 10*mm + len(routes[1][2])*7*mm + 4*mm) - 12*mm

    draw_text(c, "3-2. PipingAgent vs ArchitectureAgent 비교", 20*mm, table_top, font="MalgunBd", size=10, color=TEXT_Y)

    headers = ["항목", "PipingAgent (기준)", "ArchitectureAgent (현재)"]
    rows_cmp = [
        ["의도 분류",    "_classify_intent() 별도 함수",     "LLM tool_choice='auto' 직접 선택"],
        ["MappingAgent", "도면 최초 로드 시 1회 실행",        "완전 제거  (임베딩+사전 청크 대체)"],
        ["용어 매핑",    "GV-50→게이트밸브50A (LLM 호출)",    "레이어/블록 사전 청크 RAG 주입"],
        ["WorkflowHandler 툴", "4개 (mapping/query/review/action)", "3개 (query/review/action)"],
        ["RAG 방식",     "하이브리드 RAG",                    "Dense+Sparse → RRF → Reranker"],
        ["handle 필드",  "equipment_id 사용",                "handle(CAD 고유 ID) + equipment_id 동시 설정"],
        ["parser 입력",  "elements[] (배관 전용 구조)",        "entities[] (CAD 표준 타입 직접 사용)"],
    ]

    col_ws = [35*mm, 72*mm, 72*mm]
    hdr_h  = 8*mm
    row_h_ = 7.5*mm
    tx     = 18*mm
    ty     = table_top - 6*mm

    # 헤더
    draw_rect(c, tx, ty - hdr_h, sum(col_ws), hdr_h, fill=BOX_DARK, stroke=BOX_BLUE)
    cx_ = tx
    for hi, hd in enumerate(headers):
        draw_text(c, hd, cx_, ty - 5*mm, font="MalgunBd", size=8, color=TEXT_Y, align="center", width=col_ws[hi])
        cx_ += col_ws[hi]

    for ri, row in enumerate(rows_cmp):
        ry_ = ty - hdr_h - (ri+1)*row_h_
        bg  = colors.HexColor("#0e1a2e") if ri%2==0 else PANEL
        draw_rect(c, tx, ry_, sum(col_ws), row_h_, fill=bg, stroke=BORDER, radius=0)
        cx_ = tx
        for ci_, cell in enumerate(row):
            clr = TEXT_Y if ci_==0 else (colors.HexColor("#68d391") if ci_==2 else TEXT_G)
            draw_text(c, cell, cx_ + 2*mm, ry_ + 2.5*mm, font="Malgun", size=7, color=clr)
            cx_ += col_ws[ci_]

    c.setFont("Malgun", 7)
    c.setFillColor(TEXT_G)
    c.drawCentredString(W/2, 10*mm, "CAD-SLLM Agent  —  ArchitectureAgent 아키텍처  |  AI-05")

    c.save()
    print(f"PDF saved: {output}")


if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else "arch_agent_architecture.pdf"
    generate(out)
