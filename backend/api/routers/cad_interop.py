"""
File    : backend/api/routers/cad_interop.py
Author  : 김지우
Create  : 2026-04-11
Description : C# AutoCAD 플러그인과 직접 통신하는 REST API 라우터 (데이터 수신 및 저장 전용)

Modification History :
    - 2026-04-06 (김지우) : C# 연동 초기 구조 생성
    - 2026-04-13 (양창일) : session 기반 CAD 데이터 처리 로직 추가 및 FT-01 로직 통합
    - 2026-04-15 (양창일) : TEXT 메모리 구조에 맞게 CAD 데이터 영속 저장 전제를 제거
    - 2026-04-15 (김다빈) : CAD_DATA_READY WebSocket 추가
    - 2026-04-16 (김지우) : C# AutoCAD 플러그인과 통신하여 데이터를 받고 하이브리드 저장소 캐싱
    - 2026-04-17 (김지우) : AI 분석 로직 제거 (UI의 WebSocket 트리거 방식으로 흐름 일원화)
    - 2026-04-18 (김지우) : active_object_ids 추출 및 WebSocket 페이로드에 포함
    - 2026-04-20 (김지우) : 매핑 디버그 API 추가 (GET /debug/mapping/{session_id})
"""

import json
import logging
from typing import Any

from pydantic import BaseModel, Field
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text as sa_text

from backend.core.database import get_db
from backend.core.socket_manager import manager
from backend.services.payload_service import (
    CONTEXT_MODE_FULL,
    CONTEXT_MODE_FULL_WITH_FOCUS,
    normalize_drawing_data,
)
from backend.services.cad_service import cad_service

router = APIRouter()


class SelectionBroadcastIn(BaseModel):
    """CAD에서 선택이 바뀔 때마다 UI의 activeObjectIds를 동기화."""

    active_object_ids: list[str] = Field(default_factory=list)


@router.post("/selection")
async def broadcast_cad_selection(body: SelectionBroadcastIn):
    """C# ImpliedSelectionChanged → React `CAD_SELECTION_CHANGED` (선택 해제 시 빈 배열)."""
    await manager.send_to_group(
        {
            "action": "CAD_SELECTION_CHANGED",
            "payload": {"active_object_ids": body.active_object_ids},
        },
        "ui",
    )
    return {"status": "success", "count": len(body.active_object_ids)}


async def _resolve_org_device(
    db: AsyncSession, machine_id: str
) -> tuple[str, str]:
    """machine_id로 devices → licenses → organizations 조인하여 org_id, device_id 반환."""
    result = await db.execute(
        sa_text(
            "SELECT CAST(d.id AS text) AS device_id, "
            "       CAST(l.org_id AS text) AS org_id "
            "FROM devices d "
            "JOIN licenses l ON l.id = d.license_id "
            "WHERE d.machine_id = :mid AND d.is_active = true "
            "ORDER BY d.last_seen DESC NULLS LAST "
            "LIMIT 1"
        ),
        {"mid": machine_id},
    )
    row = result.mappings().first()
    if row:
        return str(row["org_id"]), str(row["device_id"])
    return "", ""

