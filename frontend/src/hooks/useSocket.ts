// src/hooks/useSocket.ts
import { useEffect, useRef, useCallback, useState } from "react";
import useAgentStore from "../store/agentStore";

const WS_URL = "ws://localhost:8000/ws/ui";
const PING_INTERVAL_MS = 25_000;
const RECONNECT_DELAY_MS = 3_000;
/** Redis `drawing:{id}` 키 — 팔레트 리마운트 후에도 USER_CHAT에서 복구 */
export const LAST_CAD_SESSION_STORAGE_KEY = "skn23_last_cad_session_id";

export const useSocket = () => {
  const ws = useRef<WebSocket | null>(null);
  const pingTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // 연결 ID: reconnect 경합 방지
  const connId = useRef(0);
  const [isConnected, setIsConnected] = useState(false);

  const setAnalyzing = useAgentStore((state) => state.setAnalyzing);
  const setReviewResults = useAgentStore((state) => state.setReviewResults);
  const addMessage = useAgentStore((state) => state.addMessage);
  const setActiveObjectIds = useAgentStore((state) => state.setActiveObjectIds);
  const setCadSessionId = useAgentStore((state) => state.setCadSessionId);
  const setDomainMismatch = useAgentStore((state) => state.setDomainMismatch);

  const clearTimers = () => {
    if (pingTimer.current) {
      clearInterval(pingTimer.current);
      pingTimer.current = null;
    }
    if (reconnectTimer.current) {
      clearTimeout(reconnectTimer.current);
      reconnectTimer.current = null;
    }
  };

  const connect = useCallback(() => {
    // 이전 소켓이 살아있으면 닫기
    if (ws.current && ws.current.readyState < WebSocket.CLOSING) {
      ws.current.onclose = null; // onclose 핸들러 해제 → 재연결 루프 방지
      ws.current.close();
    }
    clearTimers();

    const myId = ++connId.current; // 이 연결의 고유 ID
    const socket = new WebSocket(WS_URL);
    ws.current = socket;

    socket.onopen = () => {
      if (connId.current !== myId) {
        socket.close();
        return;
      }
      console.log("[React] WebSocket 연결 성공");
      setIsConnected(true);
      pingTimer.current = setInterval(() => {
        if (socket.readyState === WebSocket.OPEN) {
          socket.send(JSON.stringify({ action: "PING" }));
        }
      }, PING_INTERVAL_MS);
    };

    socket.onmessage = (event) => {
      if (connId.current !== myId) return; // 오래된 연결의 메시지 무시
      const data = JSON.parse(event.data);

      switch (data.action) {
        case "PONG":
          break;

        case "CAD_DATA_READY": {
          console.log("Receive CAD_DATA_READY:", data);
          const extractedIds =
            data.payload?.active_object_ids || data.payload?.activeObjectIds || [];
          setCadSessionId(data.session_id, extractedIds);
          try {
            localStorage.setItem(
              LAST_CAD_SESSION_STORAGE_KEY,
              String(data.session_id),
            );
          } catch {
            /* noop */
          }
          break;
        }

        case "CAD_SELECTION_CHANGED":
        case "CAD_DATA_EXTRACTED": {
          const selIds =
            data.payload?.activeObjectIds || data.payload?.active_object_ids;
          if (selIds && Array.isArray(selIds))
            setActiveObjectIds(selIds);
          break;
        }

        case "CHAT_RESPONSE":
          setAnalyzing(false);
          addMessage({
            id: Date.now().toString(),
            sender: "agent",
            text: data.message,
            timestamp: new Date().toISOString(),
            sources: Array.isArray(data.sources) && data.sources.length > 0
              ? data.sources
              : undefined,
            streaming: true,
          });
          break;

        case "ANALYSIS_STARTED":
          setAnalyzing(true);
          break;

        case "REVIEW_RESULT_UI": {
          const entities = data.payload?.annotated_entities || [];
          setReviewResults(data.payload);
          setAnalyzing(false);
          if (entities.length > 0) {
            const n = entities.length;
            const hasAutofix = entities.some(
              (e: { violation?: { auto_fix?: unknown } }) =>
                e?.violation?.auto_fix != null,
            );
            const tail = hasAutofix
              ? " **수정 및 검토** 탭에서 **수정 승인**을 누르면 CAD에 반영됩니다."
              : " **수정 및 검토** 탭에서 내용을 확인하세요.";
            addMessage({
              id: Date.now().toString(),
              sender: "agent",
              text: `${n}건의 검토·수정 항목이 있습니다.${tail}`,
              timestamp: new Date().toISOString(),
            });
          } else {
            addMessage({
              id: Date.now().toString(),
              sender: "agent",
              text: "검토 완료: 대기 항목이 없습니다.",
              timestamp: new Date().toISOString(),
            });
          }
          break;
        }

        case "DRAWING_EMPTY":
          addMessage({
            id: Date.now().toString(),
            sender: "agent",
            text: "추출된 도면 데이터가 없습니다. 레이어가 켜져 있는지, 또는 선택된 객체가 유효한지 확인하세요.",
            timestamp: new Date().toISOString(),
          });
          setAnalyzing(false);
          break;

        case "ERROR":
          alert(`서버 에러: ${data.message}`);
          setAnalyzing(false);
          break;

        case "DOMAIN_MISMATCH": {
          const p = data.payload || {};
          setAnalyzing(false);
          setDomainMismatch({
            predicted_domain: p.predicted_domain,
            predicted_domain_kr: p.predicted_domain_kr,
            original_domain: p.original_domain,
            original_domain_kr: p.original_domain_kr,
            probabilities: p.probabilities || {},
            session_id: data.session_id || "",
            message: p.message || "",
          });
          break;
        }

        default:
          break;
      }
    };

    socket.onclose = () => {
      if (connId.current !== myId) return;
      console.log("[React] WebSocket 연결 끊김 — 3초 후 재연결 시도");
      setIsConnected(false);
      clearTimers();
      reconnectTimer.current = setTimeout(connect, RECONNECT_DELAY_MS);
    };

    socket.onerror = () => {
      setIsConnected(false);
      socket.close();
    };
  }, [
    addMessage,
    setAnalyzing,
    setReviewResults,
    setActiveObjectIds,
    setCadSessionId,
    setDomainMismatch,
  ]);

  useEffect(() => {
    connect();
    return () => {
      connId.current = -1; // 모든 onclose가 재연결 안 하도록
      clearTimers();
      if (ws.current) {
        ws.current.onclose = null;
        ws.current.close();
      }
    };
  }, [connect]);

  const sendMessage = useCallback((action: string, payload: any) => {
    if (ws.current && ws.current.readyState === WebSocket.OPEN) {
      ws.current.send(JSON.stringify({ action, payload }));
    } else {
      console.error(
        "[React] 소켓 미연결 (readyState:",
        ws.current?.readyState,
        ")",
      );
    }
  }, []);

  return { sendMessage, isConnected };
};
