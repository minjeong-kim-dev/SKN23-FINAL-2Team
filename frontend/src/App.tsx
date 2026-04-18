/*
 * File        : frontend/src/App.tsx
 * Author      : 김지우, 김다빈
 * Create      : 2026-03-31
 * Modified    :
 *  2026-04-18 (김지우) : 선택된 객체 수 UI 바인딩 추가) 
 *  2026-04-18 (김지우) : 수정 승인 시 DB 영구 저장 로직 추가)
 */
/*
 * File        : frontend/src/App.tsx
 * Author      : 김지우, 김다빈
 * Modified    : 2026-04-18 (수정 승인 시 DB 영구 저장 로직 추가)
 */

import React, { useState, useEffect, useRef, useCallback } from "react";
import { useSocket } from "./hooks/useSocket";
import { useAgentStore } from "./store/agentStore";
import {
  fetchSessionList,
  fetchSessionMessages,
  createSession,
  addMessage as apiAddMessage,
  deleteSession,
  type SessionSummary,
} from "./api/chatApi";
import SpecManagerModal from "./components/spec/SpecManagerModal";
import ApiKeyManagerModal from "./components/setting/ApiKeyManagerModal";
import { agentApi } from "./api/agentApi";

// AutoCAD 다크 테마 색상 설정 (기존과 동일)
const C = {
  bg: "#1e1e1e", panel: "#252526", card: "#2d2d2d", border: "#3c3c3c", borderSubtle: "#333333",
  textPrimary: "#cccccc", textSub: "#858585", textMuted: "#555555", accent: "#0078d4",
  accentHover: "#1084d8", accentDim: "rgba(0,120,212,0.15)", hover: "rgba(255,255,255,0.04)",
  hoverStrong: "rgba(255,255,255,0.07)",
} as const;

type View = "idle" | "sessions" | "chat";
type TabId = "chat" | "violations";

