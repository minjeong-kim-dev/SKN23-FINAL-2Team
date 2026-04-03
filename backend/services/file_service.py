"""
File    : backend/services/file_service.py
Author  : 송주엽
WBS     : INF-03
Create  : 2026-04-03
Description :
    업로드 파일(시방서 PDF 원본)과 생성 파일(리포트 PDF/Excel)을 관리하는 서비스.
    - 시방서 PDF: 메모리에서 처리 후 디스크에 저장하지 않음 (DOC-01 보안 요건)
    - 리포트: 임시 저장 후 90일 자동 삭제 (INF-03)
    - Docker 볼륨 또는 로컬 파일시스템 사용

TODO(송주엽):
    - 리포트 파일 저장 경로 설정 (/data/reports/)
    - 90일 경과 파일 자동 삭제 스케줄러 연동 (apscheduler)
    - 대용량 파일 스트리밍 응답 구현
"""

import os
import uuid
from pathlib import Path
from datetime import datetime

REPORT_DIR = Path(os.getenv("REPORT_DIR", "/tmp/cad_reports"))


class FileService:
    def __init__(self):
        REPORT_DIR.mkdir(parents=True, exist_ok=True)

    def save_report(self, session_id: uuid.UUID, content: bytes, ext: str) -> Path:
        """
        생성된 리포트 파일을 임시 저장한다.

        Args:
            session_id : 검토 세션 ID
            content    : PDF 또는 Excel 바이너리
            ext        : "pdf" | "xlsx"

        Returns:
            저장된 파일 경로
        TODO(송주엽): 실제 저장 구현
        """
        filename = f"{session_id}_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}.{ext}"
        path = REPORT_DIR / filename
        path.write_bytes(content)
        return path

    def get_report(self, session_id: uuid.UUID, ext: str) -> bytes | None:
        """
        저장된 리포트를 읽어서 반환한다.
        TODO(송주엽): 파일 조회 구현
        """
        return None

    def delete_old_reports(self, days: int = 90) -> int:
        """
        90일 초과 리포트 파일을 삭제한다.
        TODO(송주엽): apscheduler 크론잡으로 자동 실행 연동
        """
        return 0
