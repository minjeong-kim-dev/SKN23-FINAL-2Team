"""
File    : backend/api/routers/websocket.py
Author  : 김지우
Description : 4대 도메인(전기, 배관, 건축, 소방) 통합 Dispatcher 및 실시간 연동

- EXTRACT_DATA: "cad" 그룹(AutoCAD 플러그인)으로 중계 — SocketMessageHandler.EXTRACT_DATA 와 쌍.
- USER_CHAT: cad_service / agent_service 와 연동(세션·도면 캐시).
- C# /cad Interop(REST) + 본 WebSocket이 CAD 데이터·승인 흐름의 두 축.

Modification History :
    - 2026-04-17 (김지우) : 4개 도메인 Translator(DrawingAgent/ActionAgent) 통합 매핑 및 연동
"""

import json
import logging
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from backend.core.socket_manager import manager
from backend.services.agent_service import AgentService
from backend.services.cad_service import cad_service
from backend.services.agents.common.ws_message import make_ws_message
from backend.services.agents.elec.sub.action import DrawCommandParser

_draw_command_parser = DrawCommandParser()

# --- [1] 도메인별 명령어 변환기 임포트 ---
from backend.services.agents.elec.sub.action import ActionAgent as ElecActionAgent
from backend.services.agents.pipe.sub.action import ActionAgent as PipeActionAgent
from backend.services.agents.arch.sub.action import ActionAgent as ArchActionAgent
from backend.services.agents.fire.sub.action import ActionAgent as FireActionAgent

router = APIRouter()
agent_service = AgentService()

# --- [2] 도메인별 Translator 매핑 딕셔너리 ---
TRANSLATORS = {
    "elec": ElecActionAgent,
    "pipe": PipeActionAgent,
    "arch": ArchActionAgent,
    "fire": FireActionAgent
}

@router.websocket("/ws/{client_type}")
async def websocket_endpoint(websocket: WebSocket, client_type: str):
    await manager.connect(websocket, client_type)
    
    try:
        while True:
            data = await websocket.receive_json()
            action = data.get("action", "")
            domain = data.get("domain", "pipe")
            session_id = data.get("session_id")

            # 1. React → C# 도면 재추출 요청 릴레이
            if action == "EXTRACT_DATA":
                await manager.send_to_group(data, "cad")

            # 2. 일반 채팅 메시지 처리
            elif action == "USER_CHAT":
                payload = data.get("payload", {})
                user_text = payload.get("text", "")
                domain = payload.get("domain") or data.get("domain") or "pipe"
                chat_session_id = payload.get("session_id") or session_id
                active_object_ids = payload.get("active_object_ids") or []
                cad_session_id = (payload.get("cad_session_id") or "").strip() or None

                print(
                    f"💬 [Chat] {user_text} (선택 객체: {len(active_object_ids)}개, "
                    f"cad_session={cad_session_id or '-'})"
                )

                # 처리 시작 알림 → UI isAnalyzing = true
                await websocket.send_json(make_ws_message("ANALYSIS_STARTED"))

                ai_response = await agent_service.chat(
                    domain, chat_session_id, user_text,
                    active_object_ids=active_object_ids,
                    cad_session_id=cad_session_id,
                )

                # CRIT-3: 반환값이 str이 아닌 경우(None·dict 등) 방어 처리
                if not isinstance(ai_response, str):
                    ai_response = str(ai_response) if ai_response else "응답을 생성하지 못했습니다."

                # 요청한 소켓에만 응답 — payload 신규 포맷 + message 레거시 키 병행
                await websocket.send_json(
                    make_ws_message("CHAT_RESPONSE", {"message": ai_response})
                    | {"message": ai_response}
                )

                # ── 신규 객체 생성 명령 감지 (MOVE가 아닌 CREATE) ──────────────────
                # 사용자 텍스트에서 "추가·그려·생성" 등 키워드가 있으면 DrawCommandParser로
                # auto_fix dict를 계산하고 CAD_ACTION으로 C# DrawingPatcher에 직접 전달한다.
                try:
                    drawing_data = {}
                    if cad_session_id:
                        drawing_data = await cad_service.get_drawing_data(cad_session_id) or {}
                    raw_entities = (
                        drawing_data.get("entities")
                        or drawing_data.get("elements")
                        or []
                    )
                    entity_by_handle: dict = {
                        str(e.get("handle")): e
                        for e in raw_entities
                        if isinstance(e, dict) and e.get("handle")
                    }
                    auto_fix = await _draw_command_parser.parse(
                        user_text, active_object_ids, entity_by_handle
                    )
                    if auto_fix:
                        await manager.send_to_group(
                            {"action": "CAD_ACTION", "payload": {"auto_fix": auto_fix}},
                            "cad",
                        )
                        logging.info(
                            "[WebSocket] CAD_ACTION 전송: type=%s layer=%s",
                            auto_fix.get("type"), auto_fix.get("new_layer"),
                        )
                except Exception as _draw_err:
                    logging.debug("[WebSocket] DrawCommandParser 오류(무시): %s", _draw_err)

            # 3. Ping/Pong keepalive
            elif action == "PING":
                await websocket.send_json(make_ws_message("PONG"))

            # 4. UI ↔ CAD 릴레이 (기존 로직)
            elif client_type == "ui" and action in (
                "APPROVE_FIX", "REJECT_FIX", "ZOOM_TO_ENTITY", "CAD_ACTION"
            ):
                await manager.send_to_group(data, "cad")

            elif client_type == "cad" and action in (
                "CAD_DATA_EXTRACTED", "HEARTBEAT", "FIX_RESULT", "CREATE_RESULT"
            ):
                await manager.send_to_group(data, "ui")

    except WebSocketDisconnect:
        manager.disconnect(websocket, client_type)
    except Exception as e:
        print(f"WebSocket Error: {e}")
        manager.disconnect(websocket, client_type)
        try:
            await websocket.close(code=1001)
        except Exception:
            pass