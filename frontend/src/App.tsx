/*
 * File        : frontend/src/App.tsx
 * Author      : 김지우, 김다빈
 * Create      : 2026-03-31
 * Modified    : 2026-04-12 (Python WebSocket 아키텍처로 개편)
 * Description : AutoCAD Agent 채팅 UI — AutoCAD 다크 테마 적용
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

// ── AutoCAD 다크 테마 색상 ────────────────────────────────────────
const C = {
  bg: "#1e1e1e",
  panel: "#252526",
  card: "#2d2d2d",
  border: "#3c3c3c",
  borderSubtle: "#333333",
  textPrimary: "#cccccc",
  textSub: "#858585",
  textMuted: "#555555",
  accent: "#0078d4",
  accentHover: "#1084d8",
  accentDim: "rgba(0,120,212,0.15)",
  hover: "rgba(255,255,255,0.04)",
  hoverStrong: "rgba(255,255,255,0.07)",
} as const;

// ── 타입 ──────────────────────────────────────────────────────────
type View = "idle" | "sessions" | "chat";
type TabId = "chat" | "violations";

const fmtDate = (iso: string) => {
  const d = new Date(iso);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

// ══════════════════════════════════════════════════════════════════
//  1. 최상위 라우터 컴포넌트
// ══════════════════════════════════════════════════════════════════
export default function App() {
  const isSpecView = window.location.search.includes("view=spec");
  const isApiView = window.location.search.includes("view=api");

  if (isSpecView) {
    return (
      <div className="w-full h-screen overflow-hidden m-0 p-0 flex flex-col" style={{ background: C.bg }}>
        <SpecManagerModal
          isOpen={true}
          onClose={() => {
            window.history.back();
          }}
        />
      </div>
    );
  }

  if (isApiView) {
    return (
      <div className="w-full h-screen overflow-hidden m-0 p-0 flex flex-col" style={{ background: C.bg }}>
        <ApiKeyManagerModal
          isOpen={true}
          onClose={() => {
            window.history.back();
          }}
        />
      </div>
    );
  }

  return <ChatApp />;
}

// ══════════════════════════════════════════════════════════════════
//  2. 메인 채팅 앱
// ══════════════════════════════════════════════════════════════════
function ChatApp() {
  // ✨ 소켓 및 전역 상태 연결
  const { sendMessage } = useSocket();
  const { 
    messages: chat, 
    reviewResults: violations, 
    isAnalyzing: reviewing, 
    setAnalyzing, 
    addMessage,
    clearResults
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

  // ✨ 위반 사항이 도착하면 자동으로 탭 전환
  useEffect(() => {
    if (violations && violations.length > 0) {
      setActiveTab("violations");
      pushAgent(`${violations.length}건의 규격 위반이 검출되었습니다.`);
    } else if (violations && violations.length === 0 && !reviewing && activeTab === "violations") {
      pushAgent("위반 사항이 검출되지 않았습니다.");
    }
  }, [violations]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chat]);

  // ── 핸들러 ──────────────────────────────────────────────────────
  const openAgent = useCallback(async (id: string, file: string) => {
    setAgent(id);
    setDwg(file);
    setSessionId("");
    clearResults();
    setResolved(new Set());
    setActiveTab("chat");
    const list = await fetchSessionList(id).catch(() => [] as SessionSummary[]);
    setSessions(list);
    setView("sessions");
  }, []);

  // ── WebView2 IPC: C# → React (OPEN_AGENT, SET_THEME) ────────────
  // openAgent 정의 이후에 위치해야 의존성 참조 가능
  useEffect(() => {
    const handleCSharpMessage = (event: Event) => {
      try {
        const msg = JSON.parse((event as any).data);
        if (msg.action === "OPEN_AGENT") {
          openAgent(msg.payload.agent, msg.payload.dwg);
        }
        // SET_THEME: 현재 다크 테마 고정이므로 별도 처리 생략
      } catch {}
    };

    if (window.chrome?.webview) {
      window.chrome.webview.addEventListener("message", handleCSharpMessage);
      // React 마운트 완료 신호 → C#이 OPEN_AGENT 전송 타이밍 잡음
      window.chrome.webview.postMessage(JSON.stringify({ action: "REACT_READY" }));
    }

    return () => {
      window.chrome?.webview?.removeEventListener("message", handleCSharpMessage);
    };
  }, [openAgent]);

  const pickSession = useCallback(async (sid: string) => {
    setSessionId(sid);
    clearResults();
    setResolved(new Set());
    setActiveTab("chat");
    const msgs = await fetchSessionMessages(sid).catch(() => []);
    // 기존 메시지 스토어 갱신 로직 필요시 추가
    setView("chat");
  }, []);

  const delSession = useCallback(async (sid: string, e: React.MouseEvent) => {
    e.stopPropagation();
    await deleteSession(sid);
    setSessions((p) => p.filter((s) => s.id !== sid));
  }, []);

  const send = useCallback(
    async (txt: string) => {
      if (!txt.trim() || !agent) return;
      let sid = sessionId;
      
      if (!sid) {
        const ns = await createSession(agent, dwg);
        sid = ns.id;
        setSessionId(sid);
        setSessions((p) => [ns, ...p]);
        addMessage({ id: Date.now().toString(), sender: "agent", text: "새 대화가 시작되었습니다." });
      }
      
      addMessage({ id: Date.now().toString(), sender: "user", text: txt });
      await apiAddMessage(sid, "user", txt);
      setInput("");
      setView("chat");
      
      // ✨ 파이썬으로 사용자 메시지 전송
      sendMessage("USER_CHAT", { text: txt });
    },
    [sessionId, agent, dwg, sendMessage, addMessage]
  );

  const backToList = useCallback(async () => {
    const list = await fetchSessionList(agent).catch(() => [] as SessionSummary[]);
    setSessions(list);
    setSessionId("");
    clearResults();
    setResolved(new Set());
    setActiveTab("chat");
    setView("sessions");
  }, [agent, clearResults]);

  const pushAgent = (txt: string) => {
    addMessage({ id: Date.now().toString(), sender: "agent", text: txt });
  };

  // ✨ 파이썬에 도면 검토 시작 명령 하달
  const startReview = () => {
    if (reviewing) return;
    setAnalyzing(true);
    clearResults();
    setResolved(new Set());
    setActiveTab("chat");
    
    sendMessage("EXTRACT_DATA", {});
    pushAgent("파이썬 AI 서버에 도면 추출 및 분석을 요청했습니다...");
  };

  // ✨ 클릭 시 C# 캐드로 줌인 명령 전달
  const zoomToEntity = (entity: any) => {
    if (entity.bbox) {
      sendMessage("ZOOM_TO_ENTITY", entity.bbox);
    }
  };

  // ✨ 위반 사항 수정 승인 / 무시
  const approve = (vid: string) => {
    sendMessage("APPROVE_FIX", { violation_id: vid });
    if (vid === "ALL") {
      setResolved(new Set(violations.map((v: any) => v.violation?.id)));
    } else {
      setResolved((p) => new Set([...p, vid]));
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

  // ── 렌더 ────────────────────────────────────────────────────────
  return (
    <div className="h-screen flex flex-col" style={{ background: C.bg, color: C.textPrimary }}>
      {/* ═══ IDLE ═══ */}
      {view === "idle" && (
        <div className="flex-1 flex items-center justify-center">
          <div className="text-center">
            {/* ... 기존 아이콘 로직 ... */}
            <p className="text-[13px] font-medium" style={{ color: C.textSub }}>대기 중</p>
            <p className="text-[12px] mt-1" style={{ color: C.textMuted }}>리본 메뉴에서 에이전트를 선택하세요</p>
            <div className="mt-6 space-y-1">
              <p className="text-[9px] font-mono tracking-widest mb-2" style={{ color: C.textMuted }}>DEV TEST</p>
              {["전기", "배관", "건축", "소방"].map((id) => (
                <button
                  key={id}
                  onClick={() => openAgent(id, "test.dwg")}
                  className="block w-full py-1 text-[11px] transition-colors"
                  style={{ color: C.textMuted }}
                  onMouseEnter={(e) => (e.currentTarget.style.color = C.textPrimary)}
                  onMouseLeave={(e) => (e.currentTarget.style.color = C.textMuted)}
                >
                  {id}
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* ═══ 세션 목록 ═══ */}
      {view === "sessions" && (
        <>
          <Header agent={agent} dwg={dwg} />
          <div className="flex-1 overflow-y-auto">
            {sessions.length === 0 ? (
              <div className="flex items-center justify-center h-full">
                <div className="text-center">
                  <p className="text-[13px]" style={{ color: C.textSub }}>대화 이력이 없습니다</p>
                  <p className="text-[12px] mt-1" style={{ color: C.textMuted }}>아래에 메시지를 입력하여 시작하세요</p>
                </div>
              </div>
            ) : (
              <div className="p-2 flex flex-col gap-0.5">
                {sessions.map((s) => (
                  <button
                    key={s.id}
                    onClick={() => pickSession(s.id)}
                    className="group w-full text-left px-3 py-2.5 rounded flex items-center gap-3 transition-colors"
                    style={{ borderBottom: `1px solid ${C.borderSubtle}` }}
                    onMouseEnter={(e) => (e.currentTarget.style.background = C.hover)}
                    onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
                  >
                    <div className="flex-1 min-w-0">
                      <div className="text-[13px] font-medium truncate" style={{ color: C.textPrimary }}>
                        {s.title || "새 대화"}
                      </div>
                      <div className="flex items-center gap-2 mt-0.5">
                        <span className="text-[11px] truncate" style={{ color: C.textMuted }}>{s.dwg_filename}</span>
                        <span className="text-[11px]" style={{ color: C.textMuted }}>{fmtDate(s.created_at)}</span>
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>
          <InputBar
            input={input}
            setInput={setInput}
            onKey={onKey}
            onSend={() => send(input)}
            placeholder="새 대화를 시작하세요..."
          />
        </>
      )}

      {/* ═══ 채팅 ═══ */}
      {view === "chat" && (
        <>
          <Header agent={agent} dwg={dwg} onBack={backToList} />
          <TabBar
            activeTab={activeTab}
            onTabChange={setActiveTab}
            violationCount={violations?.filter((v: any) => v.violation && !resolved.has(v.violation.id)).length || 0}
          />

          <div className="flex-1 overflow-y-auto">
            {activeTab === "chat" && (
              <div className="flex flex-col gap-3 px-4 py-4 max-w-full">
                {chat.map((m, i) => (
                  <ChatBubble key={i} sender={m.sender as "agent" | "user"}>{m.text}</ChatBubble>
                ))}
                <div ref={endRef} />
              </div>
            )}

            {activeTab === "violations" && (
              <ViolationPane
                violations={violations as any[]}
                resolved={resolved}
                onApprove={approve}
                onReject={reject}
                onZoom={zoomToEntity}
              />
            )}
          </div>

          <div className="shrink-0" style={{ borderTop: `1px solid ${C.border}` }}>
            {agent !== "자유질의" && (
              <div className="px-3 pt-2">
                <button
                  onClick={startReview}
                  disabled={reviewing}
                  className="w-full py-1.5 rounded text-[12px] font-medium transition-all"
                  style={{
                    border: `1px solid ${reviewing ? C.borderSubtle : C.accent}`,
                    color: reviewing ? C.textMuted : C.accent,
                    background: reviewing ? "transparent" : C.accentDim,
                    cursor: reviewing ? "wait" : "pointer",
                  }}
                >
                  {reviewing ? "AI 모델 분석 중... ⏳" : "도면 규격 검토 (AI)"}
                </button>
              </div>
            )}
            <InputBar
              input={input}
              setInput={setInput}
              onKey={onKey}
              onSend={() => send(input)}
              placeholder="메시지를 입력하세요..."
            />
          </div>
        </>
      )}
    </div>
  );
}

// ══════════════════════════════════════════════════════════════════
//  공통 UI 컴포넌트들 (Header, TabBar, InputBar, Bubble, Card 등)
// ══════════════════════════════════════════════════════════════════
function Header({ agent, dwg, onBack }: { agent: string; dwg?: string; onBack?: () => void }) {
  return (
    <header className="flex items-center gap-2 px-3 h-9 shrink-0" style={{ borderBottom: `1px solid ${C.border}`, background: C.panel }}>
      {onBack && (
        <button onClick={onBack} className="w-6 h-6 flex items-center justify-center rounded text-gray-400 hover:text-white">
          ←
        </button>
      )}
      <span className="text-[13px] font-semibold" style={{ color: C.textPrimary }}>{agent}</span>
      <span className="text-[11px]" style={{ color: C.textMuted }}>Agent</span>
      {dwg && <span className="ml-auto text-[10px] font-mono truncate" style={{ color: C.textMuted }}>{dwg}</span>}
    </header>
  );
}

function TabBar({ activeTab, onTabChange, violationCount }: { activeTab: TabId; onTabChange: (t: TabId) => void; violationCount: number }) {
  return (
    <div className="flex shrink-0 border-b border-gray-700 bg-[#252526]">
      {(["chat", "violations"] as TabId[]).map((tab) => (
        <button
          key={tab}
          onClick={() => onTabChange(tab)}
          className={`px-4 py-2 text-xs font-medium relative ${activeTab === tab ? "text-white" : "text-gray-400"}`}
        >
          {tab === "chat" ? "채팅" : "위반 사항"}
          {tab === "violations" && violationCount > 0 && (
            <span className="ml-1.5 px-1.5 py-0.5 bg-red-500 text-white rounded text-[10px]">{violationCount}</span>
          )}
          {activeTab === tab && <div className="absolute bottom-0 left-0 w-full h-[2px] bg-blue-500" />}
        </button>
      ))}
    </div>
  );
}

function ViolationPane({ violations, resolved, onApprove, onReject, onZoom }: any) {
  if (!violations || violations.length === 0) {
    return <div className="p-4 text-center text-gray-500 text-sm">위반 사항이 없습니다. 검토를 실행하세요.</div>;
  }
  return (
    <div className="p-3 space-y-2">
      <div className="flex justify-between items-center mb-2">
        <span className="text-xs text-gray-400">총 {violations.length}건 발견</span>
        <button onClick={() => onApprove("ALL")} className="text-xs text-blue-400 border border-blue-900 px-2 py-1 rounded">전체 승인</button>
      </div>
      {violations.map((ent: any, idx: number) => {
        const isRes = resolved.has(ent.violation?.id);
        return (
          <div key={idx} className={`p-3 rounded border border-gray-700 bg-[#2d2d2d] ${isRes ? 'opacity-40' : ''}`}>
            <div className="flex justify-between">
              <span className="text-xs font-bold text-red-400 cursor-pointer" onClick={() => onZoom(ent)}>🔍 [줌인] {ent.violation?.rule}</span>
            </div>
            <p className="text-xs text-gray-300 mt-1">{ent.violation?.description}</p>
            <p className="text-[11px] text-gray-500 mt-1">ID: {ent.handle} / Layer: {ent.layer}</p>
            
            {!isRes && (
              <div className="flex justify-end gap-2 mt-2 pt-2 border-t border-gray-700">
                <button onClick={() => onReject(ent.violation.id)} className="text-xs text-gray-400 px-2 py-1">무시</button>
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
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKey}
          placeholder={placeholder}
          className="flex-1 bg-transparent text-sm text-white resize-none outline-none p-1"
          rows={1}
        />
        <button onClick={onSend} className="text-blue-500 p-1">전송</button>
      </div>
    </div>
  );
}

function ChatBubble({ sender, children }: { sender: "agent" | "user"; children: React.ReactNode }) {
  if (sender === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] px-3 py-2 rounded text-[13px] bg-blue-600 text-white">{children}</div>
      </div>
    );
  }
  return (
    <div className="flex gap-2">
      <div className="w-6 h-6 rounded bg-gray-700 flex items-center justify-center text-[10px]">🤖</div>
      <div className="flex-1 text-[13px] text-gray-300 pt-0.5">{children}</div>
    </div>
  );
}