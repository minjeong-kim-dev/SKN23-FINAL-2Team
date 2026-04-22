"""
File    : backend/services/agents/electric/state_manager.py
Author  : 김지우
Description : 비동기 Redis 기반 전기 에이전트 상태/대화 관리 및 S3 KMS 연동 오케스트레이터
"""

import logging
from typing import Any, Dict
from redis.asyncio import Redis  # 비동기 Redis 클라이언트
from pydantic import ValidationError

from backend.core.config import settings
from backend.services.agents.electric.schemas import ElectricAgentState, WorkflowPhase
from backend.utils.s3_manager import S3Manager

logger = logging.getLogger(__name__)

class RedisStateManager:
    def __init__(self):
        # config.py의 Redis 설정 활용
        self.redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)
        self.ttl_seconds = 259200  # 3일 (세션 및 S3 생명 주기와 동기화)
        self.s3_manager = S3Manager()

    def _get_key(self, session_id: str) -> str:
        return f"electric_agent:session:{session_id}"

    async def initialize_session(self, org_id: str, device_id: str, session_id: str, raw_data: Dict[str, Any]) -> ElectricAgentState:
        """
        [OOM 방지 핵심] 무거운 도면 데이터는 S3로 빼고, Redis에는 상태와 S3 경로만 저장합니다.
        """
        # 1. 무거운 원본 데이터를 S3에 우선 업로드
        s3_key = self.s3_manager.get_s3_key(
            data_type='raw',
            org_id=org_id,
            device_id=device_id,
            uuid=session_id
        )
        await self.s3_manager.upload_json_async(s3_key, raw_data, use_kms=False)
        s3_path = f"s3://{self.s3_manager.bucket_name}/{s3_key}"

        # 2. Redis 상태 객체 초기화 (messages 배열은 빈 상태로 시작)
        state = ElectricAgentState(
            session_id=session_id, 
            org_id=org_id, 
            device_id=device_id, 
            raw_drawing_data_path=s3_path,
            current_phase=WorkflowPhase.INIT
        )
        
        await self.save_state(state)
        logger.info(f"[State] Session {session_id} initialized. Raw data offloaded to S3.")
        return state

    async def get_state(self, session_id: str) -> ElectricAgentState:
        """Redis에서 현재 워크플로우 상태와 대화 이력(messages)을 불러옵니다."""
        data_str = await self.redis.get(self._get_key(session_id))
        if not data_str:
            raise ValueError(f"Session {session_id} expired or not found in Redis.")
        
        try:
            return ElectricAgentState.model_validate_json(data_str)
        except ValidationError as e:
            logger.error(f"[State] JSON Parsing Error for {session_id}: {e}")
            raise

    async def save_state(self, state: ElectricAgentState):
        """변경된 State(대화 내역 포함)를 Redis에 덮어씁니다."""
        await self.redis.setex(
            name=self._get_key(state.session_id),
            time=self.ttl_seconds,
            value=state.model_dump_json()
        )

    async def transition_state(self, session_id: str, new_phase: WorkflowPhase, **kwargs) -> ElectricAgentState:
        """특정 도구 사용이나 단계가 완료되었을 때 페이로드를 업데이트합니다."""
        state = await self.get_state(session_id)
        
        # kwargs로 넘어온 추가 데이터 업데이트 (예: mapped_entities 등)
        for key, value in kwargs.items():
            if hasattr(state, key):
                setattr(state, key, value)
                
        state.current_phase = new_phase
        
        # 분석 완료 및 사용자 승인 대기 상태일 때 S3에 분석 결과 보관 (KMS 암호화)
        if new_phase.name in ["PENDING_APPROVAL", "COMPLETED"]:
            await self._secure_artifact_to_s3(state)

        await self.save_state(state)
        logger.info(f"[State] Session {session_id} transitioned to {new_phase.value}")
        return state

    async def _secure_artifact_to_s3(self, state: ElectricAgentState):
        """
        에이전트의 최종 분석 결과(제안서)를 S3에 KMS 암호화하여 격리 저장합니다.
        """
        try:
            s3_key = self.s3_manager.get_s3_key(
                data_type='analyzed',
                org_id=state.org_id,
                device_id=state.device_id,
                uuid=state.session_id
            )
            
            # 무거운 원본 S3 경로는 굳이 저장할 필요 없으므로 추출 시 제외
            artifact_payload = state.model_dump(exclude={'raw_drawing_data_path'})
            await self.s3_manager.upload_json_async(s3_key, artifact_payload, use_kms=True)
            logger.info(f"[State] Session {state.session_id} artifact secured in S3 with KMS.")
            
        except Exception as e:
            logger.error(f"[State] Failed to secure artifact to S3 for {state.session_id}: {e}")