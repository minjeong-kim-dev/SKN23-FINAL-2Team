// src/hooks/useSocket.ts
import { useEffect, useRef, useCallback } from 'react';
import useAgentStore from '../store/agentStore'; // Zustand 스토어

export const useSocket = () => {
  const ws = useRef<WebSocket | null>(null);

  // 스토어에서 상태 업데이트 함수들 가져오기
  const setAnalyzing = useAgentStore((state) => state.setAnalyzing);
  const setReviewResults = useAgentStore((state) => state.setReviewResults);
  const addMessage = useAgentStore((state) => state.addMessage);
  const setActiveObjectIds = useAgentStore((state) => state.setActiveObjectIds); // ✨ 세터 추가

  useEffect(() => {
    // 1. 파이썬 서버의 'ui' 채널로 웹소켓 연결
    ws.current = new WebSocket('ws://localhost:8000/ws/ui');

    ws.current.onopen = () => {
      console.log('[React] 파이썬 AI 서버와 소켓 연결 성공!');
    };

    // 2. 파이썬에서 오는 메시지 수신 대기
    ws.current.onmessage = (event) => {
      const data = JSON.parse(event.data);
      console.log('[React] 수신된 메시지:', data);

      switch (data.action) {
        case 'CAD_DATA_READY':
        case 'CAD_SELECTION_CHANGED':
        case 'CAD_DATA_EXTRACTED':
          // 파이썬 백엔드에서 전달되는 네이밍 컨벤션에 맞춰 방어적으로 데이터 추출
          const extractedIds = data.payload?.activeObjectIds || data.payload?.active_object_ids;
          if (extractedIds && Array.isArray(extractedIds)) {
            setActiveObjectIds(extractedIds);
          }
          break;

        case 'CHAT_RESPONSE':
          // Zustand 스토어의 messages 배열에 AI의 답변 추가
          addMessage({
            id: Date.now().toString(),
            sender: 'agent',
            text: data.message,
          });
          break;

        case 'ANALYSIS_STARTED':
          setAnalyzing(true);
          break;
        case 'REVIEW_RESULT_UI':
          setReviewResults(data.payload);
          setAnalyzing(false);
          break;
        case 'ERROR':
          alert(`서버 에러: ${data.message}`);
          setAnalyzing(false);
          break;
        default:
          break;
      }
    };

    ws.current.onclose = () => {
      console.log('[React] 서버와 연결이 끊어졌습니다.');
    };

    // 언마운트 시 연결 해제
    return () => {
      ws.current?.close();
    };
  }, [addMessage, setAnalyzing, setReviewResults, setActiveObjectIds]); // React Hook 의존성 배열 추가

  // 3. 리액트에서 파이썬(C#)으로 명령을 보낼 때 쓰는 함수
  // 예: 위반 사항 카드에서 '수정 승인' 버튼을 눌렀을 때 호출
  const sendMessage = useCallback((action: string, payload: any) => {
    if (ws.current && ws.current.readyState === WebSocket.OPEN) {
      ws.current.send(JSON.stringify({ action, payload }));
    } else {
      console.error('[React] 소켓이 연결되어 있지 않습니다.');
    }
  }, []);

  return { sendMessage };
};