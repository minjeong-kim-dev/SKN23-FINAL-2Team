"""
File    : backend/api/routers/cad_interop.py
Author  : 김지우
Create  : 2026-04-11
Description : C# AutoCAD 플러그인과 직접 통신하는 REST API 라우터

Modification History :
    - 2026-04-06 (김지우) : C# 연동 초기 구조 생성
    - 2026-04-13 (양창일) : session 기반 CAD 데이터 상태 반영 로직 추가 및 FT-01 저장 로직 통합
    - 2026-04-13 (김민정) : KPI 지표 계산 및 Langfuse/대시보드 전송 로직 추가
"""

import json
import os
from datetime import datetime
from typing import Dict, Any

import time
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.core.database import get_db
from backend.core.socket_manager import manager
from backend.services.evaluation.kpi_scorer import CADAgentScorer
from backend.services.evaluation.schemas import Violation, RetrievedChunk, MarkupResult
from backend.services.payload_service import normalize_drawing_data
from backend.services.state_service import (
    apply_cad_drawing_data,
    load_agent_state,
    save_agent_state,
)

# FT-01 데이터셋 저장 경로
FT01_SAVE_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..", "ft01_dataset")

# KPI 공식 스코어러 인스턴스
scorer = CADAgentScorer()

router = APIRouter()


@router.post("/analyze")
async def receive_cad_data(
    request_data: dict[str, Any],
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    action = request_data.get("action")
    payload = request_data.get("payload")
    session_id = str(request_data.get("session_id") or (payload.get("session_id") if payload else "") or "")
    domain = request_data.get("domain")

    if not domain:
        # 도메인이 없으면 분석을 진행하지 않고 에러를 반환
        raise HTTPException(status_code=400, detail="도메인 선택 정보가 누락되었습니다.")

    if action != "CAD_DATA_EXTRACTED" or not payload:
        raise HTTPException(status_code=400, detail="Invalid CAD payload.")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required.")

    # 1. 데이터 정규화 및 DB 상태 업데이트
    drawing_data = normalize_drawing_data({"cad_data": payload})
    entity_count = drawing_data.get("entity_count", 0)

    state = load_agent_state(db, session_id)
    state = apply_cad_drawing_data(state, drawing_data)
    save_agent_state(db, session_id, state)

    # 2. UI에 분석 시작 알림 전송
    await manager.send_to_group(
        {
            "action": "ANALYSIS_STARTED",
            "session_id": session_id,
            "message": f"Started CAD analysis for {entity_count} entities.",
        },
        "ui",
    )

    # 3. 백그라운드 작업 등록 (파일 저장 + AI 분석 시뮬레이션)
    background_tasks.add_task(process_cad_analysis, session_id, payload, domain)

    return {
        "status": "success",
        "session_id": session_id,
        "message": "CAD data received and stored in session state.",
    }


async def process_cad_analysis(session_id: str, cad_data: Dict[str, Any], domain: str):
    """
    백그라운드 분석 로직:
    - FT-01: 수신한 CAD JSON을 파일로 저장
    - 분석 결과 생성 및 CAD/UI 릴레이
    - KPI지표 계산 및 Langfuse/대시보드 전송
    """
    start_time = time.time()
    errors = []
    try:
        # --- FT-01: 도면 JSON 파일 저장 로직 ---
        os.makedirs(FT01_SAVE_DIR, exist_ok=True)
        entity_count = cad_data.get("entity_count", 0)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"cad_{session_id}_{timestamp}.json"
        save_path = os.path.join(FT01_SAVE_DIR, filename)
        
        with open(save_path, "w", encoding="utf-8") as f:
            json.dump(cad_data, f, ensure_ascii=False)

        # --- AI 분석 결과 생성 (Mock) ---
        # 실제 분석 로직 이 호출되는 시점에 sLLM 지연시간 등을 측정가능
        entities = cad_data.get("entities", [])
        first_handle = ""
        if entities:
            first_handle = str(entities[0].get("handle", entities[0].get("object_id", "")))

        mock_result = {
            "annotated_entities": [
                {
                    "handle": first_handle,
                    "violation": {
                        "id": "V001",
                        "description": f"Review item detected from {filename}",
                        "citation": "NFSC 103", # 임시
                        "x": 1000.0,
                        "y": 1000.0
                    },
                }
            ]
        }

        # --- 결과 전송 (CAD & UI) ---
        await manager.send_to_group(
            {
                "action": "REVIEW_RESULT",
                "session_id": session_id,
                "payload": mock_result,
            },
            "cad",
        )

        await manager.send_to_group(
            {
                "action": "REVIEW_RESULT_UI",
                "session_id": session_id,
                "payload": mock_result,
            },
            "ui",
        )

        # --- KPI 지표 계산 및 전송 ---
        # 1. Prediction 객체 생성
        predictions = []
        for item in mock_result["annotated_entities"]:
            v = item["violation"]
            predictions.append(Violation(
                id=v["id"],
                description=v["description"],
                citation=v.get("citation", ""),
                x=v.get("x", 0.0),
                y=v.get("y", 0.0)
            ))

        # 2. Scorer 호출 (Langfuse에 자동 기록됨)
        eval_result = scorer.evaluate(
            trace_id=session_id,
            domain = domain,
            predictions=predictions,
            ground_truths=[],    # 실시간 분석에서는 정답지가 없을 수 있음
            retrieved_chunks=[],
            used_chunk_ids=[],
            markup_results=[],
            start_time=start_time,
            end_time=time.time(),
            sllm_durations_ms=[],
            errors=errors,
            total_steps=1,
            total_cad_objects=entity_count,
            parsed_cad_objects=len(entities)
        )

        # 3. UI 대시보드 전송
        await manager.send_to_group(
            {
                "action": "METRICS_REPORT",
                "session_id": session_id,
                "payload": {
                    "f1_score": eval_result.f1_score,
                    "response_time_sec": eval_result.response_time_sec,
                    "parsing_success_rate": eval_result.parsing_success_rate,
                    "agent_error_rate": eval_result.agent_error_rate,
                },
            },
            "ui",
        )

    except Exception as exc:
        errors.append({"step": "analysis", "error": str(exc)})
        await manager.send_to_group(
            {
                "action": "ERROR",
                "session_id": session_id,
                "message": f"CAD analysis failed: {str(exc)}",
            },
            "ui",
        )
