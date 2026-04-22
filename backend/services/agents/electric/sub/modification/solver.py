"""
File    : backend/services/agents/electric/sub/modification/solver.py
Author  : 김지우
Description : LLM이 결정한 수정 방향을 C# AutoCAD 플러그인이 실행할 수 있는 JSON Command로 변환
"""
import logging
from typing import List, Dict, Any
from backend.services.agents.electric.schemas import ActionCommand, ElectricRevisionAction

logger = logging.getLogger(__name__)

class SolverAgent:
    def generate_cad_commands(self, proposed_actions: List[ActionCommand]) -> List[Dict[str, Any]]:
        """
        LLM이 생성한 ActionCommand 객체 리스트를 C# DrawingPatcher.cs가 
        읽을 수 있는 JSON 명령어 배열로 포맷팅합니다.
        """
        cad_commands = []
        for action in proposed_actions:
            cmd = {
                "Action": action.command_type.value,
                "TargetHandle": action.target_handle,
                "Parameters": action.parameters
            }
            cad_commands.append(cmd)
            logger.info(f"Generated CAD Command: {cmd}")
            
        return cad_commands