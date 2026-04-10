"""
File    : backend/services/test_pdf.py
Author  : 김민정
WBS     : REP-01, REP-02
Create  : 2026-04-06
Description : PDF 및 Excel 리포트 생성 기능 테스트 스크립트 (더미 데이터 활용)

Modification History :
    - 2026-04-06 (김민정) : 초기 생성 및 리포트 생성 기능 검증
"""
import os
import cv2
import numpy as np
try:
    from backend.services.report_service import FormalReportGenerator
except ImportError:
    from report_service import FormalReportGenerator

def create_dummy_drawing(path):
    """테스트를 위한 가상 도면(흰색 배경)을 생성합니다."""
    if not os.path.exists(path):
        # 2000x1500 사이즈의 도면 생성
        img = np.full((1500, 2000, 3), 255, dtype=np.uint8)
        cv2.putText(img, "DUMMY DRAWING FOR TEST", (600, 750), 
                    cv2.FONT_HERSHEY_SIMPLEX, 3, (200, 200, 200), 5)
        cv2.imwrite(path, img)
        print(f"📝 테스트용 샘플 이미지가 생성되었습니다: {path}")

def run_test():
    # [0] 사전 준비: 이미지 경로 확인 및 생성
    drawing_path = "./drawing_sample.jpg"
    create_dummy_drawing(drawing_path)

    # [1] 요구사항 정의서(WBS) 기반 모의 데이터 구성
    # 실제 서비스에서 사용자가 '소방'만 선택하여 검토를 요청한 상황을 시뮬레이션합니다.
    input_payload = {
        "report_title": "AI 기반 도면 검토 감리 리포트",
        "original_drawing": drawing_path, 
        "summary": {
            "project_name": "스마트 빌딩 화재안전 성능보강 공사", 
            "drawing_no": "FP-201 (소방설비)", 
            "check_date": "2026-04-06 15:40", 
            "agents": ["소방"],  # EXE-1: 사용자가 선택한 에이전트만 전달
            "total_violations": 4,
            "sev_critical": 1,
            "sev_major": 1,
            "sev_minor": 2
        },
        "violations": [
            {
                "id": "V-FIRE-001", 
                "agent": "소방",
                "zone": "지하 1층-주차장",
                "severity": "Critical", 
                "rule": "NFSC 103 (스프링클러 설비)", 
                "desc": "지하 1층 주차장 내 스프링클러 헤드 간 거리가 2.5m로 기준치(2.3m) 초과", 
                "coords": {"x": 800, "y": 600, "w": 120, "h": 120},
                "recommendation": "헤드 간격을 2.3m 이내로 재배치하고 살수 반경을 재검토하세요.", # RES-06 대응
            },
            {
                "id": "V-FIRE-002", 
                "agent": "소방", 
                "zone": "전기실",
                "severity": "Major", 
                "rule": "NFSC 203 (자동화재탐지설비)", 
                "desc": "전기실 내 감지기 설치 높이가 천장면에서 0.5m 이상 이격됨", 
                "coords": {"x": 1500, "y": 400, "w": 80, "h": 80},
                "recommendation": "감지기를 천장면에 밀착 설치하여 화재 감지 효율을 높이세요.", # RES-06 대응
            },
            {
                "id": "V-FIRE-003", 
                "agent": "소방", 
                "zone": "전기실",
                "severity": "Minor", 
                "rule": "NFSC 203 (자동화재탐지설비)", 
                "desc": "전기실 내 유도등 시인성 확보 필요", 
                "coords": {"x": 1600, "y": 450, "w": 60, "h": 60},
                "recommendation": "유도등의 위치를 조정하거나 밝기를 개선하세요.",
            },
            {
                "id": "V-FIRE-004", 
                "agent": "소방", 
                "zone": "전기실",
                "severity": "Minor", 
                "rule": "NFSC 203 (자동화재탐지설비)", 
                "desc": "전기실 내 소화기 배합 점검 필요", 
                "coords": {"x": 1400, "y": 500, "w": 50, "h": 50},
                "recommendation": "소화기 위치 표지판을 보강하세요.",
            }
        ],
    }

    print("--------------------------------------------------")
    print("🚀 요구사항(REP-01/02) 검증 리포트 생성을 시작합니다.")
    print("--------------------------------------------------")
    
    # [2] 리포트 생성기 객체 생성
    generator = FormalReportGenerator("AI_Audit_Final_Report.pdf")
    
    try:
        # [3] PDF 생성 실행 (REP-01)
        generator.create_report(input_payload)
        
        # [4] Excel 생성 실행 (REP-02)
        # 만약 report_service.py에 create_excel_report 메서드를 추가했다면 호출합니다.
        if hasattr(generator, 'create_excel_report'):
            generator.create_excel_report(input_payload, "AI_Audit_Final_Report.xlsx")
            print("📊 Excel 리포트 생성 완료 (REP-02)")

        print("\n✨ [성공] 모든 리포트가 성공적으로 생성되었습니다!")
        print(f"📂 PDF: AI_Audit_Final_Report.pdf")
        if hasattr(generator, 'create_excel_report'):
            print(f"📂 Excel: AI_Audit_Final_Report.xlsx")
            
    except Exception as e:
        print(f"\n❌ [오류] 리포트 생성 중 문제가 발생했습니다.")
        print(f"상세 에러 내용: {str(e)}")

if __name__ == "__main__":
    run_test()