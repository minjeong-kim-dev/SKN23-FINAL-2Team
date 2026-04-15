import websocket
import json

ws = websocket.create_connection("ws://localhost:8000/ws/cad")

# 1. 검토 결과 시뮬레이션 (구름마크 생성)
review_msg = {
    "action": "REVIEW_RESULT",
    "payload": {
        "annotated_entities": [{
            "handle": "29A",
            "violation": {
                "id": "VOL-001",
                "rule": "KDS 31-10",
                "auto_fix": {"type": "MOVE", "delta_x": 1000}
            },
            "bbox": {"x1": 100, "y1": 100, "x2": 200, "y2": 200}
        }]
    }
}
ws.send(json.dumps(review_msg))

# 2. 승인 명령 시뮬레이션 (실제 도면 수정)
approve_msg = {
    "action": "APPROVE_FIX",
    "payload": {"violation_id": "VOL-001"}
}
ws.send(json.dumps(approve_msg))
  