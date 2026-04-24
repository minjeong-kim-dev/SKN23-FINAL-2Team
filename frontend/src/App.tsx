/*
 * File        : frontend/src/App.tsx
 * Author      : 김지우, 김다빈
 * Create      : 2026-03-31
 * Modified    :
 * 2026-04-18 (김지우) : 선택된 객체 수 UI 바인딩 추가
 * 2026-04-18 (김지우) : 수정 승인 시 DB 영구 저장 로직 추가
 * 2026-04-21 (Antigravity) : 부분 추출 및 수정 로직 일관성 개선
 * 2026-04-23 : 채팅 본문 글꼴 축소(12px)
 */

import React, { useState, useEffect, useRef, useCallback } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useSocket, LAST_CAD_SESSION_STORAGE_KEY } from "./hooks/useSocket";
import { useAgentStore, type Message } from "./store/agentStore";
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
import AgentChat from "./components/chat/AgentChat";
import { agentApi } from "./api/agentApi";
import { Zap, Droplets, Building, Flame } from "lucide-react";

// 아이콘 매핑 배열
const agents = [
  { id: "전기", icon: Zap },
  { id: "배관", icon: Droplets },
  { id: "건축", icon: Building },
  { id: "소방", icon: Flame },
];

// AutoCAD 다크 테마 색상 설정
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

type View = "idle" | "sessions" | "chat";
type TabId = "chat" | "violations";

