"""
File    : backend/services/agents/fire/sub/action.py
Author  : 김민정
Create  : 2026-04-15
Description : 선택된 소방 설비 객체를 법규와 비교 분석해 수정 명령을 생성합니다.

Modification History:
    - 2026-04-15 (김민정) : CAD 제어 명령 생성 및 전송 인터페이스 구현
    - 2026-04-19 (김민정) : 도면 수정 명령 생성 로직 구현
    - 2026-04-23       : piping 방식과 동일하게 통일 (LLM 기반 analyze_and_fix)
"""

import json
import logging
from backend.services.llm_service import generate_answer

from backend.services.agents.fire.sub.review.parser import ParserAgent


class ActionAgent:
    def __init__(self):
        self.parser = ParserAgent()

    async def analyze_and_fix(self, context: dict, domain: str = "fire") -> dict:
        """
        선택된 객체(active_object_ids) 또는 포커스 영역을 정규화하여 분석하고 수정 명령을 생성합니다.
        """
        active_ids = set(context.get("active_object_ids") or [])
        raw_layout = context.get("raw_layout_data") or "{}"
        mapping_table = context.get("mapping_table")

        # 1. 도면 데이터 정규화
        parsed_result = self.parser.parse(raw_layout, mapping_table=mapping_table)
        all_elements = parsed_result.get("elements") or []

        # 2. 분석 대상 필터링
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
            logging.info("[FireActionAgent] 분석 대상 없음 (active_ids=%s, count=%d)", active_ids, len(all_elements))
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

        system_prompt = f"""당신은 소방(NFSC) 법규 및 스프링클러·소화전 설치 기준 전문 CAD 도면 수정 엔지니어입니다.
[검토 대상 객체]를 [법규 기준]에 비추어 분석하고, 수정이 필요한 항목에 대해 구체적인 수정 명령을 생성하세요.

규칙:
- handle 값은 입력받은 데이터를 기반으로 정확히 매칭하세요.
- 수정이 불필요한 객체는 fixes 에 포함하지 마세요.
- auto_fix.type 및 상세 필드는 C# DrawingPatcher 규격을 엄격히 준수하세요:
  * LAYER: {{"type": "LAYER", "new_layer": "레이어명"}}
  * MOVE: {{"type": "MOVE", "delta_x": 상대X, "delta_y": 상대Y}}
  * ATTRIBUTE: {{"type": "ATTRIBUTE", "attribute_tag": "태그명", "new_value": "새값"}}
  * TEXT_CONTENT: {{"type": "TEXT_CONTENT", "new_text": "내용"}}
  * TEXT_HEIGHT: {{"type": "TEXT_HEIGHT", "new_height": 높이}}
  * COLOR: {{"type": "COLOR", "new_color": ACI번호}}
  * ROTATE: {{"type": "ROTATE", "angle": 각도(도), "base_x": X, "base_y": Y}}
  * SCALE: {{"type": "SCALE", "scale_x": 배율, "base_x": X, "base_y": Y}}
  * DELETE | LINETYPE | LINEWEIGHT | GEOMETRY

[출력 JSON 스키마]
{{
  "analysis": "객체별 분석 요약 (한국어)",
  "fixes": [
    {{
      "handle":   "원본 handle",
      "type":     "객체 타입",
      "reason":   "수정 이유",
      "action":   "수정 종류 (LAYER, MOVE 등)",
      "auto_fix": {{ "type": "MOVE", "delta_x": 100, "delta_y": 0 }}
    }}
  ],
  "message": "사용자 요약 메시지"
}}"""

        user_instr = (context.get("user_request") or "").strip()
        user_block = (
            f"[사용자가 요청한 작업(반드시 반영)]\n{user_instr}\n\n"
            if user_instr
            else ""
        )
        user_prompt = f"""{user_block}[검토 대상 객체 ({len(selected)}개)]:
{json.dumps(selected, ensure_ascii=False, indent=2)}

[주변 참고 컨텍스트]:
{json.dumps(surrounding[:10], ensure_ascii=False, indent=2) if surrounding else "없음"}

[소방(NFSC) 법규 및 스프링클러·소화전 설치 기준]:
{law_text}

대상 객체들이 법규에 비추어 수정이 필요한지 판단하고 수정 명령을 JSON으로 출력하세요."""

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
            result.setdefault("fixes", [])
            result.setdefault("analysis", "분석 완료")
            result.setdefault("message", f"선택 객체 {len(selected)}개 분석 완료. {len(result['fixes'])}개 수정 필요.")
            return result
        except Exception as e:
            logging.error("[FireActionAgent] LLM 분석 실패: %s", e)
            return {
                "analysis": "분석 중 오류 발생",
                "fixes": [],
                "message": f"수정 분석 중 오류가 발생했습니다: {e}"
            }
