"""
File    : backend/services/agents/electric/state_manager.py
Author  : 김지우
Date    : 2026-04-21
Description : 비동기 Redis 기반 전기 에이전트 상태 관리 및 S3 KMS 연동 오케스트레이터

Modified: 
    - 2026-04-21 (김지우) : 
        - S3Manager를 이용한 아키텍처 규칙 적용
        - KMS를 이용한 보안 저장
        - 테넌트 격리를 위한 org_id와 device_id 포함
"""

import json
import logging
from typing import Any, Dict
from redis.asyncio import Redis  # 비동기 Redis 클라이언트
from pydantic import ValidationError

from backend.core.config import settings
from backend.services.agents.electric.schemas import ElectricAgentState, WorkflowPhase
from backend.utils.s3_manager import S3Manager  # 새로 만든 S3 관리자 임포트

logger = logging.getLogger(__name__)

class RedisStateManager:
    def __init__(self):
        # config.py의 Redis 설정 활용
        self.redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)
        self.ttl_seconds = 259200  # 3일 (S3 cad 폴더의 생명 주기와 완벽히 동기화)
        self.s3_manager = S3Manager()  # S3 보안 저장을 위한 매니저 주입

    def _get_key(self, session_id: str) -> str:
        return f"electric_agent:session:{session_id}"

    async def initialize_session(self, org_id: str, device_id: str, session_id: str, raw_data: Dict[str, Any]) -> ElectricAgentState:
        """
        도면 JSON을 받아 Redis에 초기 상태를 캐싱합니다.
        테넌트 격리를 위해 org_id와 device_id를 상태에 포함합니다.
        """
        # 1. 무거운 원본 데이터를 S3에 우선 업로드 (OOM 방지 핵심)
        s3_key = self.s3_manager.get_s3_key(
            data_type='raw',
            org_id=org_id,
            device_id=device_id,
            uuid=session_id
        )
        await self.s3_manager.upload_json_async(s3_key, raw_data, use_kms=False)
        s3_path = f"s3://{self.s3_manager.bucket_name}/{s3_key}"

        # 2. Redis 상태 객체에는 도면 데이터 대신 S3 경로만 저장
        state = ElectricAgentState(
            session_id=session_id, 
            org_id=org_id, 
            device_id=device_id, 
            raw_drawing_data_path=s3_path
        )
        
        await self.redis.setex(
            name=self._get_key(session_id),
            time=self.ttl_seconds,
            value=state.model_dump_json()
        )
        logger.info(f"[State] Session {session_id} initialized. Raw data offloaded to S3.")
        return state

    async def get_state(self, session_id: str) -> ElectricAgentState:
        """Redis에서 현재 워크플로우 상태를 안전하게 불러옵니다."""
        data_str = await self.redis.get(self._get_key(session_id))
        if not data_str:
            raise ValueError(f"Session {session_id} expired or not found in Redis.")
        
        try:
            return ElectricAgentState.model_validate_json(data_str)
        except ValidationError as e:
            logger.error(f"[State] JSON Parsing Error for {session_id}: {e}")
            raise

    async def transition_state(self, session_id: str, new_phase: WorkflowPhase, **kwargs):
        """특정 단계가 완료되었을 때 페이로드를 업데이트하고 Redis에 덮어씁니다."""
        state = await self.get_state(session_id)
        
        for key, value in kwargs.items():
            if hasattr(state, key):
                setattr(state, key, value)
                
        state.current_phase = new_phase
        state.audit_logs.append(f"Transitioned to {new_phase.value}")
        
        # 핵심 로직: 분석이 완료되어 승인 대기 상태로 넘어가면 S3에 영구(KMS) 보관
        if new_phase.name in ["PENDING_APPROVAL", "COMPLETED"]:
            await self._secure_artifact_to_s3(state)

        await self.redis.setex(
            name=self._get_key(session_id),
            time=self.ttl_seconds,
            value=state.model_dump_json()
        )
        logger.info(f"[State] Session {session_id} moved to {new_phase.value}")
        return state

    async def _secure_artifact_to_s3(self, state: ElectricAgentState):
        """
        에이전트의 최종 분석 결과(제안서)를 S3에 KMS 암호화하여 격리 저장합니다.
        DB(Redis) 부하를 줄이기 위해 무거운 도면 원본은 제외하고 결과만 저장합니다.
        """
        try:
            # 1. S3Manager를 이용해 아키텍처 규칙에 맞는 경로 생성
            # 예: {org_id}/{device_id}/cad/analyzed/{session_id}.json
            s3_key = self.s3_manager.get_s3_key(
                data_type='analyzed',
                org_id=state.org_id,
                device_id=state.device_id,
                uuid=state.session_id
            )
            
            # 2. 저장할 데이터 추출 (무거운 원본 CAD 데이터 제외)
            artifact_payload = state.model_dump(exclude={'raw_drawing_data'})
            
            # 3. 비동기 KMS 업로드
            await self.s3_manager.upload_json_async(s3_key, artifact_payload, use_kms=True)
            logger.info(f"[State] Session {state.session_id} artifact secured in S3 with KMS.")
            
        except Exception as e:
            logger.error(f"[State] Failed to secure artifact to S3 for {state.session_id}: {e}")