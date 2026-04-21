/*
 * File        : frontend/src/App.tsx
 * Author      : 김지우, 김다빈
 * Create      : 2026-03-31
 * Modified    :
 *  2026-04-18 (김지우) : 선택된 객체 수 UI 바인딩 추가
 *  2026-04-18 (김지우) : 수정 승인 시 DB 영구 저장 로직 추가
 *  2026-04-21 (Antigravity) : 부분 추출 및 수정 로직 일관성 개선
 */

import React, { useState, useEffect, useRef, useCallback } from "react";
import { useSocket, LAST_CAD_SESSION_STORAGE_KEY } from "./hooks/useSocket";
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
  const { sendMessage, isConnected } = useSocket();
  const {
    messages: chat, reviewResults: violations, isAnalyzing: reviewing, setAnalyzing,
    addMessage, setMessages, clearResults, activeObjectIds, selectedSpecIds, selectedTempSpecIds,
    setSelectedTempSpecIds, cadEvent,
  } = useAgentStore();

  const [view, setView] = useState<View>("idle");
  const [agent, setAgent] = useState("");
  const [dwg, setDwg] = useState("");
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [sessionId, setSessionId] = useState("");
  const [resolved, setResolved] = useState<Set<string>>(new Set());
  const [input, setInput] = useState("");
  const [activeTab, setActiveTab] = useState<TabId>("chat");
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null);
  const [showApiAlert, setShowApiAlert] = useState(false);

  const isApiRegistered = () => localStorage.getItem("skn23_api_key_registered") === "true";

  const endRef = useRef<HTMLDivElement>(null);
  // CAD_DATA_READY 수신 후 /agent/start 호출에 필요한 파라미터 임시 저장
  const pendingReviewRef = useRef<{ domain: string; mode: 'KEC_ONLY' | 'HYBRID'; prompt: string } | null>(null);

  // 위반 결과가 도착하면 위반사항 탭으로 자동 전환
  useEffect(() => {
    if (violations && violations.length > 0) {
      setActiveTab("violations");
    }
  }, [violations]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chat]);

  const openAgent = useCallback(async (id: string, file: string) => {
    if (!localStorage.getItem("skn23_api_key_registered")) {
      setShowApiAlert(true);
      return;
    }
    setAgent(id); setDwg(file); setSessionId("");
    clearResults(); setResolved(new Set()); setActiveTab("chat");
    setMessages([{ id: "1", sender: "agent", text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요." }]);
    const list = await fetchSessionList(id).catch(() => []);
    setSessions(list);
    setView("sessions");
  }, [clearResults, setMessages]);

  useEffect(() => {
    const sendSessionInfoToCSharp = () => {
      const orgId = localStorage.getItem("skn23_org_id") || "";
      const deviceId = localStorage.getItem("skn23_device_id") || "";
      if (orgId && deviceId && window.chrome?.webview) {
        window.chrome.webview.postMessage(JSON.stringify({
          action: "SESSION_INFO",
          payload: { org_id: orgId, device_id: deviceId },
        }));
        console.log("[App] SESSION_INFO 전송 완료:", orgId, deviceId);
      } else {
        console.warn("[App] SESSION_INFO 전송 불가 — org_id:", orgId, "device_id:", deviceId);
      }
    };

    const handleCSharpMessage = (event: Event) => {
      try {
        const msg = JSON.parse((event as any).data);
        if (msg.action === "OPEN_AGENT") openAgent(msg.payload.agent, msg.payload.dwg);
        if (msg.action === "MACHINE_INFO" && msg.payload) {
          localStorage.setItem("skn23_machine_id", msg.payload.machine_id || "");
          localStorage.setItem("skn23_hostname", msg.payload.hostname || "");
          localStorage.setItem("skn23_os_user", msg.payload.os_user || "");
          sendSessionInfoToCSharp();
        }
        if (msg.action === "TEMP_SPEC_LINK_LOADED" && Array.isArray(msg.payload?.documents)) {
          const org = localStorage.getItem("skn23_org_id") || "";
          const payloadOrg = msg.payload.org_id as string | undefined;
          if (payloadOrg && org && payloadOrg !== org) return;
          const ids = (msg.payload.documents as { temp_document_id?: string }[])
            .map((d) => d.temp_document_id)
            .filter((id): id is string => !!id);
          setSelectedTempSpecIds(ids);
        }
        // C# /analyze 성공 직후 — WS CAD_DATA_READY 미수신 시에도 Redis drawing:{id} 와 채팅 연동
        if (msg.action === "CAD_ANALYZE_COMPLETE" && msg.session_id) {
          const id = String(msg.session_id).trim();
          if (id) {
            console.log("[App] C# CAD_ANALYZE_COMPLETE -> setCadSessionId:", id);
            useAgentStore.getState().setCadSessionId(id);
            try {
              localStorage.setItem(LAST_CAD_SESSION_STORAGE_KEY, id);
            } catch { /* noop */ }
          }
        }
      } catch { }
    };
    if (window.chrome?.webview) {
      window.chrome.webview.addEventListener("message", handleCSharpMessage);
      window.chrome.webview.postMessage(JSON.stringify({ action: "REACT_READY" }));

      // REACT_READY 직후 localStorage에 이미 저장된 org_id/device_id를 즉시 C#에 전달
      sendSessionInfoToCSharp();
    }
    return () => window.chrome?.webview?.removeEventListener("message", handleCSharpMessage);
  }, [openAgent, setSelectedTempSpecIds]);

  const pickSession = useCallback(async (sid: string) => {
    setSessionId(sid); clearResults(); setResolved(new Set()); setActiveTab("chat");
    const dbMessages = await fetchSessionMessages(sid).catch(() => []);
    if (dbMessages.length > 0) {
      setMessages(dbMessages.map((m) => ({
        id: m.id,
        sender: m.role === "agent" ? "agent" : m.role === "user" ? "user" : "agent",
        text: m.content,
      })));
    } else {
      setMessages([{ id: "1", sender: "agent", text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요." }]);
    }
    setView("chat");
  }, [clearResults, setMessages]);

  const send = useCallback(async (txt: string) => {
    if (!isApiRegistered()) { setShowApiAlert(true); return; }
    if (!txt.trim() || !agent || !isConnected) return;
    let sid = sessionId;
    if (!sid) {
      const ns = await createSession(agent, dwg);
      sid = ns.id; setSessionId(sid); setSessions((p) => [ns, ...p]);
      addMessage({ id: Date.now().toString(), sender: "agent", text: "새 대화가 시작되었습니다." });
    }
    addMessage({ id: Date.now().toString(), sender: "user", text: txt });
    await apiAddMessage(sid, "user", txt);
    setInput(""); setView("chat");

    const domainMap: Record<string, string> = { "전기": "elec", "배관": "pipe", "건축": "arch", "소방": "fire" };
    const chatDomain = domainMap[agent] || "pipe";

    let cadSid = (cadEvent?.sessionId || "").trim();
    if (!cadSid) {
      try {
        cadSid = (localStorage.getItem(LAST_CAD_SESSION_STORAGE_KEY) || "").trim();
      } catch {
        cadSid = "";
      }
    }

    sendMessage("USER_CHAT", {
      text: txt,
      domain: chatDomain,
      session_id: sid,
      active_object_ids: activeObjectIds,
      // Redis drawing:{cad_session_id} — 메모리 cadEvent 없을 때 localStorage 백업
      cad_session_id: cadSid,
    });
  }, [sessionId, agent, dwg, isConnected, sendMessage, addMessage, activeObjectIds, cadEvent?.sessionId]);

  const pushAgent = (txt: string) => addMessage({ id: Date.now().toString(), sender: "agent", text: txt });

  // CAD_DATA_READY 수신 시 cadEvent.ts가 항상 새 값 → useEffect 항상 재실행
  useEffect(() => {
    if (!cadEvent || !pendingReviewRef.current) return;
    const { domain, mode, prompt } = pendingReviewRef.current;
    pendingReviewRef.current = null;
    // 이미 세션이 열려있으면 기존 세션 유지, 없으면 CAD가 생성한 ID 사용
    const sid = sessionId || cadEvent.sessionId;
    const cadCacheId = cadEvent.sessionId;
    if (!sessionId) setSessionId(sid);
    agentApi.startReview({
      sessionId: sid,
      cadCacheId,
      domain,
      activeObjectIds,
      reviewMode: mode,
      userPrompt: prompt,
      specDocumentIds: selectedSpecIds,
      tempSpecIds: selectedTempSpecIds,
      orgId: localStorage.getItem("skn23_org_id") || "",
    }).catch(() => {
      pushAgent("분석 요청 중 오류가 발생했습니다.");
      setAnalyzing(false);
    });
  }, [cadEvent, sessionId, activeObjectIds, selectedSpecIds, selectedTempSpecIds, setAnalyzing]); 

  const startReview = () => {
    if (!isApiRegistered()) { setShowApiAlert(true); return; }
    if (reviewing) return;
    const domainMap: Record<string, string> = { "전기": "elec", "배관": "pipe", "건축": "arch", "소방": "fire" };
    const domainCode = domainMap[agent] || "elec";
    const hasSpecs = selectedSpecIds.length > 0 || selectedTempSpecIds.length > 0;
    const mode = hasSpecs ? "HYBRID" : "KEC_ONLY";

    // 파라미터 저장 → CAD_DATA_READY 수신 시 실행됨
    pendingReviewRef.current = { domain: domainCode, mode, prompt: input };
    setAnalyzing(true); clearResults(); setResolved(new Set()); setActiveTab("chat");
    sendMessage("EXTRACT_DATA", {});
    pushAgent("파이썬 AI 서버에 도면 추출 및 분석을 요청했습니다...");
    setInput("");
  };

  /** 수정 승인 시 DB 영구 저장 후 C#에 명령 전달 */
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
      {/* API 미등록 경고 모달 */}
      {showApiAlert && (
        <div className="fixed inset-0 z-50 flex items-center justify-center" style={{ background: "rgba(0,0,0,0.5)" }}>
          <div className="rounded-lg shadow-xl px-5 py-4 w-64" style={{ background: C.card, border: `1px solid ${C.border}` }}>
            <p className="text-[13px] font-medium mb-1" style={{ color: C.textPrimary }}>API 키 미등록</p>
            <p className="text-[11px] mb-4" style={{ color: C.textSub }}>
              에이전트를 사용하려면 먼저 API 키를 등록해야 합니다.{"\n"}
              상단 메뉴 [Agent &gt; API키 관리...]에서 등록해 주세요.
            </p>
            <div className="flex gap-2 justify-end">
              <button
                onClick={() => setShowApiAlert(false)}
                className="px-3 py-1 rounded text-[12px] font-medium transition-colors"
                style={{ background: C.accent, color: "#fff" }}
              >확인</button>
            </div>
          </div>
        </div>
      )}
      {/* 삭제 확인 모달 */}
      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center" style={{ background: "rgba(0,0,0,0.5)" }}>
          <div className="rounded-lg shadow-xl px-5 py-4 w-56" style={{ background: C.card, border: `1px solid ${C.border}` }}>
            <p className="text-[13px] font-medium mb-1" style={{ color: C.textPrimary }}>대화 삭제</p>
            <p className="text-[11px] mb-4" style={{ color: C.textSub }}>이 대화를 삭제하시겠습니까?</p>
            <div className="flex gap-2 justify-end">
              <button
                onClick={() => setDeleteTarget(null)}
                className="px-3 py-1 rounded text-[12px] transition-colors"
                style={{ background: C.hover, color: C.textSub }}
              >취소</button>
              <button
                onClick={async () => {
                  const id = deleteTarget;
                  setDeleteTarget(null);
                  await deleteSession(id).catch(() => { });
                  setSessions((prev) => prev.filter((x) => x.id !== id));
                }}
                className="px-3 py-1 rounded text-[12px] font-medium transition-colors"
                style={{ background: "#c0392b", color: "#fff" }}
              >삭제</button>
            </div>
          </div>
        </div>
      )}
      {view === "idle" && (
        <div className="flex-1 flex items-center justify-center">
          <div className="text-center">
            <p className="text-[13px] font-medium" style={{ color: C.textSub }}>대기 중</p>
            <div className="mt-6 space-y-1">
              {["전기", "배관", "건축", "소방"].map((id) => (
                <button key={id} onClick={() => openAgent(id, "")} className="block w-full py-1 text-[11px]" style={{ color: C.textMuted }}>{id}</button>
              ))}
            </div>
          </div>
        </div>
      )}

      {view === "sessions" && (
        <>
          <Header agent={agent} dwg={dwg} onAgentChange={(id: string) => openAgent(id, dwg)} />
          <div className="flex-1 overflow-y-auto p-2 flex flex-col gap-0.5">
            {sessions.length === 0 && (
              <p className="text-center text-[11px] mt-6" style={{ color: C.textMuted }}>이전 대화가 없습니다.</p>
            )}
            {sessions.map((s) => (
              <div key={s.id} className="flex items-center gap-1 rounded" style={{ borderBottom: `1px solid ${C.borderSubtle}` }}>
                <button onClick={() => pickSession(s.id)} className="flex-1 text-left px-3 py-2.5 min-w-0">
                  <div className="text-[13px] font-medium truncate">{s.title || "새 대화"}</div>
                  <div className="text-[11px]" style={{ color: C.textMuted }}>{s.dwg_filename} | {fmtDate(s.created_at)}</div>
                </button>
                <button
                  onClick={(e) => { e.stopPropagation(); setDeleteTarget(s.id); }}
                  className="shrink-0 px-2 py-1 text-[13px] rounded hover:bg-red-900/30 transition-colors"
                  style={{ color: C.textMuted }}
                  title="대화 삭제"
                >✕</button>
              </div>
            ))}
          </div>
          <InputBar input={input} setInput={setInput} onKey={onKey} onSend={() => send(input)} placeholder="새 대화를 시작하세요..." disabled={!isConnected} />
        </>
      )}

      {view === "chat" && (
        <>
          <Header agent={agent} dwg={dwg} onBack={() => setView("sessions")} activeCount={activeObjectIds?.length || 0} onAgentChange={(id: string) => openAgent(id, dwg)} />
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
                  {reviewing ? "AI 모델 분석 중..." : activeObjectIds.length > 0 ? `도면 규격 검토 (${activeObjectIds.length}개 객체)` : "도면 규격 검토 (AI)"}
                </button>
              </div>
            )}
            <InputBar input={input} setInput={setInput} onKey={onKey} onSend={() => send(input)} placeholder={isConnected ? "메시지를 입력하세요..." : "서버 연결 중..."} disabled={!isConnected} />
          </div>
        </>
      )}
    </div>
  );
}

