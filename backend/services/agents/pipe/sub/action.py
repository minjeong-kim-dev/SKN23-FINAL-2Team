"""
File    : backend/services/agents/piping/sub/action.py
Author  : 송주엽
Create  : 2026-04-09
Description : 선택된 객체를 전체 도면·법규와 비교 분석해 수정 명령을 생성합니다.

Modification History :
    - 2026-04-09 (송주엽) : 제어용 JSON 명령 직렬화(Action) 로직 초안 작성
    - 2026-04-14 (송주엽) : RevisionAction enum 값과 매핑 일치, 누락 액션 처리 추가
    - 2026-04-20 (김지우) : LLM 기반 선택 객체 분석 및 handle 포함 수정 명령 생성으로 재구현
    - 2026-04-27 (김지우) : DrawCommandParser 추가 — 채팅 명령으로 직접 수정/생성 (CAD_ACTION Fast Path)
"""

import json
import logging
from backend.services.llm_service import generate_answer


from backend.services.agents.pipe.sub.review.parser import ParserAgent

# ── DrawCommandParser / 관련 상수·유틸은 elec 패키지에서 재활용 ──────────────
# elec와 pipe 모두 동일한 DrawCommandParser 로직을 사용한다.
# 코드 중복을 피하기 위해 elec 모듈에서 직접 import 한다.
from backend.services.agents.elec.sub.action import (
    DrawCommandParser,
    _DRAW_KEYWORDS,
    _MODIFY_KEYWORDS,
    _COMMAND_PARSE_SYSTEM,
    _DIRECTION_VECTOR,
    _build_modify_auto_fix,
    _safe_float,
)

__all__ = [
    "ActionAgent",
    "DrawCommandParser",
]

class ActionAgent:
    def __init__(self):
        self.parser = ParserAgent()

    async def analyze_and_fix(self, context: dict, domain: str = "pipe") -> dict:
        """
        선택된 객체(active_object_ids) 또는 포커스 영역을 정규화하여 분석하고 수정 명령을 생성합니다.
        """
        active_ids = set(context.get("active_object_ids") or [])
        raw_layout = context.get("raw_layout_data") or "{}"
        # mapping_table이 None/{} 인 경우(action Fast Path) → parser가 raw entities 그대로 사용
        mapping_table = context.get("mapping_table") or None

        # 1. 도면 데이터 정규화 (ComplianceAgent와 일관성 확보)
        parsed_result = self.parser.parse(raw_layout, mapping_table=mapping_table)
        all_elements = parsed_result.get("elements") or []

        # 2. 분석 대상 필터링
        # context_mode가 focus이거나 active_object_ids가 있는 경우 해당 요소들만 분석
        drawing_data = context.get("drawing_data") or {}
        is_focus_mode = drawing_data.get("context_mode") == "full_with_focus"

        if active_ids:
            # handle(CAD 원본) 또는 id(TAG_NAME 우선 → handle 폴백) 둘 다 매칭
            selected    = [e for e in all_elements
                           if e.get("handle") in active_ids or e.get("id") in active_ids]
            selected_keys = {e.get("handle") for e in selected} | {e.get("id") for e in selected}
            surrounding = [e for e in all_elements
                           if e.get("handle") not in selected_keys and e.get("id") not in selected_keys]
        elif is_focus_mode:
            # 포커스 영역 전체 대상
            selected    = all_elements
            surrounding = [] # 포커스 모드에서는 영역 밖 컨텍스트 생략 (노이즈 방지)
        else:
            # 전체 도면
            selected    = all_elements
            surrounding = []

        if not selected:
            logging.info("[ActionAgent] 분석 대상 없음 (active_ids=%s, count=%d)", active_ids, len(all_elements))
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

        domain_hint = {
            "pipe": "배관 시방서 및 KS 배관 설계 기준",
            "fire": "소방(NFSC) 법규 및 스프링클러·소화전 설치 기준",
            "arch": "건축법 시행령 방화구획·복도·계단 기준",
            "elec": "전기설비기술기준(KEC) 및 내선규정",
        }.get(domain, "관련 법규 기준")

        system_prompt = f"""당신은 {domain_hint} 전문 CAD 도면 수정 엔지니어입니다.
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
  * COLOR: {{"type": "COLOR", "new_color": ACI번호}} — AutoCAD ACI 색상 번호(예: 1=빨강, 2=노랑, 3=초록). 사용자가 '빨간색' 등만 말해도 이 번호로 변환.
  * ROTATE: {{"type": "ROTATE", "angle": 각도(도), "base_x": X, "base_y": Y}}
  * SCALE: {{"type": "SCALE", "scale_x": 배율, "base_x": X, "base_y": Y}}
  * DELETE | LINETYPE | LINEWEIGHT | GEOMETRY
  * BLOCK_REPLACE: {{"type": "BLOCK_REPLACE", "new_block_name": "도면에 로드된 블록명"}}  (심볼·독립블록 규격 상향)
  * DYNAMIC_BLOCK_PARAM: {{"type": "DYNAMIC_BLOCK_PARAM", "param_name": "AutoCAD동적조회명", "param_value": "값"}}  (C#이 BlockReference의 DynamicBlockReferenceProperty에 직접 반영. 대상이 동적 블록·해당 파라미터가 있을 때)

[수정 강도 — auto_fix.type 기준(생략 시 백엔드가 type으로 추론)]
  - **속성만(기하 유지)**: LAYER, COLOR, TEXT_*, LINE*, ATTRIBUTE
  - **이동/회전/블록(원본 entity에 직접, 승인 시 확인)**: **MOVE**, **ROTATE**, **BLOCK_REPLACE**
  - **동적 블록**: DYNAMIC_BLOCK_PARAM
  - **원본 유지+제안(AI_PROPOSAL)**: GEOMETRY(좌표 직접), DELETE, **SCALE** 등 — 복잡/위험 기하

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

[{domain_hint}]:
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
                if isinstance(result, str) and result.strip():
                    result = json.loads(result)
                else:
                    result = {}
            result.setdefault("fixes", [])
            result.setdefault("analysis", "분석 완료")
            result.setdefault("message", f"선택 객체 {len(selected)}개 분석 완료. {len(result['fixes'])}개 수정 필요.")
            return result
        except Exception as e:
            logging.error("[ActionAgent] LLM 분석 실패: %s", e)
            return {
                "analysis": "분석 중 오류 발생",
                "fixes": [],
                "message": f"수정 분석 중 오류가 발생했습니다: {e}"
            }