const fmtDate = (iso: string) => {
  const d = new Date(iso);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

export default function App() {
  const isSpecView = window.location.search.includes("view=spec");
  const isApiView = window.location.search.includes("view=api");

  if (isSpecView) return <div className="w-full h-screen" style={{ background: C.bg }}><SpecManagerModal isOpen={true} onClose={() => window.history.back()} /></div>;
  if (isApiView) return <div className="w-full h-screen" style={{ background: C.bg }}><ApiKeyManagerModal isOpen={true} onClose={() => window.history.back()} /></div>;

  return <ChatApp />;
}

function ChatApp() {
  const { sendMessage } = useSocket();
  const {
    messages: chat, reviewResults: violations, isAnalyzing: reviewing, setAnalyzing,
    addMessage, clearResults, activeObjectIds, selectedSpecIds
  } = useAgentStore();

  const [view, setView] = useState<View>("idle");
  const [agent, setAgent] = useState("");
  const [dwg, setDwg] = useState("");
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [sessionId, setSessionId] = useState("");
  const [resolved, setResolved] = useState<Set<string>>(new Set());
  const [input, setInput] = useState("");
  const [activeTab, setActiveTab] = useState<TabId>("chat");

  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (violations && violations.length > 0) {
      setActiveTab("violations");
      pushAgent(`${violations.length}건의 규격 위반이 검출되었습니다.`);
    }
  }, [violations]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chat]);

  const openAgent = useCallback(async (id: string, file: string) => {
    setAgent(id); setDwg(file); setSessionId("");
    clearResults(); setResolved(new Set()); setActiveTab("chat");
    const list = await fetchSessionList(id).catch(() => []);
    setSessions(list); setView("sessions");
  }, [clearResults]);

  useEffect(() => {
    const handleCSharpMessage = (event: Event) => {
      try {
        const msg = JSON.parse((event as any).data);
        if (msg.action === "OPEN_AGENT") openAgent(msg.payload.agent, msg.payload.dwg);
      } catch { }
    };
    if (window.chrome?.webview) {
      window.chrome.webview.addEventListener("message", handleCSharpMessage);
      window.chrome.webview.postMessage(JSON.stringify({ action: "REACT_READY" }));
    }
    return () => window.chrome?.webview?.removeEventListener("message", handleCSharpMessage);
  }, [openAgent]);

  const pickSession = useCallback(async (sid: string) => {
    setSessionId(sid); clearResults(); setResolved(new Set()); setActiveTab("chat");
    await fetchSessionMessages(sid).catch(() => []);
    setView("chat");
  }, [clearResults]);

  const send = useCallback(async (txt: string) => {
    if (!txt.trim() || !agent) return;
    let sid = sessionId;
    if (!sid) {
      const ns = await createSession(agent, dwg);
      sid = ns.id; setSessionId(sid); setSessions((p) => [ns, ...p]);
      addMessage({ id: Date.now().toString(), sender: "agent", text: "새 대화가 시작되었습니다." });
    }
    addMessage({ id: Date.now().toString(), sender: "user", text: txt });
    await apiAddMessage(sid, "user", txt);
    setInput(""); setView("chat");
    sendMessage("USER_CHAT", { text: txt });
  }, [sessionId, agent, dwg, sendMessage, addMessage]);

  const pushAgent = (txt: string) => addMessage({ id: Date.now().toString(), sender: "agent", text: txt });

  const startReview = async () => {
    if (reviewing || !sessionId) return;
    setAnalyzing(true); clearResults(); setResolved(new Set()); setActiveTab("chat");
    sendMessage("EXTRACT_DATA", {});
    pushAgent("파이썬 AI 서버에 도면 추출 및 분석을 요청했습니다...");

    try {
      const domainMap: Record<string, string> = { "전기": "elec", "배관": "pipe", "건축": "arch", "소방": "fire" };
      const domainCode = domainMap[agent] || "elec";
      const mode = selectedSpecIds.length > 0 ? "HYBRID" : "KEC_ONLY";

      await agentApi.startReview({
        sessionId,
        domain: domainCode,
        activeObjectIds,
        reviewMode: mode,
        userPrompt: input,
        specDocumentIds: selectedSpecIds
      });
      setInput("");
    } catch (error) {
      pushAgent("분석 요청 중 오류가 발생했습니다.");
      setAnalyzing(false);
    }
  };

  /** ✨ 수정: 수정 승인 시 DB 영구 저장 후 C#에 명령 전달 */
  const approve = async (vid: string) => {
    if (!sessionId) return;
    
    try {
      // 1. 대상 위반 사항 ID 리스트 추출 (전체 승인 대응)
      const fixIds = vid === "ALL" 
        ? violations.map((v: any) => v.violation?.id).filter(Boolean)
        : [vid];

      // 2. 백엔드 DB에 승인 상태 기록 (REST API)
      await agentApi.confirmFixes({
        session_id: sessionId,
        selected_fix_ids: fixIds
      });

      // 3. C# 캐드 화면에 실제 수정 명령 하달 (WebSocket)
      sendMessage("APPROVE_FIX", { violation_id: vid });

      // 4. UI 상태 업데이트
      if (vid === "ALL") {
        setResolved(new Set(violations.map((v: any) => v.violation?.id)));
      } else {
        setResolved((p) => new Set([...p, vid]));
      }
    } catch (error) {
      console.error("승인 처리 중 오류 발생:", error);
      alert("서버에 결과를 저장하는 중 문제가 발생했습니다.");
    }
  };

  const reject = (vid: string) => {
    sendMessage("REJECT_FIX", { violation_id: vid });
    setResolved((p) => new Set([...p, vid]));
  };

  const onKey = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send(input);
    }
  };

  return (
    <div className="h-screen flex flex-col" style={{ background: C.bg, color: C.textPrimary }}>
      {view === "idle" && (
        <div className="flex-1 flex items-center justify-center">
          <div className="text-center">
            <p className="text-[13px] font-medium" style={{ color: C.textSub }}>대기 중</p>
            <div className="mt-6 space-y-1">
              {["전기", "배관", "건축", "소방"].map((id) => (
                <button key={id} onClick={() => openAgent(id, "test.dwg")} className="block w-full py-1 text-[11px]" style={{ color: C.textMuted }}>{id}</button>
              ))}
            </div>
          </div>
        </div>
      )}

      {view === "sessions" && (
        <>
          <Header agent={agent} dwg={dwg} />
          <div className="flex-1 overflow-y-auto p-2 flex flex-col gap-0.5">
            {sessions.map((s) => (
              <button key={s.id} onClick={() => pickSession(s.id)} className="w-full text-left px-3 py-2.5 rounded transition-colors" style={{ borderBottom: `1px solid ${C.borderSubtle}` }}>
                <div className="text-[13px] font-medium">{s.title || "새 대화"}</div>
                <div className="text-[11px]" style={{ color: C.textMuted }}>{s.dwg_filename} | {fmtDate(s.created_at)}</div>
              </button>
            ))}
          </div>
          <InputBar input={input} setInput={setInput} onKey={onKey} onSend={() => send(input)} placeholder="새 대화를 시작하세요..." />
        </>
      )}

      {view === "chat" && (
        <>
          <Header agent={agent} dwg={dwg} onBack={() => setView("sessions")} activeCount={activeObjectIds?.length || 0} />
          <TabBar activeTab={activeTab} onTabChange={setActiveTab} violationCount={violations?.filter((v: any) => v.violation && !resolved.has(v.violation.id)).length || 0} />
          <div className="flex-1 overflow-y-auto">
            {activeTab === "chat" ? (
              <div className="flex flex-col gap-3 px-4 py-4">
                {chat.map((m, i) => <ChatBubble key={i} sender={m.sender as any}>{m.text}</ChatBubble>)}
                <div ref={endRef} />
              </div>
            ) : (
              <ViolationPane violations={violations} resolved={resolved} onApprove={approve} onReject={reject} onZoom={(e: any) => sendMessage("ZOOM_TO_ENTITY", e.bbox)} />
            )}
          </div>
          <div className="shrink-0" style={{ borderTop: `1px solid ${C.border}` }}>
            {agent !== "자유질의" && (
              <div className="px-3 pt-2">
                <button onClick={startReview} disabled={reviewing} className="w-full py-1.5 rounded text-[12px] font-medium transition-all" style={{ border: `1px solid ${reviewing ? C.borderSubtle : C.accent}`, color: reviewing ? C.textMuted : C.accent, background: reviewing ? "transparent" : C.accentDim }}>
                  {reviewing ? "AI 모델 분석 중... ⏳" : activeObjectIds.length > 0 ? `도면 규격 검토 (${activeObjectIds.length}개 객체)` : "도면 규격 검토 (AI)"}
                </button>
              </div>
            )}
            <InputBar input={input} setInput={setInput} onKey={onKey} onSend={() => send(input)} placeholder="메시지를 입력하세요..." />
          </div>
        </>
      )}
    </div>
  );
}

