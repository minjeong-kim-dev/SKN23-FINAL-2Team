"""
File    : backend/services/agents/piping/sub/action.py
Author  : 송주엽
Create  : 2026-04-09
Description : 선택된 객체를 전체 도면·법규와 비교 분석해 수정 명령을 생성합니다.

Modification History :
    - 2026-04-09 (송주엽) : 제어용 JSON 명령 직렬화(Action) 로직 초안 작성
    - 2026-04-14 (송주엽) : RevisionAction enum 값과 매핑 일치, 누락 액션 처리 추가
    - 2026-04-20 (김지우) : LLM 기반 선택 객체 분석 및 handle 포함 수정 명령 생성으로 재구현
"""

import json
import logging
from backend.services.llm_service import generate_answer


class ActionAgent:
    async def analyze_and_fix(self, context: dict, domain: str = "pipe") -> dict:
        """
        선택된 객체(active_object_ids)를 전체 도면 + 법규와 비교해 수정 명령을 생성합니다.

        context 필수 키:
            active_object_ids : 선택된 handle 목록 (없으면 전체 도면 대상)
            drawing_data      : 전체 도면 dict (entities 포함)
            retrieved_laws    : 법규 검색 결과 리스트
        """
        active_ids = set(context.get("active_object_ids") or [])

        drawing_data = context.get("drawing_data") or {}
        if not drawing_data:
            raw = context.get("raw_layout_data") or "{}"
            try:
                drawing_data = json.loads(raw) if isinstance(raw, str) else raw
            except Exception:
                drawing_data = {}

        all_entities = (
            drawing_data.get("entities")
            or drawing_data.get("elements")
            or []
        )

        if active_ids:
            selected    = [e for e in all_entities if e.get("handle") in active_ids]
            surrounding = [e for e in all_entities if e.get("handle") not in active_ids]
        else:
            selected    = all_entities
            surrounding = []

        if not selected:
            return {
                "analysis": "선택된 객체가 없습니다.",
                "fixes": [],
                "message": "수정할 객체를 AutoCAD에서 선택한 후 다시 시도하세요."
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
[선택된 객체]를 [주변 도면]과 [법규 기준]에 비추어 분석하고,
수정이 필요한 항목에 대해 구체적인 수정 명령을 생성하세요.

규칙:
- handle 값은 반드시 입력받은 객체의 handle 을 그대로 사용하세요. 절대 만들지 마세요.
- 수정이 불필요한 객체는 fixes 에 포함하지 마세요.
- auto_fix.type 은 DrawingPatcher 지원 타입만 사용하세요:
  MOVE | DELETE | LAYER | ATTRIBUTE | TEXT_CONTENT | TEXT_HEIGHT |
  COLOR | LINETYPE | LINEWEIGHT | ROTATE | SCALE | GEOMETRY

[출력 JSON 스키마]
{{
  "analysis": "선택 객체 분석 요약 (한국어)",
  "fixes": [
    {{
      "handle":   "원본 handle 그대로",
      "type":     "entity 타입 (LINE/BLOCK/MTEXT 등)",
      "layer":    "현재 레이어",
      "reason":   "수정 이유",
      "action":   "LAYER|MOVE|DELETE|...",
      "auto_fix": {{
        "type":      "LAYER",
        "new_layer": "P-PIPE"
      }}
    }}
  ],
  "message": "사용자에게 보여줄 요약 메시지"
}}"""

        user_prompt = f"""[선택된 객체 ({len(selected)}개)]:
{json.dumps(selected, ensure_ascii=False, indent=2)}

[주변 도면 컨텍스트 (참고용, 최대 15개)]:
{json.dumps(surrounding[:15], ensure_ascii=False, indent=2)}

[{domain_hint}]:
{law_text}

선택된 객체들이 법규 및 주변 도면과 비교해 수정이 필요한지 판단하고 수정 명령을 JSON으로 출력하세요."""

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
            logging.error("[ActionAgent] LLM 분석 실패: %s", e)
            return {
                "analysis": "분석 중 오류 발생",
                "fixes": [],
                "message": f"수정 분석 중 오류가 발생했습니다: {e}"
            }