const fmtDate = (iso: string) => {
  const d = new Date(iso);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

function formatTimestamp(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  const now = new Date();
  const yesterday = new Date(now);
  yesterday.setDate(yesterday.getDate() - 1);
  const h = d.getHours();
  const m = String(d.getMinutes()).padStart(2, "0");
  const t = `${h < 12 ? "오전" : "오후"} ${h % 12 || 12}:${m}`;
  if (d.toDateString() === now.toDateString()) return t;
  if (d.toDateString() === yesterday.toDateString()) return `어제 ${t}`;
  return `${d.getMonth() + 1}월 ${d.getDate()}일 ${t}`;
}

function CopyBtn({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      onClick={() => {
        navigator.clipboard.writeText(text).catch(() => {});
        setCopied(true);
        setTimeout(() => setCopied(false), 1800);
      }}
      className="p-1 rounded text-zinc-600 hover:text-zinc-400 hover:bg-zinc-800 transition-all"
      title={copied ? "복사됨" : "복사"}
    >
      {copied ? (
        <svg className="w-3 h-3" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M5 13l4 4L19 7" />
        </svg>
      ) : (
        <svg className="w-3 h-3" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z" />
        </svg>
      )}
    </button>
  );
}

export default function App() {
  const isSpecView = window.location.search.includes("view=spec");
  const isApiView = window.location.search.includes("view=api");

  if (isSpecView)
    return (
      <div className="w-full h-screen" style={{ background: C.bg }}>
        <SpecManagerModal isOpen={true} onClose={() => window.history.back()} />
      </div>
    );
  if (isApiView)
    return (
      <div className="w-full h-screen" style={{ background: C.bg }}>
        <ApiKeyManagerModal
          isOpen={true}
          onClose={() => window.history.back()}
        />
      </div>
    );

  return <ChatApp />;
}

function ChatApp() {
  const { sendMessage, isConnected } = useSocket();
  const {
    messages: chat,
    reviewResults: violations,
    isAnalyzing: reviewing,
    setAnalyzing,
    addMessage,
    setMessages,
    clearResults,
    activeObjectIds,
    selectedSpecIds,
    selectedTempSpecIds,
    setSelectedTempSpecIds,
    cadEvent,
    domainMismatch,
    clearDomainMismatch,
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

  const endRef = useRef<HTMLDivElement>(null);

  const pendingFixCount = (violations as any[]).filter(
    (v) =>
      v?.violation?.id != null &&
      v.violation.id !== "" &&
      !resolved.has(String(v.violation.id)),
  ).length;

  const isApiRegistered = () =>
    localStorage.getItem("skn23_api_key_registered") === "true";

  // CAD_DATA_READY 수신 후 /agent/start 호출에 필요한 파라미터 임시 저장
  const pendingReviewRef = useRef<{
    domain: string;
    mode: "KEC_ONLY" | "HYBRID";
    prompt: string;
  } | null>(null);

  // 위반 결과가 도착하면 위반사항 탭으로 자동 전환
  useEffect(() => {
    if (violations && violations.length > 0) {
      setActiveTab("violations");
    }
  }, [violations]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chat]);

  const openAgent = useCallback(
    async (id: string, file: string) => {
      if (!localStorage.getItem("skn23_api_key_registered")) {
        setShowApiAlert(true);
        return;
      }
      setAgent(id);
      setDwg(file);
      setSessionId("");
      clearResults();
      setResolved(new Set());
      setActiveTab("chat");
      setMessages([
        {
          id: "1",
          sender: "agent",
          text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요.",
          timestamp: new Date().toISOString(),
        },
      ]);
      const list = await fetchSessionList(id).catch(() => []);
      setSessions(list);
      setView("sessions");
    },
    [clearResults, setMessages],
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
        console.log("[App] SESSION_INFO 전송 완료:", orgId, deviceId);
      } else {
        console.warn(
          "[App] SESSION_INFO 전송 불가 — org_id:",
          orgId,
          "device_id:",
          deviceId,
        );
      }
    };

    const handleCSharpMessage = (event: Event) => {
      try {
        const msg = JSON.parse((event as any).data);
        if (msg.action === "OPEN_AGENT")
          openAgent(msg.payload.agent, msg.payload.dwg);
        if (msg.action === "MACHINE_INFO" && msg.payload) {
          localStorage.setItem(
            "skn23_machine_id",
            msg.payload.machine_id || "",
          );
          localStorage.setItem("skn23_hostname", msg.payload.hostname || "");
          localStorage.setItem("skn23_os_user", msg.payload.os_user || "");
          sendSessionInfoToCSharp();
        }
        if (
          msg.action === "TEMP_SPEC_LINK_LOADED" &&
          Array.isArray(msg.payload?.documents)
        ) {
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
            console.log(
              "[App] C# CAD_ANALYZE_COMPLETE -> setCadSessionId:",
              id,
            );
            useAgentStore.getState().setCadSessionId(id);
            try {
              localStorage.setItem(LAST_CAD_SESSION_STORAGE_KEY, id);
            } catch {
              /* noop */
            }
          }
        }
      } catch {}
    };
    if (window.chrome?.webview) {
      window.chrome.webview.addEventListener("message", handleCSharpMessage);
      window.chrome.webview.postMessage(
        JSON.stringify({ action: "REACT_READY" }),
      );

      // REACT_READY 직후 localStorage에 이미 저장된 org_id/device_id를 즉시 C#에 전달
      sendSessionInfoToCSharp();
    }
    return () =>
      window.chrome?.webview?.removeEventListener(
        "message",
        handleCSharpMessage,
      );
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
          dbMessages.map((m) => ({
            id: m.id,
            sender:
              m.role === "agent"
                ? "agent"
                : m.role === "user"
                  ? "user"
                  : "agent",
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
          cadSid = (
            localStorage.getItem(LAST_CAD_SESSION_STORAGE_KEY) || ""
          ).trim();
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

  const pushAgent = (txt: string) =>
    addMessage({ id: Date.now().toString(), sender: "agent", text: txt, timestamp: new Date().toISOString() });

  // CAD_DATA_READY 수신 시 cadEvent.ts가 항상 새 값 → useEffect 항상 재실행
  useEffect(() => {
    if (!cadEvent || !pendingReviewRef.current) return;
    const { domain, mode, prompt } = pendingReviewRef.current;
    pendingReviewRef.current = null;
    // 이미 세션이 열려있으면 기존 세션 유지, 없으면 CAD가 생성한 ID 사용
    const sid = sessionId || cadEvent.sessionId;
    const cadCacheId = cadEvent.sessionId;
    if (!sessionId) setSessionId(sid);
    agentApi
      .startReview({
        sessionId: sid,
        cadCacheId,
        domain,
        activeObjectIds: cadEvent.activeObjectIds, // 최신 추출 데이터 사용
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

  const startReview = () => {
    if (!isApiRegistered()) {
      setShowApiAlert(true);
      return;
    }
    if (reviewing) return;
    const domainMap: Record<string, string> = {
      전기: "elec",
      배관: "pipe",
      건축: "arch",
      소방: "fire",
    };
    const domainCode = domainMap[agent] || "elec";
    const hasSpecs =
      selectedSpecIds.length > 0 || selectedTempSpecIds.length > 0;
    const mode = hasSpecs ? "HYBRID" : "KEC_ONLY";
    const nSel = activeObjectIds?.length || 0;
    const defaultReview =
      nSel > 0
        ? `CAD에서 선택한 ${nSel}개 객체에 대해 시방·규정 위반이 있는지 검토해 주세요.`
        : "도면 전체에 대해 시방·규정 위반을 전수 검토해 주세요.";

    // 파라미터 저장 → CAD_DATA_READY 수신 시 실행됨
    pendingReviewRef.current = {
      domain: domainCode,
      mode,
      prompt: defaultReview,
    };
    setAnalyzing(true);
    clearResults();
    setResolved(new Set());
    setActiveTab("chat");
    sendMessage("EXTRACT_DATA", {});
    pushAgent("파이썬 AI 서버에 도면 추출 및 분석을 요청했습니다...");
  };

  // ── 도메인 불일치: "계속 진행" 핸들러 ──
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

  // ── 도메인 불일치: "재선택" 핸들러 ──
  const handleDomainReselect = () => {
    clearDomainMismatch();
    setShowDomainDropdown(true);
  };

  /** 수정 승인 시 DB 영구 저장 후 C#에 명령 전달 */
  const approve = async (vid: string) => {
    if (!sessionId) return;

    try {
      // 1. 대상 위반 사항 ID 리스트 추출 (전체 승인 대응)
      const fixIds =
        vid === "ALL"
          ? violations
              .map((v: any) =>
                v.violation?.id != null ? String(v.violation.id) : "",
              )
              .filter(Boolean)
          : [vid];

      // 2. 백엔드 DB에 승인 상태 기록 (REST API)
      await agentApi.confirmFixes({
        session_id: sessionId,
        selected_fix_ids: fixIds,
      });

      // 3. C# 캐드 화면에 실제 수정 명령 하달 (WebSocket) — id는 문자열로 통일(C# 매칭)
      sendMessage("APPROVE_FIX", { violation_id: String(vid) });

      // 4. UI 상태 업데이트
      if (vid === "ALL") {
        setResolved(
          new Set(
            violations
              .map((v: any) =>
                v.violation?.id != null ? String(v.violation.id) : "",
              )
              .filter(Boolean),
          ),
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
    setResolved((p) => new Set([...p, String(vid)]));
  };

  const onKey = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send(input);
    }
  };

  return (
    <div
      className="h-screen flex flex-col"
      style={{ background: C.bg, color: C.textPrimary }}
    >
      {/* API 미등록 경고 모달 */}
      {showApiAlert && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center"
          style={{ background: "rgba(0,0,0,0.5)" }}
        >
          <div
            className="rounded-lg shadow-xl px-5 py-4 w-64"
            style={{ background: C.card, border: `1px solid ${C.border}` }}
          >
            <p
              className="text-[13px] font-medium mb-1"
              style={{ color: C.textPrimary }}
            >
              API 키 미등록
            </p>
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
      {/* 삭제 확인 모달 */}
      {deleteTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center"
          style={{ background: "rgba(0,0,0,0.5)" }}
        >
          <div
            className="rounded-lg shadow-xl px-5 py-4 w-56"
            style={{ background: C.card, border: `1px solid ${C.border}` }}
          >
            <p
              className="text-[13px] font-medium mb-1"
              style={{ color: C.textPrimary }}
            >
              대화 삭제
            </p>
            <p className="text-[11px] mb-4" style={{ color: C.textSub }}>
              이 대화를 삭제하시겠습니까?
            </p>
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
                  await deleteSession(id).catch(() => {});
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
      {view === "idle" && (
        <div className="flex-1 flex flex-col items-center justify-center bg-[#1a1a1a] p-6">
          
          <div className="text-center mb-8">
            <h2 className="text-[20px] text-gray-200 tracking-wide">
              대기 중
            </h2>
            <p className="text-[14px] text-gray-500 mt-2">
              작업할 분야를 선택하여 시작하세요
            </p>
          </div>

          <div className="grid grid-cols-2 gap-4 w-full max-w-sm">
            {agents.map(({ id, icon: Icon }) => (
              <button
                key={id}
                onClick={() => openAgent(id, "")}
                className="group flex flex-col items-center justify-center p-6 bg-[#252525] border border-[#333] rounded-xl transition-all duration-200 hover:bg-[#2a2a2a] hover:border-blue-500/50 hover:shadow-lg"
              >
                <Icon className="w-8 h-8 text-gray-500 mb-3 group-hover:text-blue-400 transition-colors" />
                <span className="text-[15px] text-gray-400 group-hover:text-gray-100 transition-colors">
                  {id}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      {view === "sessions" && (
        <>
          <Header
            agent={agent}
            dwg={dwg}
            onAgentChange={(id: string) => openAgent(id, dwg)}
          />
          <div className="flex-1 overflow-y-auto p-2 flex flex-col gap-0.5">
            {sessions.length === 0 && (
              <p
                className="text-center text-[11px] mt-6"
                style={{ color: C.textMuted }}
              >
                이전 대화가 없습니다.
              </p>
            )}
            {sessions.map((s) => (
              <div
                key={s.id}
                className="flex items-center gap-1 rounded"
                style={{ borderBottom: `1px solid ${C.borderSubtle}` }}
              >
                <button
                  onClick={() => pickSession(s.id)}
                  className="flex-1 text-left px-3 py-2.5 min-w-0"
                >
                  <div className="text-[13px] font-medium truncate">
                    {s.title || "새 대화"}
                  </div>
                  <div className="text-[11px]" style={{ color: C.textMuted }}>
                    {s.dwg_filename} | {fmtDate(s.created_at)}
                  </div>
                </button>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    setDeleteTarget(s.id);
                  }}
                  className="shrink-0 px-2 py-1 text-[13px] rounded hover:bg-red-900/30 transition-colors"
                  style={{ color: C.textMuted }}
                  title="대화 삭제"
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
          <InputBar
            input={input}
            setInput={setInput}
            onKey={onKey}
            onSend={() => send(input)}
            placeholder="새 대화를 시작하세요..."
            disabled={!isConnected}
          />
        </>
      )}

      {view === "chat" && (
        <>
          <Header
            agent={agent}
            dwg={dwg}
            onBack={() => {
              setView("sessions");
              setSessionId("");
              setMessages([
                {
                  id: "welcome",
                  sender: "agent",
                  text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요.",
                },
              ]);
              clearResults();
              setResolved(new Set());
            }}
            activeCount={activeObjectIds?.length || 0}
            onAgentChange={(id: string) => openAgent(id, dwg)}
            forceOpen={showDomainDropdown}
            onForceOpenHandled={() => setShowDomainDropdown(false)}
          />
          <TabBar
            activeTab={activeTab}
            onTabChange={setActiveTab}
            reviewPendingCount={pendingFixCount}
          />
          {activeTab === "chat" ? (
            <AgentChat
              onSend={send}
              isConnected={isConnected}
              bottomSlot={
                <>
                  {pendingFixCount > 0 && (
                    <div
                      className="rounded-lg px-3 py-2.5 text-[12px] space-y-2 mb-2"
                      style={{ background: C.accentDim, border: `1px solid ${C.accent}` }}
                    >
                      <p className="leading-relaxed" style={{ color: C.textPrimary }}>
                        <span className="font-semibold" style={{ color: C.accent }}>{pendingFixCount}건</span>의 수정이
                        대기 중입니다. CAD에 반영하려면 <strong>수정 및 검토</strong>에서 승인하세요.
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
                  {agent !== "자유질의" && (
                    <button
                      onClick={startReview}
                      disabled={reviewing}
                      className="w-full py-1.5 rounded text-[12px] font-medium transition-all mb-1"
                      style={{ border: `1px solid ${reviewing ? C.borderSubtle : C.accent}`, color: reviewing ? C.textMuted : C.accent, background: reviewing ? "transparent" : C.accentDim }}
                    >
                      {reviewing ? "AI 모델 분석 중..." : activeObjectIds.length > 0 ? `도면 규격 검토 (${activeObjectIds.length}개 객체)` : "도면 규격 검토 (AI)"}
                    </button>
                  )}
                </>
              }
            >
              {chat.map((m) => (
                <ChatBubble key={m.id} msg={m} />
              ))}
              {/* 도메인 불일치 경고 카드 */}
              {domainMismatch && (
                <div
                  className="rounded-lg px-4 py-3 text-[12px] space-y-2.5"
                  style={{
                    background: "rgba(245,158,11,0.10)",
                    border: "1px solid rgba(245,158,11,0.5)",
                  }}
                >
                  <p
                    className="leading-relaxed font-medium"
                    style={{ color: "#fbbf24" }}
                  >
                    {domainMismatch.message}
                  </p>
                  <p
                    className="text-[11px] leading-relaxed"
                    style={{ color: C.textSub }}
                  >
                    현재 선택:{" "}
                    <strong style={{ color: C.textPrimary }}>
                      {domainMismatch.original_domain_kr}
                    </strong>
                    {" | "}
                    예측:{" "}
                    <strong style={{ color: "#fbbf24" }}>
                      {domainMismatch.predicted_domain_kr}
                      {" "}
                      ({(domainMismatch.probabilities[domainMismatch.predicted_domain] * 100).toFixed(1)}%)
                    </strong>
                  </p>
                  <div className="flex gap-2 pt-0.5">
                    <button
                      type="button"
                      onClick={handleDomainReselect}
                      className="flex-1 py-1.5 rounded text-[12px] font-medium transition-colors"
                      style={{
                        background: C.hover,
                        border: `1px solid ${C.border}`,
                        color: C.textPrimary,
                      }}
                    >
                      재선택
                    </button>
                    <button
                      type="button"
                      onClick={handleDomainContinue}
                      className="flex-1 py-1.5 rounded text-[12px] font-medium transition-colors"
                      style={{ background: C.accent, color: "#fff" }}
                    >
                      계속 진행
                    </button>
                  </div>
                </div>
              )}
              <div ref={endRef} />
            </AgentChat>
          ) : (
            <>
              <div className="flex-1 overflow-y-auto">
                <ViolationPane
                  violations={violations}
                  resolved={resolved}
                  onApprove={approve}
                  onReject={reject}
                  onZoom={(e: any) => sendMessage("ZOOM_TO_ENTITY", { bbox: e.bbox })}
                  onApproveAll={() => approve("ALL")}
                />
              </div>
              <div
                className="shrink-0"
                style={{ borderTop: `1px solid ${C.border}` }}
              >
                <InputBar
                  input={input}
                  setInput={setInput}
                  onKey={onKey}
                  onSend={() => send(input)}
                  placeholder={
                    isConnected ? "메시지를 입력하세요..." : "서버 연결 중..."
                  }
                  disabled={!isConnected}
                />
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}

const AGENTS = ["전기", "배관", "건축", "소방"] as const;

function Header({ agent, dwg, onBack, activeCount = 0, onAgentChange, forceOpen = false, onForceOpenHandled }: any) {
  const [open, setOpen] = React.useState(false);

  React.useEffect(() => {
    if (forceOpen) {
      setOpen(true);
      onForceOpenHandled?.();
    }
  }, [forceOpen, onForceOpenHandled]);
  return (
    <header
      className="relative flex items-center gap-2 px-3 h-9 shrink-0"
      style={{ borderBottom: `1px solid ${C.border}`, background: C.panel }}
    >
      {onBack && (
        <button
          onClick={onBack}
          className="text-gray-400 hover:text-gray-200 transition-colors pr-1"
        >
          ←
        </button>
      )}

      <button
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-1 px-2 py-0.5 rounded transition-colors text-[13px] font-semibold"
        style={{
          background: open ? C.hoverStrong : "transparent",
          color: C.textPrimary,
        }}
      >
        <span>{agent} Agent</span>
        <span className="text-[10px]" style={{ color: C.textMuted }}>
          ▾
        </span>
      </button>

      {activeCount > 0 && (
        <span className="px-1.5 py-0.5 rounded text-[10px] bg-blue-900 text-blue-200">
          {activeCount} 선택됨
        </span>
      )}
      {dwg && (
        <span
          className="ml-auto text-[10px] font-mono"
          style={{ color: C.textMuted }}
        >
          {dwg}
        </span>
      )}

      {open && (
        <>
          <div className="fixed inset-0 z-10" onClick={() => setOpen(false)} />
          <div
            className="absolute top-full left-2 mt-1 z-20 rounded-md overflow-hidden shadow-lg py-1"
            style={{
              background: C.card,
              border: `1px solid ${C.border}`,
              minWidth: 160,
            }}
          >
            <p
              className="px-3 py-1 text-[10px] font-medium"
              style={{ color: C.textMuted }}
            >
              에이전트 선택
            </p>
            {AGENTS.map((id) => (
              <button
                key={id}
                onClick={() => {
                  setOpen(false);
                  onAgentChange?.(id);
                }}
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

function TabBar({
  activeTab,
  onTabChange,
  reviewPendingCount,
}: {
  activeTab: string;
  onTabChange: (t: TabId) => void;
  reviewPendingCount: number;
}) {
  return (
    <div className="flex border-b border-gray-700 bg-[#252526]">
      {(["chat", "violations"] as const).map((tab) => (
        <button
          key={tab}
          onClick={() => onTabChange(tab)}
          className={`px-4 py-2 text-xs relative ${activeTab === tab ? "text-white" : "text-gray-400"}`}
        >
          {tab === "chat" ? "채팅" : "수정 및 검토"}
          {tab === "violations" && reviewPendingCount > 0 && (
            <span className="ml-1 px-1.5 py-0.5 bg-amber-600 text-white rounded text-[10px]">
              {reviewPendingCount}
            </span>
          )}
          {activeTab === tab && (
            <div className="absolute bottom-0 left-0 w-full h-[2px] bg-blue-500" />
          )}
        </button>
      ))}
    </div>
  );
}

function ViolationPane({
  violations,
  resolved,
  onApprove,
  onReject,
  onZoom,
  onApproveAll,
}: {
  violations: any[];
  resolved: Set<string>;
  onApprove: (id: string) => void;
  onReject: (id: string) => void;
  onZoom: (e: any) => void;
  onApproveAll: () => void;
}) {
  if (!violations || violations.length === 0) {
    return (
      <div className="p-4 text-center text-gray-500 text-sm">
        검토·수정 대기 항목이 없습니다.
      </div>
    );
  }

  const list = violations.map((ent, idx) => {
    const rawId = ent.violation?.id;
    const vid = rawId != null && rawId !== "" ? String(rawId) : null;
    const isRes = vid ? resolved.has(vid) : true;
    return { ent, idx, vid, isRes };
  });

  const pending = list.filter((x) => x.vid && !x.isRes);

  return (
    <div className="p-3 space-y-2">
      <p
        className="text-[11px] px-0.5 leading-relaxed"
        style={{ color: C.textSub }}
      >
        아래에서 <strong style={{ color: C.textPrimary }}>수정 승인</strong>을
        누르면 AutoCAD에 반영됩니다. (채팅·검토 공통)
      </p>
      {pending.length > 1 && (
        <div className="flex justify-end pb-1">
          <button
            type="button"
            onClick={onApproveAll}
            className="text-xs font-medium px-3 py-1.5 rounded"
            style={{ background: C.accent, color: "#fff" }}
          >
            전체 승인 ({pending.length}건)
          </button>
        </div>
      )}
      {list.map(({ ent, idx, vid, isRes }) => {
        const v = ent.violation;
        const title =
          v?.rule || v?.description || `항목 ${ent.handle ?? idx + 1}`;
        const canAct = Boolean(vid);
        return (
          <div
            key={`${vid ?? idx}`}
            className={`p-3 rounded border border-gray-700 bg-[#2d2d2d] ${isRes ? "opacity-40" : ""}`}
          >
            <div className="flex items-start justify-between gap-2">
              <span
                className="text-xs font-bold text-amber-400/90 cursor-pointer flex-1 min-w-0"
                onClick={() => onZoom(ent)}
                title="뷰 이동"
              >
                [줌인] {title}
              </span>
              {v?.auto_fix && (
                <span
                  className="shrink-0 text-[10px] px-1.5 py-0.5 rounded"
                  style={{ background: C.accentDim, color: C.accent }}
                >
                  CAD 적용
                </span>
              )}
            </div>
            {v?.description && v.description !== title && (
              <p className="text-xs text-gray-300 mt-1 whitespace-pre-wrap">
                {v.description}
              </p>
            )}
            {v?.rule && !v?.description && (
              <p className="text-xs text-gray-400 mt-1">
                적용 전 내용을 확인한 뒤 승인하세요.
              </p>
            )}
            {!isRes && canAct && (
              <div className="flex justify-end gap-2 mt-2 pt-2 border-t border-gray-700">
                <button
                  type="button"
                  onClick={() => onReject(vid!)}
                  className="text-xs text-gray-400 hover:text-gray-200"
                >
                  무시
                </button>
                <button
                  type="button"
                  onClick={() => onApprove(vid!)}
                  className="text-xs font-medium px-2.5 py-1.5 rounded text-white"
                  style={{ background: C.accent }}
                >
                  수정 승인
                </button>
              </div>
            )}
            {!isRes && !canAct && (
              <p className="text-[10px] text-amber-600/90 mt-2">
                항목 ID가 없어 승인할 수 없습니다. 백엔드 로그를 확인하세요.
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}

function InputBar({
  input,
  setInput,
  onKey,
  onSend,
  placeholder,
  disabled = false,
}: any) {
  return (
    <div className="p-3">
      <div
        className="flex rounded p-1 transition-colors"
        style={{
          background: "#252526",
          border: `1px solid ${disabled ? "#3c3c3c" : "#555"}`,
          opacity: disabled ? 0.6 : 1,
        }}
      >
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKey}
          placeholder={placeholder}
          disabled={disabled}
          className="flex-1 bg-transparent text-[12px] text-white outline-none resize-none"
          rows={1}
        />
        <button
          onClick={onSend}
          disabled={disabled}
          className="p-1 transition-colors"
          style={{
            color: disabled ? "#555" : "#0078d4",
            cursor: disabled ? "not-allowed" : "pointer",
          }}
        >
          전송
        </button>
      </div>
    </div>
  );
}

const chatMdComponents = {
  h1: ({ children }: { children?: React.ReactNode }) => (
    <h1 className="text-[13px] font-bold text-gray-100 mt-3 mb-1 first:mt-0">{children}</h1>
  ),
  h2: ({ children }: { children?: React.ReactNode }) => (
    <h2 className="text-[12px] font-semibold text-gray-100 mt-2.5 mb-1 first:mt-0">{children}</h2>
  ),
  h3: ({ children }: { children?: React.ReactNode }) => (
    <h3 className="text-[12px] font-semibold text-gray-200 mt-2 mb-0.5 first:mt-0">{children}</h3>
  ),
  h4: ({ children }: { children?: React.ReactNode }) => (
    <h4 className="text-[11px] font-semibold text-gray-300 mt-1.5 mb-0.5 first:mt-0">{children}</h4>
  ),
  p: ({ children }: { children?: React.ReactNode }) => (
    <p className="text-[12px] mb-2 last:mb-0 leading-[1.75] text-gray-200">{children}</p>
  ),
  ul: ({ children }: { children?: React.ReactNode }) => (
    <ul className="list-disc pl-4 my-1.5 space-y-0.5 marker:text-zinc-600">{children}</ul>
  ),
  ol: ({ children }: { children?: React.ReactNode }) => (
    <ol className="list-decimal pl-4 my-1.5 space-y-0.5">{children}</ol>
  ),
  li: ({ children }: { children?: React.ReactNode }) => (
    <li className="text-[12px] leading-relaxed text-gray-200">{children}</li>
  ),
  strong: ({ children }: { children?: React.ReactNode }) => (
    <strong className="font-semibold text-gray-100">{children}</strong>
  ),
  em: ({ children }: { children?: React.ReactNode }) => (
    <em className="italic text-zinc-400">{children}</em>
  ),
  hr: () => <hr className="my-2 border-t border-zinc-800" />,
  code: ({ children, className }: any) => (
    <code className={`${className || ""} rounded bg-zinc-800/90 px-1.5 py-0.5 text-[11px] font-mono text-emerald-300 border border-zinc-700/40`}>
      {children}
    </code>
  ),
  pre: ({ children }: { children?: React.ReactNode }) => (
    <pre className="my-2 rounded-lg bg-zinc-900 border border-zinc-800 px-3 py-2.5 overflow-x-auto text-[11px] font-mono leading-relaxed">
      {children}
    </pre>
  ),
  blockquote: ({ children }: { children?: React.ReactNode }) => (
    <blockquote className="border-l-2 border-zinc-700 pl-3 my-1.5 text-zinc-400 italic">{children}</blockquote>
  ),
  a: ({ children, href }: any) => (
    <a href={href} target="_blank" rel="noopener noreferrer" className="text-blue-400 underline underline-offset-2 hover:text-blue-300 transition-colors">
      {children}
    </a>
  ),
  table: ({ children }: { children?: React.ReactNode }) => (
    <div className="my-2 overflow-x-auto">
      <table className="w-full text-[11px] border-collapse">{children}</table>
    </div>
  ),
  th: ({ children }: { children?: React.ReactNode }) => (
    <th className="border border-zinc-700 px-2 py-1.5 text-left font-medium text-gray-200 bg-zinc-800/60">{children}</th>
  ),
  td: ({ children }: { children?: React.ReactNode }) => (
    <td className="border border-zinc-700 px-2 py-1.5 text-gray-300">{children}</td>
  ),
};

/** 타이핑 속도: 전체 텍스트를 최대 1.5초 안에 표시하되 최소 2글자/틱 */
function useTypewriter(fullText: string, enabled: boolean) {
  const charsPerTick = Math.max(2, Math.ceil(fullText.length / 150));
  const [displayed, setDisplayed] = useState(enabled ? "" : fullText);
  const [done, setDone] = useState(!enabled);

  useEffect(() => {
    if (!enabled) return;
    let pos = 0;
    const id = setInterval(() => {
      pos += charsPerTick;
      if (pos >= fullText.length) {
        setDisplayed(fullText);
        setDone(true);
        clearInterval(id);
      } else {
        setDisplayed(fullText.slice(0, pos));
      }
    }, 10);
    return () => clearInterval(id);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return { displayed, done };
}

function ChatBubble({ msg }: { msg: Message }) {
  const timeStr = msg.timestamp ? formatTimestamp(msg.timestamp) : "";
  const { displayed, done } = useTypewriter(msg.text, msg.streaming === true);

  if (msg.sender === "user") {
    return (
      <div className="flex flex-col items-end gap-0.5 group">
        <div className="flex items-end gap-1.5 max-w-[min(88%,28rem)]">
          <div className="opacity-0 group-hover:opacity-100 transition-opacity shrink-0">
            <CopyBtn text={msg.text} />
          </div>
          <div className="rounded-2xl rounded-br-sm px-3 py-2 text-[12px] leading-relaxed text-gray-100 bg-zinc-700/70 border border-zinc-600/30 break-words">
            {msg.text}
          </div>
        </div>
        {timeStr && (
          <span className="text-[10px] text-zinc-600 pr-1">{timeStr}</span>
        )}
      </div>
    );
  }

  return (
    <div className="group flex flex-col gap-1 w-full">
      <div className="relative pr-7">
        <div className="text-[12px] leading-[1.75] text-gray-200 break-words [&>*:first-child]:mt-0 [&>*:last-child]:mb-0">
          <ReactMarkdown remarkPlugins={[remarkGfm]} components={chatMdComponents as any}>
            {displayed}
          </ReactMarkdown>
          {/* 타이핑 커서 */}
          {!done && (
            <span className="inline-block w-0.5 h-3.5 ml-0.5 bg-zinc-400 align-middle animate-[blink_0.8s_step-end_infinite]" />
          )}
        </div>
        {done && (
          <div className="absolute top-0 right-0 opacity-0 group-hover:opacity-100 transition-opacity">
            <CopyBtn text={msg.text} />
          </div>
        )}
      </div>
      {/* 출처: RAG 응답에만 표시 (sources 배열이 있을 때) */}
      {done && msg.sources && msg.sources.length > 0 && (
        <div className="mt-1 pt-1.5 border-t border-zinc-800/80">
          <p className="text-[10px] font-medium text-zinc-600 mb-1">출처</p>
          <div className="flex flex-col gap-0.5">
            {msg.sources.map((s, i) => (
              <span key={i} className="flex items-center gap-1 text-[11px] text-zinc-500">
                <span className="text-zinc-700 shrink-0">›</span>
                {s.url ? (
                  <a href={s.url} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2 hover:text-zinc-300 transition-colors truncate">
                    {s.title}
                  </a>
                ) : (
                  <span className="truncate">{s.title}</span>
                )}
              </span>
            ))}
          </div>
        </div>
      )}
      {done && timeStr && (
        <span className="text-[10px] text-zinc-600">{timeStr}</span>
      )}
    </div>
  );
}