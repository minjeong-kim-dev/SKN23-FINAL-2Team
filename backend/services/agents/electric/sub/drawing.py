"""
File    : backend/services/agents/electric/sub/drawing.py
Description : 승인된 수정안 → C# DrawingPatcher용 JSON (solver_drawing_node)
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class DrawingAgent:
    def generate_command(self, pending_fixes: Optional[List[Dict[str, Any]]]) -> str:
        actions: List[Dict[str, Any]] = []
        for fix in pending_fixes or []:
            action = (fix or {}).get("action") or ""
            handle = (fix or {}).get("handle") or ""
            if action == "MOVE":
                p = (fix or {}).get("proposed_fix") or {}
                actions.append(
                    {
                        "command_type": "MOVE_EQUIPMENT",
                        "parameters": {
                            "target_handle": handle,
                            "target_position": {
                                "x": p.get("x", 0),
                                "y": p.get("y", 0),
                                "z": p.get("z", 0),
                            },
                        },
                    }
                )
            elif action == "REMOVE_OR_TURN_OFF":
                actions.append(
                    {
                        "command_type": "REMOVE_EQUIPMENT",
                        "parameters": {"target_handle": handle},
                    }
                )
            else:
                logger.debug("DrawingAgent: unhandled action %s for handle %s", action, handle)

        return json.dumps({"actions": actions}, ensure_ascii=False)
