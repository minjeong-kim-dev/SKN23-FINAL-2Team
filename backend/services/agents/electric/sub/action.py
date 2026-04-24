"""
File    : backend/services/agents/electric/sub/action.py
Author  : 김지우
Create  : 2026-04-23
Description : 선택된 객체를 전체 도면·법규와 비교 분석해 수정 명령을 생성합니다. (전기 도메인)
"""

import json
import logging
from backend.services.llm_service import generate_answer
from backend.services.agents.electric.sub.review.parser import ParserAgent

# ── 객체 타입별 허용 fix 유형 안내 (LLM 판단 기준) ───────────────────────────
_TYPE_FIX_GUIDE = """\
[객체 타입별 수정 타입 제약]
▸ BLOCK / INSERT (설비 심볼)
    - ATTRIBUTE : 블록 속성 변경 (attribute_tag + new_value)
    - LAYER     : 레이어 변경
    - MOVE / ROTATE / SCALE / DELETE : 위치·배율·삭제
▸ LINE / POLYLINE / LWPOLYLINE (전선·배관 등 선 객체)
    - LAYER     : 전선 규격·회로 구분은 레이어로 표현 ← 전선 굵기 변경 시 반드시 이 방법 사용
    - COLOR / LINETYPE / LINEWEIGHT : 시각 표현 변경
    - MOVE / ROTATE / SCALE / DELETE
    ❌ ATTRIBUTE 불가 — 선 객체에는 블록 속성이 없음
▸ TEXT / MTEXT (주석·태그 텍스트)
    - TEXT_CONTENT : 텍스트 내용 변경  (new_text)
    - TEXT_HEIGHT  : 글자 크기 변경    (new_height)
    - LAYER / COLOR / MOVE / DELETE
    ❌ ATTRIBUTE 불가
▸ CIRCLE / ARC / ELLIPSE
    - LAYER / COLOR / LINETYPE / LINEWEIGHT / MOVE / DELETE
    - GEOMETRY : 원 중심·반지름·각도 변경 (좌표 계산 필요)
    ❌ ATTRIBUTE 불가

[전선 레이어 명명 규칙 — LAYER fix 사용 시]
  Cable_1.5SQ   Cable_2.5SQ   Cable_4.0SQ   Cable_6.0SQ
  Cable_10SQ    Cable_16SQ    Cable_25SQ    Cable_35SQ
  전압 구분이 필요하면: Cable_2.5SQ_220V, Cable_4.0SQ_380V 형식 사용"""

_MOVE_GUIDE = """\
[이동(MOVE) 규칙 — 반드시 준수]
- 사용자가 '~만큼 이동' 또는 '왼쪽/오른쪽/위/아래로 이동'을 요청하면:
  → auto_fix.type = "MOVE", delta_x = 수평이동량(mm), delta_y = 수직이동량(mm)
  → delta 값은 반드시 숫자(float)로 기입. 오른쪽→양수 X, 위→양수 Y
  ✅ 올바른 예: {"type": "MOVE", "delta_x": 500.0, "delta_y": 0.0}
  ❌ 잘못된 예: {"type": "GEOMETRY", ...}  ← 절대 사용 금지 (기존 형상 파괴 위험)
- 이격거리 보정 등 정확한 좌표를 계산할 수 없을 때는 delta를 0으로 두고
  reason에 "수동 이동 필요 — 이격거리 XXmm 확보 요망"을 기재하세요."""

_AUTO_FIX_SCHEMA = """\
[auto_fix 완전한 스키마 — 필드 누락 시 수정이 동작하지 않음]
  LAYER      : {"type": "LAYER",       "new_layer": "레이어명"}
  MOVE       : {"type": "MOVE",        "delta_x": 수평mm, "delta_y": 수직mm}
  ATTRIBUTE  : {"type": "ATTRIBUTE",   "attribute_tag": "태그명", "new_value": "새값"}
  TEXT_CONTENT:{"type": "TEXT_CONTENT","new_text": "내용"}
  TEXT_HEIGHT : {"type": "TEXT_HEIGHT","new_height": 높이숫자}
  COLOR      : {"type": "COLOR",       "new_color": ACI정수} ← 1=빨강 2=노랑 3=초록 4=청록 5=파랑
  LINETYPE   : {"type": "LINETYPE",    "new_linetype": "CONTINUOUS"}
  LINEWEIGHT : {"type": "LINEWEIGHT",  "new_lineweight": mm숫자} ← 예: 0.25
  ROTATE     : {"type": "ROTATE",      "angle": 도, "base_x": X, "base_y": Y}
  SCALE      : {"type": "SCALE",       "scale_x": 배율, "base_x": X, "base_y": Y}
  DELETE     : {"type": "DELETE"}
  GEOMETRY   : {"type": "GEOMETRY",    ...} ← 좌표가 확실할 때만 사용"""


