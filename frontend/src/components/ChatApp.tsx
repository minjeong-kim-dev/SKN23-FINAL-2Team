import React, { useState, useEffect, useRef, useCallback } from "react";
import { useSocket, LAST_CAD_SESSION_STORAGE_KEY } from "../hooks/useSocket";
import { useAgentStore } from "../store/agentStore";
import {
  fetchSessionList,
  fetchSessionMessages,
  createSession,
  addMessage as apiAddMessage,
  deleteSession,
  type SessionSummary,
} from "../api/chatApi";
import { agentApi } from "../api/agentApi";
import { C } from "../constants/theme";
import { fmtDate } from "../utils/formatters";

// 하위 UI 컴포넌트 임포트
import AgentSelectGrid from "./chat/AgentSelectGrid";
import ChatStatusStrip from "./chat/ChatStatusStrip";
import ChatMessageRow from "./chat/ChatMessageRow";
import { Header, TabBar, InputBar } from "./chat/ChatLayout";
import { ViolationPane } from "./cad/ViolationReview";
import UnmappedLayersModal from "./cad/UnmappedLayersModal";

type View = "idle" | "sessions" | "chat";
type TabId = "chat" | "violations";

export default function ChatApp() {
  const { sendMessage, isConnected } = useSocket();
  const {
    messages: chat,
    reviewResults: violations,
    isAnalyzing: reviewing,
    setAnalyzing,
    addMessage,
    setMessages,
    clearResults,
    clearCadUnmapped,
    activeObjectIds,
    selectedSpecIds,
    selectedTempSpecIds,
    setSelectedTempSpecIds,
    cadEvent,
    domainMismatch,
    clearDomainMismatch,
    progressLine,
    progressMessage,
    progressClockAnchor,
    setActiveObjectIds,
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
  const [showDomainDropdown, setShowDomainDropdown] = useState(false);
  const [unmappedModalDismissed, setUnmappedModalDismissed] = useState(false);

  const chatScrollRef = useRef<HTMLDivElement>(null);
  const pendingReviewRef = useRef<{
    domain: string;
    mode: "KEC_ONLY" | "HYBRID";
    prompt: string;
  } | null>(null);

  const pendingFixCount = (violations as any[]).filter(
    (v) =>
      v?.violation?.id != null &&
      v.violation.id !== "" &&
      !resolved.has(String(v.violation.id)),
  ).length;

  const isApiRegistered = () => localStorage.getItem("skn23_api_key_registered") === "true";

  useEffect(() => {
    if (violations && violations.length > 0) {
      setActiveTab("violations");
    }
  }, [violations]);

  useEffect(() => {
    if (view !== "chat" || activeTab !== "chat") return;
    const el = chatScrollRef.current;
    if (!el) return;
    const t = requestAnimationFrame(() => {
      el.scrollTop = el.scrollHeight;
    });
    return () => cancelAnimationFrame(t);
  }, [view, activeTab, chat, reviewing, progressLine, progressMessage, progressClockAnchor]);

  useEffect(() => {
    setUnmappedModalDismissed(false);
  }, [cadEvent?.sessionId, cadEvent?.ts, (cadEvent?.unmappedLayers ?? []).join("\u0000")]);

  useEffect(() => {
    if (view === "sessions") {
      setActiveObjectIds([], "full");
    }
  }, [view, setActiveObjectIds]);

  const showUnmappedModal = (cadEvent?.unmappedLayers?.length ?? 0) > 0 && !unmappedModalDismissed;

  const clearReviewUiFully = useCallback(() => {
    clearResults();
    setResolved(new Set());
    setActiveTab("chat");
    if (window.chrome?.webview) {
      try {
        window.chrome.webview.postMessage(JSON.stringify({ action: "CLEAR_CAD_REVIEW" }));
        window.chrome.webview.postMessage(JSON.stringify({ action: "CLEAR_SELECTION_CACHE" }));
      } catch { }
    }
  }, [clearResults]);

  const handleClearSelection = useCallback(() => {
    setActiveObjectIds([], "full");
    if (window.chrome?.webview) {
      try {
        window.chrome.webview.postMessage(JSON.stringify({ action: "CLEAR_SELECTION_CACHE" }));
      } catch { }
    }
  }, [setActiveObjectIds]);

  const openAgent = useCallback(
    async (id: string, file: string) => {
      if (!localStorage.getItem("skn23_api_key_registered")) {
        setShowApiAlert(true);
        return;
      }
      setAgent(id);
      setDwg(file);
      clearReviewUiFully();
      const list = await fetchSessionList(id).catch(() => []);
      setSessions(list);
      const ns = await createSession(id, file).catch(() => null);
      if (ns) {
        setSessionId(ns.id);
        setSessions((p) => [ns, ...p]);
      } else {
        setSessionId("");
      }
      setMessages([{ id: "1", sender: "agent", text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요." }]);
      setView("chat");
    },
    [clearReviewUiFully, setMessages],
  );

  useEffect(() => {
    const sendSessionInfoToCSharp = () => {
      const orgId = localStorage.getItem("skn23_org_id") || "";
      const deviceId = localStorage.getItem("skn23_device_id") || "";
      if (orgId && deviceId && window.chrome?.webview) {
        window.chrome.webview.postMessage(
          JSON.stringify({
            action: "SESSION_INFO",
            payload: { org_id: orgId, device_id: deviceId },
          }),
        );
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
        if (msg.action === "CAD_ANALYZE_COMPLETE" && msg.session_id) {
          const id = String(msg.session_id).trim();
          if (id) {
            useAgentStore.getState().setCadSessionId(id, []);
            try { localStorage.setItem(LAST_CAD_SESSION_STORAGE_KEY, id); } catch { }
          }
        }
        if (msg.action === "CLEAR_REVIEW_UI") {
          useAgentStore.getState().clearResults();
          setResolved(new Set());
          setActiveTab("chat");
        }
        if (msg.action === "CAD_SELECTION_CHANGED") {
          const ids: string[] = Array.isArray(msg.payload?.active_object_ids)
            ? msg.payload.active_object_ids
            : Array.isArray(msg.payload?.handles)
            ? msg.payload.handles
            : [];
          useAgentStore.getState().setActiveObjectIds(ids, "focus");
        }
      } catch { }
    };

    if (window.chrome?.webview) {
      window.chrome.webview.addEventListener("message", handleCSharpMessage);
      window.chrome.webview.postMessage(JSON.stringify({ action: "REACT_READY" }));
      sendSessionInfoToCSharp();
    }
    return () => window.chrome?.webview?.removeEventListener("message", handleCSharpMessage);
  }, [openAgent, setSelectedTempSpecIds]);

  const pickSession = useCallback(
    async (sid: string) => {
      setSessionId(sid);
      clearResults();
      setResolved(new Set());
      setActiveTab("chat");
      const dbMessages = await fetchSessionMessages(sid).catch(() => []);
      if (dbMessages.length > 0) {
        setMessages(
          dbMessages
            .filter((m) => (m.role as string) !== "system") 
            .map((m) => ({
              id: m.id,
              sender: m.role === "user" ? "user" : "agent",
              text: m.content,
              timestamp: m.created_at,
            })),
        );
      } else {
        setMessages([
          {
            id: "1",
            sender: "agent",
            text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요.",
            timestamp: new Date().toISOString(),
          },
        ]);
      }
      setView("chat");
    },
    [clearResults, setMessages],
  );

  const send = useCallback(
    async (txt: string) => {
      if (!isApiRegistered()) {
        setShowApiAlert(true);
        return;
      }
      if (!txt.trim() || !agent || !isConnected) return;
      let sid = sessionId;
      if (!sid) {
        const ns = await createSession(agent, dwg);
        sid = ns.id;
        setSessionId(sid);
        setSessions((p) => [ns, ...p]);
        addMessage({
          id: Date.now().toString(),
          sender: "agent",
          text: "새 대화가 시작되었습니다.",
          timestamp: new Date().toISOString(),
        });
      }
      addMessage({ id: Date.now().toString(), sender: "user", text: txt, timestamp: new Date().toISOString() });
      await apiAddMessage(sid, "user", txt);
      setInput("");
      setView("chat");

      const domainMap: Record<string, string> = {
        전기: "elec",
        배관: "pipe",
        건축: "arch",
        소방: "fire",
      };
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
        cad_session_id: cadSid,
      });
    },
    [
      sessionId,
      agent,
      dwg,
      isConnected,
      sendMessage,
      addMessage,
      activeObjectIds,
      cadEvent?.sessionId,
    ],
  );

  const pushAgent = (txt: string) => {
    addMessage({ id: Date.now().toString(), sender: "agent", text: txt, timestamp: new Date().toISOString() });
  };

  useEffect(() => {
    if (!cadEvent || !pendingReviewRef.current) return;
    const { domain, mode, prompt } = pendingReviewRef.current;
    pendingReviewRef.current = null;
    const sid = sessionId || cadEvent.sessionId;
    const cadCacheId = cadEvent.sessionId;
    if (!sessionId) setSessionId(sid);
    agentApi
      .startReview({
        sessionId: sid,
        cadCacheId,
        domain,
        activeObjectIds: activeObjectIds,
        reviewMode: mode,
        userPrompt: prompt,
        specDocumentIds: selectedSpecIds,
        tempSpecIds: selectedTempSpecIds,
        orgId: localStorage.getItem("skn23_org_id") || "",
      })
      .catch(() => {
        pushAgent("분석 요청 중 오류가 발생했습니다.");
        setAnalyzing(false);
      });
  }, [
    cadEvent,
    sessionId,
    activeObjectIds,
    selectedSpecIds,
    selectedTempSpecIds,
    setAnalyzing,
  ]);

  const runDrawReviewExtract = () => {
    const domainMap: Record<string, string> = {
      전기: "elec",
      배관: "pipe",
      건축: "arch",
      소방: "fire",
    };
    const domainCode = domainMap[agent] || "elec";
    const hasSpecs = selectedSpecIds.length > 0 || selectedTempSpecIds.length > 0;
    const mode = hasSpecs ? "HYBRID" : "KEC_ONLY";
    const nSel = activeObjectIds?.length || 0;
    const defaultReview =
      nSel > 0
        ? `CAD에서 선택한 ${nSel}개 객체에 대해 시방·규정 위반이 있는지 검토해 주세요.`
        : "도면 전체에 대해 시방·규정 위반을 전수 검토해 주세요.";

    pendingReviewRef.current = {
      domain: domainCode,
      mode,
      prompt: defaultReview,
    };
    setAnalyzing(true);
    clearResults();
    setResolved(new Set());
    setActiveTab("chat");
    if (window.chrome?.webview) {
      try {
        window.chrome.webview.postMessage(JSON.stringify({ action: "CLEAR_CAD_REVIEW" }));
      } catch { }
    }
    sendMessage("EXTRACT_DATA", { domain: domainCode });
    pushAgent("파이썬 AI 서버에 도면 추출 및 분석을 요청했습니다...");
  };

  const handleDomainContinue = () => {
    if (!domainMismatch) return;
    clearDomainMismatch();
    setAnalyzing(true);
    pushAgent(`${domainMismatch.original_domain_kr} 에이전트로 계속 진행합니다...`);

    const sid = sessionId || (cadEvent?.sessionId ?? "");
    const cadCacheId = cadEvent?.sessionId || sid;
    agentApi
      .confirmReview({
        sessionId: sid,
        cadCacheId,
        domain: domainMismatch.original_domain,
        activeObjectIds,
        reviewMode: (selectedSpecIds.length > 0 || selectedTempSpecIds.length > 0) ? "HYBRID" : "KEC_ONLY",
        specDocumentIds: selectedSpecIds,
        tempSpecIds: selectedTempSpecIds,
        orgId: localStorage.getItem("skn23_org_id") || "",
      })
      .catch(() => {
        pushAgent("분석 요청 중 오류가 발생했습니다.");
        setAnalyzing(false);
      });
  };

  const handleDomainReselect = () => {
    clearDomainMismatch();
    setShowDomainDropdown(true);
  };

  const newSession = async () => {
    if (!isApiRegistered()) { setShowApiAlert(true); return; }
    if (!agent || agent === "자유질의") return;
    const ns = await createSession(agent, dwg);
    setSessionId(ns.id);
    setSessions((p) => [ns, ...p]);
    clearReviewUiFully();
    setMessages([{ id: "1", sender: "agent", text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요." }]);
    setView("chat");
  };

  const newSessionAndStartReview = async () => {
    if (!isApiRegistered()) { setShowApiAlert(true); return; }
    if (reviewing) return;
    if (!isConnected) return;
    if (!agent || agent === "자유질의") return;
    const ns = await createSession(agent, dwg);
    setSessionId(ns.id);
    setSessions((p) => [ns, ...p]);
    clearReviewUiFully();
    setMessages([{ id: "1", sender: "agent", text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요." }]);
    setView("chat");
    runDrawReviewExtract();
  };

  const startReview = async (fromListSessionId?: string) => {
    if (!isApiRegistered()) { setShowApiAlert(true); return; }
    if (reviewing) return;
    if (typeof fromListSessionId === "string" && fromListSessionId) {
      setSessionId(fromListSessionId);
      const dbMessages = await fetchSessionMessages(fromListSessionId).catch(() => []);
      if (dbMessages.length > 0) {
        setMessages(
          dbMessages
            .filter((m) => (m.role as string) !== "system") 
            .map((m) => ({
              id: m.id,
              ts: new Date(m.created_at).getTime(),
              sender: m.role === "user" ? "user" : "agent",
              text: m.content,
            }))
        );
      } else {
        setMessages([{ id: "1", sender: "agent", text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요." }]);
      }
      setView("chat");
    }
    runDrawReviewExtract();
  };

  const approve = async (vid: string) => {
    if (!sessionId) return;
    try {
      const fixIds =
        vid === "ALL"
          ? violations
            .map((v: any) => (v.violation?.id != null ? String(v.violation.id) : ""))
            .filter(Boolean)
          : [vid];

      await agentApi.confirmFixes({ session_id: sessionId, selected_fix_ids: fixIds });
      sendMessage("APPROVE_FIX", { violation_id: String(vid) });

      if (vid === "ALL") {
        setResolved(
          new Set(
            violations.map((v: any) => (v.violation?.id != null ? String(v.violation.id) : "")).filter(Boolean)
          )
        );
      } else {
        setResolved((p) => new Set([...p, String(vid)]));
      }
    } catch (error) {
      console.error("승인 처리 중 오류 발생:", error);
      alert("서버에 결과를 저장하는 중 문제가 발생했습니다.");
    }
  };

  const reject = (vid: string) => {
    sendMessage("REJECT_FIX", { violation_id: String(vid) });
    if (vid === "ALL") {
      setResolved(
        new Set(
          violations
            .map((v: { violation?: { id?: string } }) => (v.violation?.id != null ? String(v.violation.id) : ""))
            .filter(Boolean)
        )
      );
    } else {
      setResolved((p) => new Set([...p, String(vid)]));
    }
  };

  const onKey = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send(input);
    }
  };

  return (
    <div className="h-screen flex flex-col" style={{ background: C.bg, color: C.textPrimary }}>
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
              >
                확인
              </button>
            </div>
          </div>
        </div>
      )}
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
              >
                취소
              </button>
              <button
                onClick={async () => {
                  const id = deleteTarget;
                  setDeleteTarget(null);
                  await deleteSession(id).catch(() => { });
                  setSessions((prev) => prev.filter((x) => x.id !== id));
                }}
                className="px-3 py-1 rounded text-[12px] font-medium transition-colors"
                style={{ background: "#c0392b", color: "#fff" }}
              >
                삭제
              </button>
            </div>
          </div>
        </div>
      )}

      <UnmappedLayersModal
        open={showUnmappedModal}
        onClose={() => setUnmappedModalDismissed(true)}
        layerNames={cadEvent?.unmappedLayers || []}
        onSaved={() => {
          clearCadUnmapped();
          addMessage({
            id: Date.now().toString(),
            sender: "agent",
            text: "선택하신 레이어·블록명 매핑을 저장했습니다. 다음 도면 추출·검토부터 적용됩니다.",
          });
        }}
      />

      {view === "idle" && (
        <div className="flex min-h-0 flex-1 flex-col p-2 sm:p-3">
          <p className="mb-1.5 shrink-0 text-center text-[12px] font-medium sm:mb-2" style={{ color: C.textSub }}>
            에이전트를 선택하세요
          </p>
          <div className="min-h-0 flex-1">
            <AgentSelectGrid selectedId="" onPick={(id) => void openAgent(id, "")} variant="idle" />
          </div>
        </div>
      )}

      {view === "sessions" && (
        <div className="flex flex-col flex-1 overflow-hidden">
          <Header
            agent={agent}
            dwg={dwg}
            activeCount={activeObjectIds?.length || 0}
            onAgentChange={(id: string) => openAgent(id, dwg)}
            onClearSelection={handleClearSelection}
          />
          <div className="flex-1 overflow-y-auto p-2 flex flex-col gap-0.5">
            {sessions.length === 0 && (
              <p className="text-center text-[11px] mt-6" style={{ color: C.textMuted }}>이전 대화가 없습니다.</p>
            )}
            {sessions.map((s) => (
              <div key={s.id} className="flex items-center gap-1 rounded" style={{ borderBottom: `1px solid ${C.borderSubtle}` }}>
                <button type="button" onClick={() => void pickSession(s.id)} className="min-w-0 flex-1 px-3 py-2.5 text-left">
                  <div className="text-[13px] font-medium truncate" title={s.title || "새 대화"}>
                    {s.title || "새 대화"}
                  </div>
                  <div className="text-[11px]" style={{ color: C.textMuted }}>{s.dwg_filename} | {fmtDate(s.created_at)}</div>
                </button>
                <button
                  type="button"
                  onClick={(e) => { e.stopPropagation(); setDeleteTarget(s.id); }}
                  className="shrink-0 px-2 py-1 text-[13px] rounded hover:bg-red-900/30 transition-colors"
                  style={{ color: C.textMuted }}
                  title="대화 삭제"
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
          <div className="shrink-0" style={{ borderTop: `1px solid ${C.border}` }}>
            {agent !== "자유질의" && (
              <div className="px-3 pt-2 flex gap-2">
                <button
                  type="button"
                  onClick={() => void newSession()}
                  className="flex-1 py-1.5 rounded text-[12px] font-medium transition-all"
                  style={{
                    border: `1px solid ${C.border}`,
                    color: C.textSub,
                    background: "transparent",
                  }}
                >
                  새 채팅
                </button>
                <button
                  type="button"
                  onClick={() => void newSessionAndStartReview()}
                  disabled={reviewing || !isConnected}
                  className="flex-[2] py-1.5 rounded text-[12px] font-medium transition-all"
                  style={{
                    border: `1px solid ${reviewing || !isConnected ? C.borderSubtle : C.accent}`,
                    color: reviewing || !isConnected ? C.textMuted : C.accent,
                    background: reviewing || !isConnected ? "transparent" : C.accentDim,
                  }}
                >
                  {reviewing ? "AI 모델 분석 중..." : activeObjectIds.length > 0 ? `도면 규격 검토 (${activeObjectIds.length}개 객체)` : "도면 규격 검토 (AI)"}
                </button>
              </div>
            )}
            <InputBar input={input} setInput={setInput} onKey={onKey} onSend={() => send(input)} placeholder="새 대화를 시작하세요..." disabled={!isConnected} />
          </div>
        </div>
      )}

      {view === "chat" && (
        <div className="flex flex-1 flex-col overflow-hidden">
          <Header
            agent={agent}
            dwg={dwg}
            onShowList={async () => {
              setView("sessions");
              setSessionId("");
              clearReviewUiFully();
              if (agent) {
                const list = await fetchSessionList(agent).catch(() => []);
                setSessions(list);
              }
            }}
            onNewChat={() => void newSession()}
            activeCount={activeObjectIds?.length || 0}
            onAgentChange={(id: string) => openAgent(id, dwg)}
            forceOpen={showDomainDropdown}
            onForceOpenHandled={() => setShowDomainDropdown(false)}
            onClearSelection={handleClearSelection}
          />
          <TabBar 
            activeTab={activeTab} 
            onTabChange={setActiveTab} 
            reviewPendingCount={pendingFixCount} 
            rightContent={
              activeTab === "violations" && pendingFixCount > 0 ? (
                <>
                  <button 
                    onClick={() => reject("ALL")} 
                    className="text-[10px] px-2 py-1 rounded hover:bg-red-900/30 transition-colors" 
                    style={{ color: "#fca5a5", border: "1px solid rgba(248,113,113,0.3)" }}
                  >
                    전체 무시
                  </button>
                  <button 
                    onClick={() => approve("ALL")} 
                    className="text-[10px] font-bold px-2.5 py-1 rounded transition-transform active:scale-95" 
                    style={{ background: C.accent, color: "#fff" }}
                  >
                    모두 승인
                  </button>
                </>
              ) : null
            }
          />
          <div ref={chatScrollRef} className="flex-1 overflow-y-auto min-h-0">
            {activeTab === "chat" ? (
              <div className="flex flex-col gap-3 px-4 py-3 max-w-2xl w-full mx-auto">
                {pendingFixCount > 0 && (
                  <div className="rounded-lg px-3 py-2.5 text-[12px] space-y-2" style={{ background: C.accentDim, border: `1px solid ${C.accent}` }}>
                    <p className="leading-relaxed" style={{ color: C.textPrimary }}>
                      <span className="font-semibold" style={{ color: C.accent }}>{pendingFixCount}건</span>의 수정이 대기 중입니다. CAD에 반영하려면 <strong>수정 및 검토</strong>에서 승인하세요.
                    </p>
                    <button
                      type="button"
                      onClick={() => setActiveTab("violations")}
                      className="w-full py-1.5 rounded text-[12px] font-medium transition-colors"
                      style={{ background: C.accent, color: "#fff" }}
                    >
                      수정 및 검토로 이동
                    </button>
                  </div>
                )}
                {chat.map((m, i) => (
                  <ChatMessageRow key={`${m.id}-${i}`} message={m} />
                ))}
                {reviewing && (
                  <div className="px-3 pt-2 pb-1" aria-live="polite">
                    <ChatStatusStrip agentName={agent} />
                  </div>
                )}
                {domainMismatch && (
                  <div className="rounded-lg px-4 py-3 text-[12px] space-y-2.5" style={{ background: "rgba(245,158,11,0.10)", border: "1px solid rgba(245,158,11,0.5)" }}>
                    <p className="leading-relaxed font-medium" style={{ color: "#fbbf24" }}>{domainMismatch.message}</p>
                    <p className="text-[11px] leading-relaxed" style={{ color: C.textSub }}>
                      현재 선택: <strong style={{ color: C.textPrimary }}>{domainMismatch.original_domain_kr}</strong>{" | "}
                      예측: <strong style={{ color: "#fbbf24" }}>{domainMismatch.predicted_domain_kr} ({(domainMismatch.probabilities[domainMismatch.predicted_domain] * 100).toFixed(1)}%)</strong>
                    </p>
                    <div className="flex gap-2 pt-0.5">
                      <button type="button" onClick={handleDomainReselect} className="flex-1 py-1.5 rounded text-[12px] font-medium transition-colors" style={{ background: C.hover, border: `1px solid ${C.border}`, color: C.textPrimary }}>재선택</button>
                      <button type="button" onClick={handleDomainContinue} className="flex-1 py-1.5 rounded text-[12px] font-medium transition-colors" style={{ background: C.accent, color: "#fff" }}>계속 진행</button>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="flex-1 overflow-y-auto">
                <ViolationPane
                  violations={violations}
                  resolved={resolved}
                  onApprove={approve}
                  onReject={reject}
                  onZoom={(e: any) => sendMessage("ZOOM_TO_ENTITY", { handle: e.handle, bbox: e.bbox })}
                  onApproveAll={() => approve("ALL")}
                  onRejectAll={() => reject("ALL")}
                />
              </div>
            )}
          </div>
          <div className="shrink-0" style={{ borderTop: `1px solid ${C.border}` }}>
            {agent !== "자유질의" && (
              <button
                onClick={() => startReview()}
                disabled={reviewing}
                className="w-full py-1.5 text-[12px] font-medium transition-all"
                style={{
                  border: "none",
                  borderBottom: `1px solid ${C.border}`,
                  color: reviewing ? C.textMuted : C.accent,
                  background: reviewing ? "transparent" : C.accentDim,
                  borderRadius: 0,
                }}
              >
                {reviewing ? "AI 모델 분석 중..." : activeObjectIds.length > 0 ? `도면 규격 검토 (${activeObjectIds.length}개 객체)` : "도면 규격 검토 (AI)"}
              </button>
            )}
            <InputBar input={input} setInput={setInput} onKey={onKey} onSend={() => send(input)} placeholder={isConnected ? "메시지를 입력하세요..." : "서버 연결 중..."} disabled={!isConnected} />
          </div>
        </div>
      )}
    </div>
  );
}