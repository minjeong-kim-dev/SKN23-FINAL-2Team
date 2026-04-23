# SKN23-FINAL-2TEAM

### 통신 흐름 정리

1. 도면 객체 데이터 : C# ↔ Python
   > cad_interop.py의 POST /api/v1/cad/analyze로 C#이 CAD_DATA_EXTRACTED 액션과 함께 도면 데이터를 직접 REST로 전송

```
C# 플러그인
  → POST /api/v1/cad/analyze  (action: "CAD_DATA_EXTRACTED", payload: 도면데이터)
  → Python: Redis 캐싱 + S3 저장

```

2. 사용자 명령 : React ↔ Python
   > websocket.py에서 action: "USER_CHAT" 메시지를 ws://localhost:8000/ws/ui로 수신하고, agent_service.chat()을 호출한 뒤 CHAT_RESPONSE를 React로 되돌려 보냄

```
React → ws://localhost:8000/ws/ui  (action: "USER_CHAT")
Python → agent_service.chat()
Python → ws: "CHAT_RESPONSE" → React (useSocket.ts에서 수신)
```

3. 객체 선택 정보: C# ↔ React

4. 분석 결과/로그 : Python ↔ React
   > Python이 WebSocket으로 REVIEW_RESULT_UI, ANALYSIS_STARTED, ERROR를 푸시하고, useSocket.ts의 switch문에서 각각 setReviewResults(), setAnalyzing()으로 처리합니다.

```
Python → ws: "REVIEW_RESULT_UI" / "ANALYSIS_STARTED" / "ERROR"
  → React useSocket.ts switch → agentStore 업데이트

```

### C# 플러그인 ↔ Python 백엔드 직통구조 설계. (약간의 React와의 통신 존재)

- C#은 도면 데이터가 변경될 때마다(또는 주기적으로) Python에게 소켓으로 데이터를 쏴서 백엔드 메모리에 캐싱해둡니다. (이게 직통 구조의 핵심입니다.)
- React에서 '검토 시작'을 누르면, Python에게 "아까 C#이 보낸 데이터랑, 내가 지금 들고 있는 시방서랑 섞어서 분석 시작해!"라고 신호만 보냄
- 이렇게 하면 **"데이터는 직통으로, 명령은 관제탑(React)에서"**라는 이상적인 구조가 됨

## 최신 진행 상태 보고 (13번 제외)

### ✅ 완료 (이번에 추가로 완료된 항목 포함)

| #      | 항목                                | 상태        | 비고                                                                                                                       |
| ------ | ----------------------------------- | ----------- | -------------------------------------------------------------------------------------------------------------------------- |
| 1      | 레이어 메타데이터 추출              | ✅ 완료     | `CadDataExtractor.cs` — 색상/선종류/선가중치/ON-OFF 전부 추출                                                              |
| 2      | 블록 참조 심층 추출                 | ✅ 완료     | 블록명, ATT 속성, 삽입점, 회전, 스케일 추출                                                                                |
| **3**  | **active_object_ids 추출 (C#)**     | **✅ 완료** | `CadDataExtractor.cs`에 `GetActiveSelectionHandles()` 추가됨. `Editor.SelectImplied()`로 현재 선택 객체의 Handle 목록 반환 |
| **4**  | **REJECT_FIX RevCloud 제거**        | **✅ 완료** | `RevCloudDrawer.RemoveCloud()` 구현 완료 + `SocketMessageHandler`의 `HandleRejectFix`에서 실제 호출 확인                   |
| 5      | 수정 방법 제안                      | ✅ 완료     | `modification_node`, 소방 `RevisionAgent` LLM 연동 완료                                                                    |
| 7      | interop.ts WebView2 IPC 브릿지      | ✅ 완료     | `AgentPalette.cs` 양방향 구현 완료                                                                                         |
| 8      | Zustand agentStore 전역 상태        | ✅ 완료     | `activeObjectIds`, `selectedSpecIds` 포함                                                                                  |
| 9      | App.tsx 채팅 UI 레이아웃            | ✅ 완료     | 검토 버튼, activeObjectIds 뱃지, HYBRID 모드 분기 완료                                                                     |
| 10     | ChatMessage 대화 컴포넌트           | ✅ 완료     | `ChatBubble` + `AgentChat.tsx`                                                                                             |
| 11     | SpecUpload 시방서 업로드 컴포넌트   | ✅ 완료     | `SpecManagerModal.tsx` (18KB)                                                                                              |
| 12     | 시방서 임시 등록 (multipart 업로드) | ✅ 완료     | `specApi.ts` → `POST /api/v1/docs/upload/temp`                                                                             |
| **14** | **AI 체크리스트 생성**              | **✅ 완료** | `agent_api.py` → `POST /agent/checklist/generate` 추가됨. RAG 검색 + LLM 생성                                              |
| 15     | 하이브리드 검토 (법규+시방서)       | ✅ 완료     | `HYBRID` 분기 → `hybrid_search_permanent_chunks_with_rerank` → `retrieved_specs` state 주입                                |
| 16     | chatApi.ts REST 연동                | ✅ 완료     | 세션 CRUD, 메시지 API                                                                                                      |
| 17     | specApi.ts 시방서 API 연동          | ✅ 완료     | 목록/업로드/삭제                                                                                                           |
| 18     | agentApi.ts 에이전트 실행 API       | ✅ 완료     | `domain` 필드 추가, `/start` 엔드포인트 연결                                                                               |
| 19     | C#↔Python 단일 트랙 최적화          | ✅ 완료     | REST 직통 + Redis 캐싱 + S3 백그라운드 저장                                                                                |