class ActionAgent:
    def __init__(self):
        self.parser = ParserAgent()

    async def analyze_and_fix(self, context: dict, domain: str = "elec") -> dict:
        active_ids = set(context.get("active_object_ids") or [])
        raw_layout = context.get("raw_layout_data") or "{}"
        mapping_table = context.get("mapping_table")

        parsed_result = self.parser.parse(raw_layout, mapping_table=mapping_table)
        all_elements = parsed_result.get("elements") or []

        drawing_data = context.get("drawing_data") or {}
        is_focus_mode = drawing_data.get("context_mode") == "full_with_focus"

        if active_ids:
            selected    = [e for e in all_elements if e.get("handle") in active_ids]
            surrounding = [e for e in all_elements if e.get("handle") not in active_ids]
        elif is_focus_mode:
            selected    = all_elements
            surrounding = []
        else:
            selected    = all_elements
            surrounding = []

        if not selected:
            logging.info("[ActionAgent] 분석 대상 없음")
            return {
                "analysis": "분석할 수 있는 선택 객체가 없습니다.",
                "fixes": [],
                "message": "수정할 객체를 AutoCAD에서 선택하거나 범위에 포함시킨 후 다시 시도하세요."
            }

        retrieved_laws = context.get("retrieved_laws") or []
        law_text = "\n".join(
            r.get("content", "") or r.get("snippet", "")
            for r in retrieved_laws[:5]
        ) or "법규 데이터 없음"

        domain_hint = "전기설비기술기준(KEC) 및 내선규정"

        system_prompt = f"""당신은 {domain_hint} 전문 CAD 도면 수정 엔지니어입니다.
[검토 대상 객체]를 분석하고, 수정이 필요한 항목에 대해 구체적인 수정 명령을 JSON으로 생성하세요.

━━━ 절대 규칙 ━━━
1. handle 값은 입력 데이터 그대로 복사하세요. 절대 바꾸지 마세요.
   (이 값으로 C# 플러그인이 AutoCAD 객체를 찾습니다.)
2. 수정이 불필요한 객체는 fixes에 포함하지 마세요.
3. auto_fix는 반드시 모든 필수 필드를 포함해야 합니다. 누락 시 수정이 무시됩니다.

{_TYPE_FIX_GUIDE}

{_MOVE_GUIDE}

{_AUTO_FIX_SCHEMA}

[출력 JSON 스키마]
{{
  "analysis": "객체별 분석 요약 (한국어, 마크다운 사용 가능)",
  "fixes": [
    {{
      "handle":   "원본 handle 값 그대로",
      "type":     "객체의 raw_type",
      "reason":   "수정 이유 (한국어)",
      "action":   "LAYER | MOVE | ATTRIBUTE | TEXT_CONTENT | COLOR | ...",
      "auto_fix": {{ /* 위 스키마에서 해당 타입의 완전한 객체 */ }}
    }}
  ],
  "message": "사용자에게 보여줄 요약 메시지 (한국어)"
}}"""

        user_instr = (context.get("user_request") or "").strip()
        user_block = f"[사용자가 요청한 작업 — 반드시 반영]\n{user_instr}\n\n" if user_instr else ""

        user_prompt = (
            f"{user_block}"
            f"[검토 대상 객체 ({len(selected)}개)]:\n"
            f"{json.dumps(selected, ensure_ascii=False, indent=2)}\n\n"
            f"[주변 참고 컨텍스트]:\n"
            f"{json.dumps(surrounding[:8], ensure_ascii=False, indent=2) if surrounding else '없음'}\n\n"
            f"[{domain_hint}]:\n{law_text}\n\n"
            "대상 객체의 타입(raw_type)을 확인하고, 해당 타입에 맞는 fix 유형을 선택하여 수정 명령을 JSON으로 출력하세요."
        )

        try:
            result = await generate_answer(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user",   "content": user_prompt},
                ],
                response_format={"type": "json_object"},
            )
            if not isinstance(result, dict):
                result = json.loads(result) if isinstance(result, str) else {}

            # auto_fix 후처리: delta_x/delta_y 타입 보정 (LLM이 문자열로 줄 때)
            fixes = result.get("fixes") or []
            for fix in fixes:
                af = fix.get("auto_fix") or {}
                if isinstance(af, dict) and af.get("type") == "MOVE":
                    af["delta_x"] = _safe_float(af.get("delta_x", 0))
                    af["delta_y"] = _safe_float(af.get("delta_y", 0))
                    fix["auto_fix"] = af
                if isinstance(af, dict) and af.get("type") == "COLOR":
                    nc = af.get("new_color")
                    if nc is not None:
                        af["new_color"] = int(float(str(nc)))
                        fix["auto_fix"] = af

            result["fixes"] = fixes
            result.setdefault("analysis", "분석 완료")
            result.setdefault(
                "message",
                f"선택 객체 {len(selected)}개 분석 완료. {len(fixes)}개 수정 필요."
            )

            logging.info(
                "[ActionAgent] 분석 완료: selected=%d fixes=%d handles=%s",
                len(selected),
                len(fixes),
                [f.get("handle") for f in fixes[:5]],
            )
            return result

        except Exception as e:
            logging.error("[ActionAgent] LLM 분석 실패: %s", e)
            return {
                "analysis": "분석 중 오류 발생",
                "fixes": [],
                "message": f"수정 분석 중 오류가 발생했습니다: {e}"
            }


def _safe_float(value) -> float:
    """문자열·None 등 다양한 입력을 float으로 변환."""
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return 0.0