// 공통 UI 컴포넌트 (기존 제공 코드 유지)
function Header({ agent, dwg, onBack, activeCount = 0 }: any) {
  return (
    <header className="flex items-center gap-2 px-3 h-9 shrink-0" style={{ borderBottom: `1px solid ${C.border}`, background: C.panel }}>
      {onBack && <button onClick={onBack} className="text-gray-400">←</button>}
      <span className="text-[13px] font-semibold">{agent} Agent</span>
      {activeCount > 0 && <span className="ml-1 px-1.5 py-0.5 rounded text-[10px] bg-blue-900 text-blue-200">{activeCount} 선택됨</span>}
      {dwg && <span className="ml-auto text-[10px] font-mono text-gray-500">{dwg}</span>}
    </header>
  );
}

function TabBar({ activeTab, onTabChange, violationCount }: any) {
  return (
    <div className="flex border-b border-gray-700 bg-[#252526]">
      {["chat", "violations"].map((tab) => (
        <button key={tab} onClick={() => onTabChange(tab)} className={`px-4 py-2 text-xs relative ${activeTab === tab ? "text-white" : "text-gray-400"}`}>
          {tab === "chat" ? "채팅" : "위반 사항"}
          {tab === "violations" && violationCount > 0 && <span className="ml-1 px-1.5 py-0.5 bg-red-500 text-white rounded text-[10px]">{violationCount}</span>}
          {activeTab === tab && <div className="absolute bottom-0 left-0 w-full h-[2px] bg-blue-500" />}
        </button>
      ))}
    </div>
  );
}

function ViolationPane({ violations, resolved, onApprove, onReject, onZoom }: any) {
  if (!violations || violations.length === 0) return <div className="p-4 text-center text-gray-500 text-sm">검토 결과가 없습니다.</div>;
  return (
    <div className="p-3 space-y-2">
      {violations.map((ent: any, idx: number) => {
        const isRes = resolved.has(ent.violation?.id);
        return (
          <div key={idx} className={`p-3 rounded border border-gray-700 bg-[#2d2d2d] ${isRes ? 'opacity-40' : ''}`}>
            <span className="text-xs font-bold text-red-400 cursor-pointer" onClick={() => onZoom(ent)}>🔍 [줌인] {ent.violation?.rule}</span>
            <p className="text-xs text-gray-300 mt-1">{ent.violation?.description}</p>
            {!isRes && (
              <div className="flex justify-end gap-2 mt-2 pt-2 border-t border-gray-700">
                <button onClick={() => onReject(ent.violation.id)} className="text-xs text-gray-400">무시</button>
                <button onClick={() => onApprove(ent.violation.id)} className="text-xs bg-blue-600 text-white px-2 py-1 rounded">수정 승인</button>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function InputBar({ input, setInput, onKey, onSend, placeholder }: any) {
  return (
    <div className="p-3">
      <div className="flex bg-[#252526] border border-gray-700 rounded p-1">
        <textarea value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={onKey} placeholder={placeholder} className="flex-1 bg-transparent text-sm text-white outline-none" rows={1} />
        <button onClick={onSend} className="text-blue-500 p-1">전송</button>
      </div>
    </div>
  );
}

function ChatBubble({ sender, children }: any) {
  return (
    <div className={`flex ${sender === "user" ? "justify-end" : "gap-2"}`}>
      {sender !== "user" && <div className="w-6 h-6 rounded bg-gray-700 flex items-center justify-center text-[10px]">🤖</div>}
      <div className={`max-w-[85%] px-3 py-2 rounded text-[13px] ${sender === "user" ? "bg-blue-600 text-white" : "text-gray-300"}`}>{children}</div>
    </div>
  );
}