@router.post("/analyze")
async def analyze_cad(
    payload: dict,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """
    C# 플러그인으로부터 도면 데이터를 수신하는 메인 엔드포인트.
    수신된 데이터는 Redis에 캐싱되고 S3에 저장되며, UI에 완료 알림을 보냅니다.
    """
    action = payload.get("action")
    raw_payload = payload.get("payload") or {}
    cad_data = raw_payload.get("drawing_data") or raw_payload
    focus_raw = raw_payload.get("focus_drawing_data")
    active_object_ids = raw_payload.get("active_object_ids", [])
    session_id = payload.get("session_id")

    # 1. 유효성 검사
    if action != "CAD_DATA_EXTRACTED" or not cad_data:
        logging.warning(f"[CAD Interop] 잘못된 요청 수신: session_id={session_id}")
        raise HTTPException(status_code=400, detail="Invalid CAD payload.")

    try:
        # 2. 데이터 정규화 (MTEXT 정리, 좌표 데이터 구조화 등)
        drawing_data = normalize_drawing_data({"cad_data": cad_data})
        entity_count = drawing_data.get("entity_count", 0)

        # 전체 도면 + 선택 구간 스냅샷 동시 전송 시: LLM이 전체 맥락과 관심 영역을 비교·검토
        if focus_raw:
            focus_norm = normalize_drawing_data({"cad_data": focus_raw})
            drawing_data["focus_extraction"] = focus_norm
            drawing_data["context_mode"] = CONTEXT_MODE_FULL_WITH_FOCUS
            fe_cnt = focus_norm.get("entity_count", 0)
            logging.info(
                f"[CAD Interop] full_with_focus: 전체 엔티티={entity_count}, "
                f"focus 엔티티={fe_cnt}, active_handles={len(active_object_ids)}"
            )
        else:
            drawing_data["context_mode"] = CONTEXT_MODE_FULL

        # 3. Redis 캐시는 즉시 저장 (agent/start가 drawing_data를 즉시 읽을 수 있도록)
        org_id    = raw_payload.get("org_id", "")
        device_id = raw_payload.get("device_id", "")
        machine_id = raw_payload.get("machine_id", "")

        # org_id/device_id가 비어있으면 machine_id로 DB에서 직접 조회
        if (not org_id or not device_id) and machine_id:
            logging.info(f"[CAD Interop] org_id/device_id 누락 — machine_id='{machine_id}'로 DB 조회")
            org_id, device_id = await _resolve_org_device(db, machine_id)

        logging.info(f"[CAD Interop] org_id='{org_id}', device_id='{device_id}' (machine_id='{machine_id}')")

        # S3 경로를 미리 계산해서 핫캐시와 함께 포인터도 저장
        s3_path = (
            f"{org_id}/{device_id}/cad/raw/{session_id}.json"
            if org_id and device_id
            else f"raw/{session_id}.json"
        )
        await cad_service.cache_drawing(session_id, drawing_data, s3_path=s3_path)
        # S3 실제 업로드는 백그라운드
        background_tasks.add_task(
            cad_service.save_to_s3, session_id, drawing_data, org_id, device_id
        )

        # 4. React UI에 도면 수신 완료 알림 전송 (WebSocket)
        # UI는 이 신호를 받고 '분석 시작' 버튼을 활성화하거나 사용자에게 알립니다.
        ws_payload: dict = {
            "active_object_ids": active_object_ids,
            "context_mode": drawing_data.get("context_mode", CONTEXT_MODE_FULL),
        }
        fe = drawing_data.get("focus_extraction")
        if isinstance(fe, dict):
            ws_payload["focus_entity_count"] = fe.get("entity_count", 0)

        await manager.send_to_group(
            {
                "action": "CAD_DATA_READY",
                "session_id": session_id,
                "entity_count": entity_count,
                "payload": ws_payload,
            },
            "ui",
        )

        logging.info(f"[CAD Interop] 데이터 처리 성공: session_id={session_id}, entities={entity_count}")

        return {
            "status": "success",
            "session_id": session_id,
            "message": "CAD data received and storage process started."
        }

    except Exception as e:
        logging.error(f"[CAD Interop] 데이터 처리 중 오류 발생: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error during data processing.")


# ── 매핑 디버그 API ─────────────────────────────────────────────────────────────

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text as sa_text
from backend.core.database import get_db
from fastapi import Depends, Query


@router.get("/debug/standard-terms")
async def debug_standard_terms(
    domain: str = Query(default="piping", description="도메인 (piping/elec/arch/fire)"),
    db: AsyncSession = Depends(get_db),
):
    """
    standard_terms 테이블의 등록된 표준 용어를 조회합니다.
    매핑 파이프라인이 사용하는 SSOT(단일 진실 공급원) 확인용.
    """
    result = await db.execute(
        sa_text("""
            SELECT id, domain_type, category, standard_name, aliases,
                   unit_type, legal_reference, is_active
            FROM standard_terms
            WHERE domain_type = :domain AND is_active = true
            ORDER BY category, standard_name
        """),
        {"domain": domain},
    )
    rows = result.mappings().all()
    return {
        "domain": domain,
        "total": len(rows),
        "terms": [
            {
                "id": str(r["id"]),
                "category": r["category"],
                "standard_name": r["standard_name"],
                "aliases": r["aliases"],
                "unit_type": r["unit_type"],
                "legal_reference": r["legal_reference"],
            }
            for r in rows
        ],
    }


@router.get("/debug/mapping-rules")
async def debug_mapping_rules(
    domain: str = Query(default="piping"),
    org_id: str = Query(default="", description="조직 ID (비어있으면 전체 조회)"),
    db: AsyncSession = Depends(get_db),
):
    """
    mapping_rules + standard_terms JOIN 조회.
    MappingAgent가 사용하는 DB 매핑 규칙의 실제 상태를 확인합니다.
    """
    if org_id:
        result = await db.execute(
            sa_text("""
                SELECT mr.id, mr.org_id, mr.domain_type, mr.rule_type,
                       mr.source_key, mr.style_config, mr.is_active,
                       st.standard_name, st.category, st.aliases
                FROM mapping_rules mr
                JOIN standard_terms st ON mr.standard_term_id = st.id
                WHERE mr.domain_type = :domain AND mr.org_id = :org_id AND mr.is_active = true
                ORDER BY mr.rule_type, mr.source_key
            """),
            {"domain": domain, "org_id": org_id},
        )
    else:
        result = await db.execute(
            sa_text("""
                SELECT mr.id, mr.org_id, mr.domain_type, mr.rule_type,
                       mr.source_key, mr.style_config, mr.is_active,
                       st.standard_name, st.category, st.aliases
                FROM mapping_rules mr
                JOIN standard_terms st ON mr.standard_term_id = st.id
                WHERE mr.domain_type = :domain AND mr.is_active = true
                ORDER BY mr.org_id, mr.rule_type, mr.source_key
            """),
            {"domain": domain},
        )
    rows = result.mappings().all()

    by_type: dict[str, int] = {}
    for r in rows:
        rt = r["rule_type"] or "PREFIX"
        by_type[rt] = by_type.get(rt, 0) + 1

    return {
        "domain": domain,
        "org_id": org_id or "(전체)",
        "total": len(rows),
        "by_rule_type": by_type,
        "rules": [
            {
                "id": str(r["id"]),
                "org_id": str(r["org_id"]),
                "rule_type": r["rule_type"],
                "source_key": r["source_key"],
                "standard_name": r["standard_name"],
                "category": r["category"],
                "style_config": r["style_config"],
            }
            for r in rows
        ],
    }


@router.get("/debug/mapping-test")
async def debug_mapping_test(
    org_id: str = Query(default="", description="조직 ID"),
    db: AsyncSession = Depends(get_db),
):
    """
    현재 org_id의 매핑 룰을 로드하여 MappingAgent 내부 상태를 확인합니다.
    실제 에이전트가 사용하는 것과 동일한 경로로 룰을 로드합니다.
    """
    from backend.services.agents.piping.sub.mapping import MappingAgent

    mapper = MappingAgent(org_id=org_id or None, db=db)

    db_rules = [
        {
            "source_key": r.source_key,
            "standard_name": r.standard_name,
            "rule_type": r.rule_type,
            "style_config": r.style_config,
        }
        for r in mapper._db_rules
    ]

    return {
        "org_id": org_id or "(없음)",
        "db_rules_loaded": len(mapper._db_rules),
        "db_rules": db_rules,
        "prefix_map_keys": list(mapper._prefix_map.keys()),
        "exact_map_keys": list(mapper._exact_map.keys()),
        "entity_type_map_keys": list(mapper._entity_type_map.keys()),
        "final_term_map": mapper.term_map,
        "final_entity_type_map": mapper.entity_type_map,
    }


@router.get("/debug/drawing-stats/{session_id}")
async def debug_drawing_stats(session_id: str):
    """
    캐시된 도면 데이터의 엔티티 통계를 조회합니다 (Redis 또는 메모리 폴백).
    """
    drawing = await cad_service.get_drawing_data(session_id)
    if not drawing:
        raise HTTPException(
            status_code=404,
            detail=f"세션 '{session_id}'의 도면 데이터가 캐시에 없습니다.",
        )
    entities = drawing.get("entities") or drawing.get("elements") or []

    type_counts: dict[str, int] = {}
    layer_counts: dict[str, int] = {}
    for ent in entities:
        t = ent.get("type", "UNKNOWN")
        lyr = ent.get("layer", "UNKNOWN")
        type_counts[t] = type_counts.get(t, 0) + 1
        layer_counts[lyr] = layer_counts.get(lyr, 0) + 1

    # 블록명 수집
    block_names: dict[str, int] = {}
    for ent in entities:
        bn = ent.get("block_name") or ent.get("name", "")
        if ent.get("type") in ("INSERT", "BLOCK") and bn:
            block_names[bn] = block_names.get(bn, 0) + 1

    return {
        "session_id": session_id,
        "total_entities": len(entities),
        "by_type": dict(sorted(type_counts.items(), key=lambda x: -x[1])),
        "by_layer": dict(sorted(layer_counts.items(), key=lambda x: -x[1])),
        "block_names": dict(sorted(block_names.items(), key=lambda x: -x[1])),
        "layers_list": sorted(layer_counts.keys()),
        "sample_entities": entities[:5],
    }