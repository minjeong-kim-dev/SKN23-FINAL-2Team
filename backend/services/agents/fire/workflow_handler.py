"""
File    : backend/services/agents/fire/workflow_handler.py
Author  : 김민정
Create  : 2026-04-15
Description : 소방 도메인 서브 에이전트들의 실행 흐름 조율

Modification History:
    - 2026-04-15 (김민정) : 서브 에이전트 핸들링 및 리뷰 파이프라인 조율 로직 구현
    - 2026-04-17 (김민정) : 리뷰 파이프라인에서 규정 검색 시 user_request 활용하도록 수정
    - 2026-04-19 (김민정) : llm_client 제거 및 서브 에이전트 초기화 로직 수정
"""
import json
from sqlalchemy.orm import Session
from backend.services.agents.fire.sub.mapping import MappingAgent
from backend.services.agents.fire.sub.query import QueryAgent
from backend.services.agents.fire.sub.action import ActionAgent
# Review Pipeline 에이전트들
from backend.services.agents.fire.sub.review.parser import ParserAgent
from backend.services.agents.fire.sub.review.compliance import ComplianceAgent
from backend.services.agents.fire.sub.review.revision import RevisionAgent
from backend.services.agents.fire.sub.review.report import ReportAgent


class FireWorkflowHandler:
    def __init__(self, db: Session, session: dict = None, **kwargs):
        """
        에이전트 인스턴스들을 초기화합니다.
        """
        self.db = db
        self.session = session or {}
        
        # 기본 서비스 에이전트
        self.mapping_agent = MappingAgent()
        self.query_agent = QueryAgent(db)
        self.action_agent = ActionAgent()
        
        # 상세 리뷰 파이프라인 에이전트
        self.parser = ParserAgent()
        self.compliance = ComplianceAgent()
        self.revision = RevisionAgent()
        self.report = ReportAgent()

    async def handle_tool_calls(self, tool_calls: list, context: dict) -> list:
        """
        LLM의 도구 호출에 따라 서브 에이전트를 실행하고 결과를 구조화하여 반환합니다.
        """
        final_results = []
        
        for call in tool_calls:
            # Tool 호출 정보 추출
            func = call.get("function") or call.function
            name = func.name if hasattr(func, "name") else func.get("name")
            args = json.loads(func.arguments) if hasattr(func, "arguments") else json.loads(func.get("arguments", "{}"))
            
            # 1. 규정 검색 (Query Agent)
            if name == "call_query_agent":
                query = args.get("query")
                result = await self.query_agent.execute(query)
                final_results.append({"agent": "query", "result": result})
                
            # 2. 종합 도면 검토 (Review Pipeline)
            elif name == "call_review_agent":
                # Step 1: Parser - 도면 데이터 정제
                parsed = self.parser.execute(context.get("raw_layout_data", "{}"))
                
                # Step 2: Compliance - 법규 위반 진단 (RAG 활용)
                # 분석을 위한 기본 NFSC 문맥 확보
                search_query = self.session.get("user_request", "소방 설비 설치 기준")
                nfsc_data = await self.query_agent.execute(search_query)
                nfsc_context = "\n".join([c["content"] for c in nfsc_data])
                
                compliance_result = await self.compliance.check_rules(parsed, nfsc_context)
                violations = compliance_result.get("violations", [])
                
                # Step 3: Revision - 기술적 수정 대안 생성
                fixes = await self.revision.suggest_fixes(violations)
                
                # Step 4: Report - 최종 데이터 통합 및 리포트 생성
                report_result = self.report.execute(violations, fixes)
                
                # FireAgent가 ReviewResult Pydantic 규격으로 변환하기 쉽도록 결과 포맷팅
                final_results.append({
                    "agent": "review",
                    "result": {
                        "report": report_result,  # 위반 리스트 및 통계
                        "fixes": fixes            # 구체적 수정 액션
                    }
                })
                
            # 3. 수정 명령 생성 (Action Agent)
            elif name == "call_action_agent":
                action_data = args.get("action_data")
                result = self.action_agent.execute(action_data)
                final_results.append({"agent": "action", "result": result})
                
        return final_results