"""
File    : backend/services/agents/electric/sub/drawing.py
Author  : 김지우
Description : 최종 검증된 수정안(PendingFix)을 AutoCAD C# 플러그인이 
              즉시 실행할 수 있는 JSON 명령어셋으로 변환 (Translator)
"""

import json
import logging
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

class DrawingAgent:
    def __init__(self):
        pass

    def generate_command(self, validated_fixes: List[Dict[str, Any]]) -> str:
        """
        검증된 PendingFix 리스트를 받아 C# Action Command 형식으로 직렬화합니다.
        :param validated_fixes: Validator를 거쳐 'is_valid' 필드가 포함된 수정안 리스트
        """
        commands = []
        
        for fix in validated_fixes:
            # 1. 공통 정보 추출
            handle = fix.get("handle") or fix.get("equipment_id")
            action = fix.get("action")
            is_valid = fix.get("is_valid", True)  # 검증 정보가 없으면 기본적으로 True 간주
            proposed_fix = fix.get("proposed_fix", {})
            
            # 2. 안전장치: 검증에 실패한 수정안은 '경고 하이라이트'로 강제 전환
            if not is_valid:
                commands.append({
                    "command_type": "HIGHLIGHT_WARNING",
                    "parameters": {
                        "equipment_id": handle,
                        "message": f"[검증 실패] {fix.get('validation_error', '물리적 간섭 위험이 있습니다.')}",
                        "violation_type": fix.get("violation_type", "CLASH_DETECTION")
                    }
                })
                continue

            # 3. 검증 통과된 수정안 명령어 생성
            if action == "MOVE":
                commands.append({
                    "command_type": "MOVE_EQUIPMENT",
                    "parameters": {
                        "equipment_id": handle,
                        "target_position": proposed_fix, # {"x": ..., "y": ..., "z": ...}
                        "description": fix.get("description", "규정 준수를 위한 위치 이동")
                    }
                })
                
            elif action in ["REMOVE", "REMOVE_OR_TURN_OFF"]:
                commands.append({
                    "command_type": "REMOVE_EQUIPMENT",
                    "parameters": {
                        "equipment_id": handle,
                        "reason": fix.get("description", "용량 초과 또는 규정 위반으로 인한 제거")
                    }
                })
                
            elif action == "MANUAL_REVIEW":
                commands.append({
                    "command_type": "HIGHLIGHT_WARNING",
                    "parameters": {
                        "equipment_id": handle,
                        "message": fix.get("description", "엔지니어의 수동 검토가 필요한 항목입니다."),
                        "violation_type": fix.get("violation_type", "GENERAL_REVIEW")
                    }
                })
        
        # C# 클라이언트가 파싱하기 편하도록 표준 응답 규격 준수
        final_payload = {
            "action_count": len(commands),
            "actions": commands
        }
        
        return json.dumps(final_payload, ensure_ascii=False)