const AGENTS = ["전기", "배관", "건축", "소방"] as const;

function Header({ agent, dwg, onBack, activeCount = 0, onAgentChange }: any) {
  const [open, setOpen] = React.useState(false);
  return (
    <header className="relative flex items-center gap-2 px-3 h-9 shrink-0" style={{ borderBottom: `1px solid ${C.border}`, background: C.panel }}>
      {onBack && <button onClick={onBack} className="text-gray-400 hover:text-gray-200 transition-colors pr-1">←</button>}

      {/* 에이전트 선택 드롭다운 트리거 */}
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-1 px-2 py-0.5 rounded transition-colors text-[13px] font-semibold"
        style={{ background: open ? C.hoverStrong : "transparent", color: C.textPrimary }}
      >
        <span>{agent} Agent</span>
        <span className="text-[10px]" style={{ color: C.textMuted }}>▾</span>
      </button>

      {activeCount > 0 && <span className="px-1.5 py-0.5 rounded text-[10px] bg-blue-900 text-blue-200">{activeCount} 선택됨</span>}
      {dwg && <span className="ml-auto text-[10px] font-mono" style={{ color: C.textMuted }}>{dwg}</span>}

      {/* 드롭다운 패널 */}
      {open && (
        <>
          {/* 바깥 클릭 닫기 */}
          <div className="fixed inset-0 z-10" onClick={() => setOpen(false)} />
          <div className="absolute top-full left-2 mt-1 z-20 rounded-md overflow-hidden shadow-lg py-1"
            style={{ background: C.card, border: `1px solid ${C.border}`, minWidth: 160 }}>
            <p className="px-3 py-1 text-[10px] font-medium" style={{ color: C.textMuted }}>에이전트 선택</p>
            {AGENTS.map((id) => (
              <button
                key={id}
                onClick={() => { setOpen(false); onAgentChange?.(id); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-[13px] text-left transition-colors"
                style={{
                  background: id === agent ? C.accentDim : "transparent",
                  color: id === agent ? C.accent : C.textPrimary,
                }}
              >
                <span>{id} Agent</span>
                {id === agent && <span className="ml-auto text-[10px]">✓</span>}
              </button>
            ))}
          </div>
        </>
      )}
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
            <span className="text-xs font-bold text-red-400 cursor-pointer" onClick={() => onZoom(ent)}>[줌인] {ent.violation?.rule}</span>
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

function InputBar({ input, setInput, onKey, onSend, placeholder, disabled = false }: any) {
  return (
    <div className="p-3">
      <div className="flex rounded p-1 transition-colors"
        style={{ background: "#252526", border: `1px solid ${disabled ? "#3c3c3c" : "#555"}`, opacity: disabled ? 0.6 : 1 }}>
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKey}
          placeholder={placeholder}
          disabled={disabled}
          className="flex-1 bg-transparent text-sm text-white outline-none resize-none"
          rows={1}
        />
        <button
          onClick={onSend}
          disabled={disabled}
          className="p-1 transition-colors"
          style={{ color: disabled ? "#555" : "#0078d4", cursor: disabled ? "not-allowed" : "pointer" }}
        >전송</button>
      </div>
    </div>
  );
}

function ChatBubble({ sender, children }: any) {
  return (
    <div className={`flex ${sender === "user" ? "justify-end" : "gap-2"}`}>
      {sender !== "user" && <div className="w-6 h-6 rounded bg-gray-700 flex items-center justify-center text-[10px] text-gray-400">A</div>}
      <div className={`max-w-[85%] px-3 py-2 rounded text-[13px] ${sender === "user" ? "bg-blue-600 text-white" : "text-gray-300"}`}>{children}</div>
    </div>
  );
}