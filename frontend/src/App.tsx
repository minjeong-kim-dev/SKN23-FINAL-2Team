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

import React, { useState, useEffect, useRef, useCallback, useMemo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useSocket, LAST_CAD_SESSION_STORAGE_KEY } from "./hooks/useSocket";
import { normalizeChatMarkdown } from "./utils/normalizeChatMarkdown";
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
import UnmappedLayersModal from "./components/cad/UnmappedLayersModal";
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

const AGENT_CARDS = [
  { id: "전기" as const, hint: "배전·배선" },
  { id: "배관" as const, hint: "배관·설비" },
  { id: "건축" as const, hint: "구조·도면" },
  { id: "소방" as const, hint: "소화·피난" },
] as const;

function AgentSelectGrid({
  selectedId,
  onPick,
  variant = "header",
}: {
  selectedId: string;
  onPick: (id: string) => void;
  variant?: "header" | "idle";
}) {
  const isIdle = variant === "idle";
  return (
    <div
      className={isIdle
        ? "grid h-full min-h-0 w-full grid-cols-2 grid-rows-2 gap-2 sm:gap-3 [grid-auto-rows:minmax(0,1fr)]"
        : "grid w-full grid-cols-2 gap-2"
      }>
      {AGENT_CARDS.map((a) => {
        const isSel = a.id === selectedId;
        return (
          <button
            type="button"
            key={a.id}
            onClick={() => onPick(a.id)}
            className={`flex min-h-0 min-w-0 flex-col overflow-hidden rounded-lg text-left transition-colors ${isIdle ? "h-full" : ""}`}
            style={{
              border: `1px solid ${isSel ? C.accent : C.border}`,
              background: isSel ? C.accentDim : C.card,
            }}
          >
            <div
              className={`relative w-full flex-shrink-0 ${isIdle ? "min-h-0 flex-1" : "aspect-[5/4]"}`}
              style={{ background: "#0d0f12", borderBottom: `1px solid ${C.borderSubtle}` }}
              aria-hidden
            >
              {isSel && (
                <span
                  className="absolute right-1.5 top-1.5 rounded px-1 py-px text-[9px] font-semibold"
                  style={{ background: C.accent, color: "#fff" }}
                >✓</span>
              )}
            </div>
            <div className="flex flex-shrink-0 flex-col py-1.5 pl-2 pr-1.5">
              <span className="text-[11px] font-semibold leading-tight sm:text-[12px]" style={{ color: C.textPrimary }}>
                {a.id} Agent
              </span>
              <span className="text-[8px] leading-tight sm:text-[9px]" style={{ color: C.textMuted }}>{a.hint}</span>
            </div>
          </button>
        );
      })}
    </div>
  );
}

const fmtDate = (iso: string) => {
  const d = new Date(iso);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

function getMessageTimeMs(m: { id: string; ts?: number }): number | null {
  if (m.ts != null && m.ts > 0) return m.ts;
  const n = parseInt(m.id, 10);
  if (!Number.isNaN(n) && n >= 1_000_000_000_000) return n;
  return null;
}

function formatMessageWallTime(ms: number) {
  return new Date(ms).toLocaleTimeString("ko-KR", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

const CLIENT_STATUS_ROTATE_MS = 1800;
const CLIENT_LIVE_UI_MS = 100;

/** USER_CHAT 직후 등 서버 파이프라인 문구가 없을 때 — 에이전트·객체 수 맥락으로 한 줄이 순환 */
function useClientStatusLines(agentName: string) {
  const nObj = useAgentStore((s) => s.activeObjectIds?.length ?? 0);
  const mode = useAgentStore((s) => s.extractionMode);
  return useMemo(() => {
    const label = (agentName && agentName !== "자유질의" ? agentName : "도메인") + " Agent";
    const lines: string[] = [
      `${label}(으)로 질의를 보내는 중…`,
      "WebSocket·백엔드로 요청을 전달하는 중…",
    ];
    if (nObj > 0) {
      lines.push(
        `선택한 ${nObj}개 도면 객체·핸들을 반영해 맥락을 구성하는 중…`,
        `${label} 규칙·시방과 대조하는 중…`
      );
    } else {
      lines.push(
        mode === "focus"
          ? "부분(선택) 추출 맥락을 읽는 중…"
          : "도면·세션·규정 맥락을 연결하는 중…"
      );
    }
    lines.push("시방·벡터 DB에서 관련 구절을 찾는 중…", "LLM이 응답을 작성하는 중…");
    return lines;
  }, [agentName, nObj, mode]);
}

/** 채팅 대기(USER_CHAT) + 파이프라인 */
function ChatStatusStrip({ agentName }: { agentName: string }) {
  const reviewing = useAgentStore((s) => s.isAnalyzing);
  const anchor = useAgentStore((s) => s.progressClockAnchor);
  const line = useAgentStore((s) => s.progressLine);
  const legacy = useAgentStore((s) => s.progressMessage);
  const clientLines = useClientStatusLines(agentName);
  const [clientWaitStart, setClientWaitStart] = useState<number | null>(null);
  const [, setUiTick] = useState(0);

  const hasServer = anchor != null || Boolean(line?.message) || (legacy != null && String(legacy).length > 0);

  useEffect(() => {
    if (reviewing && !hasServer) {
      setClientWaitStart((prev) => prev ?? Date.now());
    } else {
      setClientWaitStart(null);
    }
  }, [reviewing, hasServer]);

  useEffect(() => {
    if (!reviewing) return;
    const id = window.setInterval(() => setUiTick((n) => n + 1), CLIENT_LIVE_UI_MS);
    return () => clearInterval(id);
  }, [reviewing]);

  if (!reviewing) return null;

  if (!hasServer) {
    const t0 = clientWaitStart ?? Date.now();
    const stepIdx =
      clientLines.length > 0
        ? Math.floor((Date.now() - t0) / CLIENT_STATUS_ROTATE_MS) % clientLines.length
        : 0;
    const desc = clientLines[stepIdx] ?? "응답을 준비하는 중…";
    const wall = new Date().toLocaleTimeString("ko-KR", {
      hour: "2-digit", minute: "2-digit", hour12: false,
    });
    return (
      <div
        className="flex w-full min-w-0 items-center gap-2 rounded-lg px-2.5 py-2 text-[11px] transition-all"
        style={{ background: "transparent", border: `1px solid ${C.borderSubtle}` }}
        role="status"
        aria-live="polite"
      >
        <div
          className="h-3.5 w-3.5 shrink-0 rounded-full border-2 border-sky-500/80 border-t-transparent animate-spin"
          aria-hidden
        />
        <span className="min-w-0 flex-1 truncate" style={{ color: C.textPrimary }} title={desc}>
          {desc}
        </span>
        <span
          className="shrink-0 border-l pl-2 font-mono text-[9px] tabular-nums"
          style={{ color: C.textMuted, borderColor: C.borderSubtle }}
        >
          {wall}
        </span>
      </div>
    );
  }

  const now = Date.now();
  const wall2 = new Date(now).toLocaleTimeString("ko-KR", {
    hour: "2-digit", minute: "2-digit", hour12: false,
  });
  const desc = line?.message || legacy || "처리 중…";
  const stage = line?.stage;

  return (
    <div
      className="flex w-full min-w-0 items-center gap-2 rounded-lg px-2.5 py-2 text-[11px]"
      style={{ background: "transparent", border: `1px solid ${C.borderSubtle}` }}
      role="status"
      aria-live="polite"
    >
      <div className="h-3.5 w-3.5 shrink-0 rounded-full border-2 border-sky-500/80 border-t-transparent animate-spin" aria-hidden />
      <span className="min-w-0 flex-1 truncate" style={{ color: C.textPrimary }} title={desc}>{desc}</span>
      {stage && (
        <span
          className="max-w-[6rem] shrink-0 truncate rounded px-1.5 py-0.5 text-[9px]"
          style={{ background: C.card, color: C.textSub }}
        >{stage}</span>
      )}
      <span className="shrink-0 border-l pl-2 font-mono text-[9px] tabular-nums" style={{ color: C.textMuted, borderColor: C.borderSubtle }}>{wall2}</span>
    </div>
  );
}

function autoFixTypeOfEntity(ent: any): string {
  return String(ent?.violation?.auto_fix?.type ?? "").trim().toUpperCase();
}

function labelForAutoFixType(ent: any): string | null {
  const t = autoFixTypeOfEntity(ent);
  if (!t) return null;
  const m: Record<string, string> = {
    ATTRIBUTE: "속성",
    LAYER: "레이어",
    TEXT_CONTENT: "텍스트",
    TEXT_HEIGHT: "글자크기",
    COLOR: "색",
    LINETYPE: "선종류",
    LINEWEIGHT: "선두께",
    BLOCK_REPLACE: "블록 교체",
    ROTATE: "회전",
    DYNAMIC_BLOCK_PARAM: "동적블록",
    DELETE: "삭제 제안",
    MOVE: "이동",
    GEOMETRY: "형상 제안",
    SCALE: "배율",
  };
  return m[t] ?? t;
}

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
        navigator.clipboard.writeText(text).catch(() => { });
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
  const apiRegistered = localStorage.getItem("skn23_api_key_registered") === "true";

  if (isApiView) return <div className="w-full h-screen" style={{ background: C.bg }}><ApiKeyManagerModal isOpen={true} onClose={() => window.history.back()} /></div>;

  if (isSpecView) {
    if (!apiRegistered) {
      return (
        <div className="w-full h-screen flex items-center justify-center" style={{ background: C.bg }}>
          <div className="text-center px-6 py-8 rounded-xl" style={{ background: C.card, border: `1px solid ${C.border}`, maxWidth: 320 }}>
            <p className="text-[28px] mb-3">🔑</p>
            <p className="text-[14px] font-semibold mb-2" style={{ color: C.textPrimary }}>API 키 미등록</p>
            <p className="text-[12px] leading-relaxed" style={{ color: C.textSub }}>
              시방서 메뉴를 사용하려면 먼저 API 키를 등록해야 합니다.{"\n"}
              상단 메뉴 <strong>[Agent → API키 관리...]</strong>에서 등록 후 다시 시도하세요.
            </p>
          </div>
        </div>
      );
    }
    return <div className="w-full h-screen" style={{ background: C.bg }}><SpecManagerModal isOpen={true} onClose={() => window.history.back()} /></div>;
  }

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

  const endRef = useRef<HTMLDivElement>(null);

  const pendingFixCount = (violations as any[]).filter(
    (v) =>
      v?.violation?.id != null &&
      v.violation.id !== "" &&
      !resolved.has(String(v.violation.id)),
  ).length;

  const isApiRegistered = () =>
    localStorage.getItem("skn23_api_key_registered") === "true";

  /** 채팅 목록 스크롤 영역 — 최신 메시지로 바로 점프 */
  const chatScrollRef = useRef<HTMLDivElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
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

  // 맨 아래(최신 대화)로 **즉시** 이동 — smooth면 긴 히스토리에서 위→아래로 밀리는 느낌이 남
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

  // 세션 목록 화면에서는 이전 화면의 ‘N개 선택’ 스냅샷을 쓰지 않음 (취소·뒤로가기 후에도 숫자가 남는 현상 방지)
  useEffect(() => {
    if (view === "sessions") {
      setActiveObjectIds([], "full");
    }
  }, [view, setActiveObjectIds]);

  const showUnmappedModal =
    (cadEvent?.unmappedLayers?.length ?? 0) > 0 && !unmappedModalDismissed;

  /** 스토어 검토 결과 + CAD RevCloud·승인 대기(_pendingEntities)까지 비움 */
  const clearReviewUiFully = useCallback(() => {
    clearResults();
    setResolved(new Set());
    setActiveTab("chat");
    if (window.chrome?.webview) {
      try {
        window.chrome.webview.postMessage(JSON.stringify({ action: "CLEAR_CAD_REVIEW" }));
        // C#: 포커스/캐시로 남은 선택 N개 + 추출 시 재사용되지 않게
        window.chrome.webview.postMessage(JSON.stringify({ action: "CLEAR_SELECTION_CACHE" }));
      } catch {
        /* noop */
      }
    }
  }, [clearResults]);

  const handleClearSelection = useCallback(() => {
    setActiveObjectIds([], "full");
    if (window.chrome?.webview) {
      try {
        window.chrome.webview.postMessage(JSON.stringify({ action: "CLEAR_SELECTION_CACHE" }));
      } catch {
        /* noop */
      }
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
      setSessionId("");
      clearReviewUiFully();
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
            useAgentStore.getState().setCadSessionId(id, []);
            try {
              localStorage.setItem(LAST_CAD_SESSION_STORAGE_KEY, id);
            } catch {
              /* noop */
            }
          }
        }
        if (msg.action === "CLEAR_REVIEW_UI") {
          useAgentStore.getState().clearResults();
          setResolved(new Set());
          setActiveTab("chat");
        }
      } catch { }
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

  const pickSession = useCallback(async (sid: string) => {
    setSessionId(sid);
    clearReviewUiFully();
    const dbMessages = await fetchSessionMessages(sid).catch(() => []);
    if (dbMessages.length > 0) {
      setMessages(
        dbMessages.map((m) => ({
          id: m.id,
          ts: new Date(m.created_at).getTime(),
          sender: m.role === "agent" ? "agent" : m.role === "user" ? "user" : "agent",
          text: m.content,
        }))
      );
    } else {
      setMessages([{ id: "1", sender: "agent", text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요." }]);
    }
    setView("chat");
  }, [clearReviewUiFully, setMessages]);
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

  const pushAgent = (txt: string) => {
    const t = Date.now();
    addMessage({ id: `p-${t}`, ts: t, sender: "agent", text: txt });
  };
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

  const runDrawReviewExtract = () => {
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
        window.chrome.webview.postMessage(
          JSON.stringify({ action: "CLEAR_CAD_REVIEW" })
        );
      } catch {
        /* noop */
      }
    }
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

  /** 세션 목록: 새 대화 생성 → 채팅으로 전환 → 곧바로 도면 추출·검토(채팅 하단 버튼과 동일) */
  const newSessionAndStartReview = async () => {
    if (!isApiRegistered()) { setShowApiAlert(true); return; }
    if (reviewing) return;
    if (!isConnected) return;
    if (!agent || agent === "자유질의") return;
    const ns = await createSession(agent, dwg);
    setSessionId(ns.id);
    setSessions((p) => [ns, ...p]);
    setMessages([{ id: "1", sender: "agent", text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요." }]);
    setView("chat");
    runDrawReviewExtract();
  };

  /** @param fromListSessionId — 기존 대화로 전환 후 추출(필요 시 외부에서 호출) */
  const startReview = async (fromListSessionId?: string) => {
    if (!isApiRegistered()) { setShowApiAlert(true); return; }
    if (reviewing) return;
    if (fromListSessionId) {
      setSessionId(fromListSessionId);
      const dbMessages = await fetchSessionMessages(fromListSessionId).catch(() => []);
      if (dbMessages.length > 0) {
        setMessages(
          dbMessages.map((m) => ({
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
    if (vid === "ALL") {
      setResolved(
        new Set(
          violations
            .map((v: { violation?: { id?: string } }) =>
              v.violation?.id != null ? String(v.violation.id) : ""
            )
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
          <p
            className="mb-1.5 shrink-0 text-center text-[12px] font-medium sm:mb-2"
            style={{ color: C.textSub }}
          >
            에이전트를 선택하세요
          </p>
          <div className="min-h-0 flex-1">
            <AgentSelectGrid
              selectedId=""
              onPick={(id) => void openAgent(id, "")}
              variant="idle"
            />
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
                  activeCount={activeObjectIds?.length || 0}
                  onAgentChange={(id: string) => openAgent(id, dwg)}
                  onClearSelection={handleClearSelection}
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
                    <div className="px-3 pt-2">
                      <button
                        type="button"
                        onClick={() => void newSessionAndStartReview()}
                        disabled={reviewing || !isConnected}
                        className="w-full py-1.5 rounded text-[12px] font-medium transition-all"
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
              </>
            )}

            {view === "chat" && (
        <>
                <Header
                  agent={agent}
                  dwg={dwg}
                  onBack={async () => {
                    setView("sessions");
                    setSessionId("");
                    clearResults();
                    setResolved(new Set());
                    setMessages([
                      {
                        id: "welcome",
                        sender: "agent",
                        text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요.",
                      },
                    ]);
                    clearReviewUiFully();
                    if (agent) {
                      const list = await fetchSessionList(agent).catch(() => []);
                      setSessions(list);
                    }
                  }}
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
                />
                <div ref={chatScrollRef} className="flex-1 overflow-y-auto min-h-0">
                  {activeTab === "chat" ? (
                    <div className="flex flex-col gap-3 px-4 py-3 max-w-2xl w-full mx-auto">
                      {pendingFixCount > 0 && (
                        <div
                          className="rounded-lg px-3 py-2.5 text-[12px] space-y-2"
                          style={{
                            background: C.accentDim,
                            border: `1px solid ${C.accent}`,
                          }}
                        >
                          <p
                            className="leading-relaxed"
                            style={{ color: C.textPrimary }}
                          >
                            <span
                              className="font-semibold"
                              style={{ color: C.accent }}
                            >
                              {pendingFixCount}건
                            </span>
                            의 수정이 대기 중입니다. CAD에 반영하려면{" "}
                            <strong>수정 및 검토</strong>에서 승인하세요.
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
                  </div>
                )}
                                <div ref={endRef} />
                              </div>
                            ) : (
                              <ViolationPane
                                violations={violations}
                                resolved={resolved}
                                onApprove={approve}
                                onReject={reject}
                                onZoom={(e: any) => {
                                  const bb = e?.bbox;
                                  if (!bb || typeof bb.x1 !== "number" || typeof bb.y1 !== "number" || typeof bb.x2 !== "number" || typeof bb.y2 !== "number") {
                                    console.warn("[ZOOM] bbox 누락/무효", e);
                                    return;
                                  }
                                  sendMessage("ZOOM_TO_ENTITY", { handle: e?.handle, bbox: { x1: bb.x1, y1: bb.y1, x2: bb.x2, y2: bb.y2 } });
                                }}
                                onApproveAll={() => approve("ALL")}
                                onRejectAll={() => reject("ALL")}
                              />
                            )}
                          </div>
                          <div
                            className="shrink-0"
                            style={{ borderTop: `1px solid ${C.border}` }}
                          >
                            {reviewing && (
                              <div className="px-3 pt-2 pb-1" aria-live="polite">
                                <ChatStatusStrip agentName={agent} />
                              </div>
                            )}
                            {agent !== "자유질의" && (
                              <div className="px-3 pt-2">
                                <button
                                  type="button"
                                  onClick={() => void startReview()}
                                  disabled={reviewing}
                                  className="w-full py-1.5 rounded text-[12px] font-medium transition-all"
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

                  function Header({
                    agent,
                    dwg,
                    onBack,
                    activeCount = 0,
                    onAgentChange,
                    forceOpen = false,
                    onForceOpenHandled,
                    onClearSelection,
}: any) {
  const [open, setOpen] = React.useState(false);

  React.useEffect(() => {
    if (forceOpen) {
                    setOpen(true);
                  onForceOpenHandled?.();
    }
  }, [forceOpen, onForceOpenHandled]);
                  return (
                  <header
                    className="relative z-30 flex h-9 shrink-0 items-center gap-2 px-2 sm:px-3"
                    style={{ borderBottom: `1px solid ${C.border}`, background: C.panel }}
                  >
                    {onBack && (
                      <button
                        type="button"
                        onClick={onBack}
                        className="shrink-0 pr-1 text-gray-400 transition-colors hover:text-gray-200"
                      >
                        ←
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => setOpen((v) => !v)}
                      className="flex min-w-0 max-w-full flex-1 items-center gap-1 rounded px-2 py-0.5 text-left text-[13px] font-semibold transition-colors"
                      style={{
                        background: open ? C.hoverStrong : "transparent",
                        color: C.textPrimary,
                      }}
                    >
                      <span className="truncate">{agent} Agent</span>
                      <span className="shrink-0 text-[10px]" style={{ color: C.textMuted }}>
                        ▾
                      </span>
                    </button>

                    {activeCount > 0 && (
                      <div className="flex items-center rounded bg-blue-900/40 border border-blue-800/60 overflow-hidden">
                        <span className="shrink-0 px-1.5 py-0.5 text-[10px] text-blue-300 font-medium">
                          {activeCount} 선택됨
                        </span>
                        <button
                          type="button"
                          onClick={onClearSelection}
                          className="shrink-0 px-1.5 py-0.5 text-[10px] text-blue-400 hover:bg-blue-800/80 hover:text-white transition-colors"
                          title="선택 객체 초기화"
                        >
                          ✕
                        </button>
                      </div>
                    )}
                    {dwg && (
                      <span
                        className="ml-auto hidden min-w-0 max-w-[40%] truncate text-[10px] font-mono sm:inline"
                        style={{ color: C.textMuted }}
                      >
                        {dwg}
                      </span>
                    )}

                    {open && (
                      <>
                        <div className="fixed inset-0 z-10" onClick={() => setOpen(false)} />
                        <div
                          className="fixed inset-0 z-10"
                          onClick={() => setOpen(false)}
                          aria-hidden
                        />
                        <div
                          className="absolute left-0 right-0 top-full z-20 max-h-[min(85vh,420px)] p-1.5 sm:p-2"
                          style={{ width: "100%", maxWidth: "100vw" }}
                        >
                          <div
                            className="mx-auto w-full max-w-sm overflow-y-auto overflow-x-hidden rounded-lg p-2 shadow-lg"
                            style={{ background: C.card, border: `1px solid ${C.border}` }}
                          >
                            <p
                              className="mb-1.5 text-[10px] font-medium"
                              style={{ color: C.textMuted }}
                            >
                              에이전트 선택 (4)
                            </p>
                            <AgentSelectGrid
                              selectedId={agent}
                              onPick={(id) => {
                                setOpen(false);
                                onAgentChange?.(id);
                              }}
                              variant="header"
                            />
                          </div>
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

                  // ── 위반 상세 모달 ─────────────────────────────────────────────────────────
                  function ViolationDetailModal({ent, onClose, onZoom, onApprove, onReject, resolved}: {
                    ent: any;
  onClose: () => void;
  onZoom: (e: any) => void;
  onApprove: (id: string) => void;
  onReject: (id: string) => void;
                  resolved: Set<string>;
}) {
  const v = ent?.violation;
                    const vid = v?.id != null && v.id !== "" ? String(v.id) : null;
                    const isRes = vid ? resolved.has(vid) : true;
                    const fixLabel = labelForAutoFixType(ent);

                    const severityColors: Record<string, string> = {
                      Critical: "#ef4444",
                    Major: "#f97316",
                    Minor: "#eab308",
  };
                    const sColor = severityColors[v?.severity] || "#9ca3af";

                    return (
                    <div className="fixed inset-0 z-50 flex items-end justify-center sm:items-center" style={{ background: "rgba(0,0,0,0.65)" }} onClick={onClose}>
                      <div
                        className="w-full max-w-sm rounded-t-xl sm:rounded-xl overflow-hidden shadow-2xl"
                        style={{ background: C.card, border: `1px solid ${C.border}`, maxHeight: "80vh", display: "flex", flexDirection: "column" }}
                        onClick={(e) => e.stopPropagation()}
                      >
                        {/* 헤더 */}
                        <div className="flex items-center justify-between px-4 py-3 shrink-0" style={{ borderBottom: `1px solid ${C.border}`, background: C.panel }}>
                          <div className="flex items-center gap-2 min-w-0">
                            {v?.severity && (
                              <span className="shrink-0 text-[10px] font-bold px-1.5 py-0.5 rounded" style={{ background: sColor + "22", color: sColor, border: `1px solid ${sColor}55` }}>
                                {v.severity}
                              </span>
                            )}
                            <span className="text-[13px] font-semibold truncate" style={{ color: C.textPrimary }}>
                              {v?.rule || v?.description || "위반 항목"}
                            </span>
                          </div>
                          <button onClick={onClose} className="shrink-0 ml-2 text-[16px] leading-none" style={{ color: C.textMuted }}>✕</button>
                        </div>

                        {/* 본문 */}
                        <div className="overflow-y-auto px-4 py-3 flex flex-col gap-3" style={{ flex: 1 }}>
                          {/* 엔티티 정보 */}
                          <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px]" style={{ color: C.textSub }}>
                            {ent?.handle && <span>Handle: <code className="text-gray-300">{ent.handle}</code></span>}
                            {ent?.layer && <span>Layer: <code className="text-gray-300">{ent.layer}</code></span>}
                            {ent?.type && <span>Type: <code className="text-gray-300">{ent.type}</code></span>}
                          </div>

                          {/* 설명 */}
                          {v?.description && (
                            <div>
                              <p className="text-[10px] font-medium mb-1" style={{ color: C.textMuted }}>위반 내용</p>
                              <p className="text-[12px] leading-relaxed whitespace-pre-wrap" style={{ color: C.textPrimary }}>{v.description}</p>
                            </div>
                          )}

                          {/* 조치 제안 */}
                          {v?.suggestion && (
                            <div className="rounded-md px-3 py-2" style={{ background: "rgba(0,120,212,0.08)", border: `1px solid ${C.accent}44` }}>
                              <p className="text-[10px] font-medium mb-1" style={{ color: C.accent }}>권고 조치</p>
                              <p className="text-[12px] leading-relaxed whitespace-pre-wrap" style={{ color: "#93c5fd" }}>{v.suggestion}</p>
                            </div>
                          )}

                          {/* 자동 수정 정보 */}
                          {v?.auto_fix && (
                            <div className="rounded-md px-3 py-2" style={{ background: "rgba(255,255,255,0.03)", border: `1px solid ${C.border}` }}>
                              <p className="text-[10px] font-medium mb-1" style={{ color: C.textMuted }}>자동 수정</p>
                              <div className="flex items-center gap-2">
                                {fixLabel && (
                                  <span className="text-[11px] px-1.5 py-0.5 rounded border" style={{ border: `1px solid ${C.border}`, color: C.textSub }}>{fixLabel}</span>
                                )}
                                <span className="text-[11px]" style={{ color: C.textSub }}>
                                  {v.auto_fix.type === "MOVE" && "이동 미리보기 (원본 유지, 빨간 복사본 생성)"}
                                  {v.auto_fix.type === "ROTATE" && "회전 미리보기 (원본 유지, 빨간 복사본 생성)"}
                                  {v.auto_fix.type === "DELETE" && "삭제 제안 (원본 유지, 확인 후 수동 삭제)"}
                                  {!["MOVE", "ROTATE", "DELETE"].includes(v.auto_fix.type || "") && "승인 시 CAD에 즉시 반영"}
                                </span>
                              </div>
                            </div>
                          )}
                        </div>

                        {/* 액션 버튼 */}
                        <div className="shrink-0 px-4 py-3 flex gap-2" style={{ borderTop: `1px solid ${C.border}` }}>
                          <button
                            type="button"
                            onClick={() => { onZoom(ent); onClose(); }}
                            className="flex-1 py-2 rounded text-[12px] font-medium transition-colors"
                            style={{ background: C.hover, color: C.textPrimary, border: `1px solid ${C.border}` }}
                          >
                            줌인
                          </button>
                          {!isRes && vid && (
                            <>
                              <button type="button" onClick={() => { onReject(vid); onClose(); }} className="py-2 px-3 rounded text-[12px]" style={{ color: C.textSub }}>무시</button>
                              <button
                                type="button"
                                onClick={() => { onApprove(vid); onClose(); }}
                                className="flex-1 py-2 rounded text-[12px] font-medium"
                                style={{ background: C.accent, color: "#fff" }}
                              >
                                승인
                              </button>
                            </>
                          )}
                          {(isRes || !vid) && (
                            <span className="flex-1 py-2 text-center text-[11px]" style={{ color: C.textMuted }}>
                              {isRes ? "처리 완료" : "승인 불가 (ID 없음)"}
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                    );
}

                    // ── 위반 목록 패널 ───────────────────────────────────────────────────────────
                    function ViolationPane({
                      violations,
                      resolved,
                      onApprove,
                      onReject,
                      onZoom,
                      onApproveAll,
                      onRejectAll,
}: {
                      violations: any[];
                    resolved: Set<string>;
  onApprove: (id: string) => void;
  onReject: (id: string) => void;
  onZoom: (e: any) => void;
  onApproveAll: () => void;
  onRejectAll: () => void;
}) {
  const [detailEnt, setDetailEnt] = useState<any>(null);

                        if (!violations || violations.length === 0) {
    return (
                        <div
                          className="p-4 text-center text-[12px] text-gray-500"
                          style={{ color: C.textMuted }}
                        >
                          검토·수정 대기 항목이 없습니다.
                        </div>
                        );
  }

                        const {list, groups} = useMemo(() => {
    const rows = violations.map((ent, idx) => {
      const rawId = ent.violation?.id;
                        const vid = rawId != null && rawId !== "" ? String(rawId) : null;
                        const isRes = vid ? resolved.has(vid) : true;
                        return {ent, idx, vid, isRes};
    });
    const keyOf = (v: any) => {
      const a = (v?.rule || "").trim();
                        const b = (v?.description || "").trim();
                        const c = (v?.suggestion || "").trim();
                        if (a || b || c) return `${a}|||${b}|||${c}`;
                        return `id:${v?.id ?? "?"}`;
    };
                        const m = new Map<string, typeof rows>();
                        for (const item of rows) {
      const v = item.ent.violation;
                        const k = keyOf(v);
                        if (!m.has(k)) m.set(k, []);
                        m.get(k)!.push(item);
    }
                        return {list: rows, groups: Array.from(m.entries()) };
  }, [violations, resolved]);

  const pending = list.filter((x) => x.vid && !x.isRes);

  const severityBadge = (sev?: string) => {
    if (!sev) return null;
                        const map: Record<string, {bg: string; color: string }> = {
                          Critical: {bg: "rgba(239,68,68,0.15)",  color: "#fca5a5" },
                        Major:    {bg: "rgba(249,115,22,0.15)", color: "#fdba74" },
                        Minor:    {bg: "rgba(234,179,8,0.15)",  color: "#fde047" },
    };
                        const s = map[sev] || {bg: "rgba(156,163,175,0.15)", color: "#9ca3af" };
                        return <span className="shrink-0 text-[9px] font-bold px-1 py-0.5 rounded" style={{ background: s.bg, color: s.color }}>{sev}</span>;
  };

                        return (
                        <>
                          {detailEnt && (
                            <ViolationDetailModal
                              ent={detailEnt}
                              onClose={() => setDetailEnt(null)}
                              onZoom={onZoom}
                              onApprove={onApprove}
                              onReject={onReject}
                              resolved={resolved}
                            />
                          )}
                          <div className="p-3 space-y-2">
                            <p
                              className="text-[11px] px-0.5 leading-relaxed"
                              style={{ color: C.textSub }}
                            >
                              아래에서 <strong style={{ color: C.textPrimary }}>수정 승인</strong>
                              을 누르면 AutoCAD에 반영됩니다. (채팅·검토 공통)
                            </p>
                            {/* 요약 헤더 */}
                            <div className="flex items-center justify-between px-0.5">
                              <span className="text-[11px]" style={{ color: C.textSub }}>
                                총 <strong style={{ color: C.textPrimary }}>{violations.length}건</strong> ·
                                미처리 <strong style={{ color: "#fbbf24" }}>{pending.length}건</strong>
                              </span>
                              {pending.length > 0 && (
                                <div className="flex items-center gap-1.5">
                                  <button
                                    type="button"
                                    onClick={onRejectAll}
                                    className="text-[11px] font-medium px-2.5 py-1 rounded"
                                    style={{ background: "rgba(248,113,113,0.2)", color: "#fca5a5", border: "1px solid rgba(248,113,113,0.4)" }}
                                  >
                                    전체 무시 ({pending.length})
                                  </button>
                                  <button
                                    type="button"
                                    onClick={onApproveAll}
                                    className="text-[11px] font-medium px-2.5 py-1 rounded"
                                    style={{ background: C.accent, color: "#fff" }}
                                  >
                                    모두 승인 ({pending.length})
                                  </button>
                                </div>
                              )}
                            </div>

                            {groups.map(([gKey, items], gi) => {
                              const first = items[0];
                              const v0 = first.ent.violation;
                              const groupResolved = items.every((x) => x.isRes);
                              const n = items.length;
                              const ruleText = v0?.rule || v0?.description || `항목 ${first.ent.handle ?? first.idx + 1}`;

                              return (
                                <div
                                  key={`g-${gKey.slice(0, 80)}-${gi}`}
                                  className="rounded-lg overflow-hidden"
                                  style={{
                                    border: `1px solid ${groupResolved ? C.borderSubtle : C.border}`,
                                    background: C.card,
                                    opacity: groupResolved ? 0.45 : 1,
                                  }}
                                >
                                  {/* 그룹 헤더 */}
                                  <div className="px-3 py-2" style={{ borderBottom: `1px solid ${C.borderSubtle}`, background: "rgba(255,255,255,0.02)" }}>
                                    <div className="flex items-start gap-1.5 min-w-0">
                                      {severityBadge(v0?.severity)}
                                      <span className="text-[12px] font-semibold leading-snug flex-1 min-w-0" style={{ color: C.textPrimary }}>
                                        {ruleText.length > 80 ? ruleText.slice(0, 80) + "…" : ruleText}
                                      </span>
                                      {n > 1 && (
                                        <span className="shrink-0 text-[9px] px-1.5 py-0.5 rounded-full font-medium" style={{ background: "rgba(251,191,36,0.15)", color: "#fbbf24" }}>
                                          ×{n}
                                        </span>
                                      )}
                                    </div>
                                    {v0?.description && v0.description !== ruleText && (
                                      <p className="text-[11px] mt-1 leading-snug line-clamp-2" style={{ color: C.textSub }}>
                                        {v0.description}
                                      </p>
                                    )}
                                  </div>

                                  {/* 인스턴스 목록 */}
                                  <ul className="divide-y list-none p-0 m-0" style={{ borderColor: C.borderSubtle }}>
                                    {items.map((row, subIdx) => {
                                      const { ent, idx, vid, isRes } = row;
                                      const v = ent.violation;
                                      const fixLabel = labelForAutoFixType(ent);
                                      const canAct = Boolean(vid);
                                      const instanceLabel = n > 1
                                        ? `#${subIdx + 1}  H:${ent.handle || "?"}${ent.layer ? `  ·  ${ent.layer}` : ""}`
                                        : `H:${ent.handle || "?"}${ent.layer ? `  ·  ${ent.layer}` : ""}`;

                                      return (
                                        <li key={`${vid ?? idx}`} className={`px-3 py-2.5 ${isRes ? "opacity-40" : ""}`}>
                                          {/* 인스턴스 식별 + 액션 아이콘 */}
                                          <div className="flex items-center gap-2">
                                            <code className="text-[10px] flex-1 min-w-0 truncate" style={{ color: C.textMuted }}>{instanceLabel}</code>
                                            {fixLabel && (
                                              <span className="shrink-0 text-[9px] px-1 py-0.5 rounded" style={{ background: "rgba(255,255,255,0.05)", color: C.textSub, border: `1px solid ${C.borderSubtle}` }}>
                                                {fixLabel}
                                              </span>
                                            )}
                                            {/* 줌인 버튼 */}
                                            <button
                                              type="button"
                                              title="AutoCAD에서 해당 위치로 줌인"
                                              onClick={() => onZoom(ent)}
                                              className="shrink-0 text-[11px] px-1.5 py-0.5 rounded transition-colors"
                                              style={{ color: "#60a5fa", background: "rgba(96,165,250,0.1)", border: "1px solid rgba(96,165,250,0.25)" }}
                                            >
                                              ⊕
                                            </button>
                                            {/* 상세 버튼 */}
                                            <button
                                              type="button"
                                              title="상세 보기"
                                              onClick={() => setDetailEnt(ent)}
                                              className="shrink-0 text-[11px] px-1.5 py-0.5 rounded transition-colors"
                                              style={{ color: C.textSub, background: "rgba(255,255,255,0.05)", border: `1px solid ${C.borderSubtle}` }}
                                            >
                                              ⋯
                                            </button>
                                          </div>

                                          {/* 조치 제안 (1개 그룹이면 인라인 표시) */}
                                          {n === 1 && v?.suggestion && (
                                            <p className="text-[11px] mt-1.5 leading-snug pl-2" style={{ color: "#93c5fd", borderLeft: "2px solid rgba(96,165,250,0.3)" }}>
                                              {v.suggestion.length > 100 ? v.suggestion.slice(0, 100) + "…" : v.suggestion}
                                            </p>
                                          )}

                                          {/* 승인/무시 버튼 */}
                                          {!isRes && canAct && (
                                            <div className="flex justify-end gap-2 mt-2">
                                              <button type="button" onClick={() => onReject(vid!)} className="text-[11px] px-2 py-1 rounded transition-colors" style={{ color: C.textMuted }}>무시</button>
                                              <button
                                                type="button"
                                                onClick={() => onApprove(vid!)}
                                                className="text-[11px] font-medium px-3 py-1 rounded"
                                                style={{ background: C.accent, color: "#fff" }}
                                              >
                                                승인
                                              </button>
                                            </div>
                                          )}
                                          {!isRes && !canAct && (
                                            <p className="text-[10px] mt-1.5" style={{ color: "#f97316" }}>항목 ID 없음 — 백엔드 로그 확인</p>
                                          )}
                                        </li>
                                      );
                                    })}
                                  </ul>
                                </div>
                              );
                            })}
                          </div>
                        </>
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
                          h1: ({children}: {children ?: React.ReactNode}) => (
                        <h1 className="text-[13px] font-bold text-gray-100 mt-3 mb-1 first:mt-0">{children}</h1>
                        ),
                        h2: ({children}: {children ?: React.ReactNode}) => (
                        <h2 className="text-[12px] font-semibold text-gray-100 mt-2.5 mb-1 first:mt-0">{children}</h2>
                        ),
                        h3: ({children}: {children ?: React.ReactNode}) => (
                        <h3 className="text-[12px] font-semibold text-gray-200 mt-2 mb-0.5 first:mt-0">{children}</h3>
                        ),
                        h4: ({children}: {children ?: React.ReactNode}) => (
                        <h4 className="text-[11px] font-semibold text-gray-300 mt-1.5 mb-0.5 first:mt-0">{children}</h4>
                        ),
                        p: ({children}: {children ?: React.ReactNode}) => (
                        <p className="text-[12px] mb-2 last:mb-0 leading-[1.75] text-gray-200">{children}</p>
                        ),
                        ul: ({children}: {children ?: React.ReactNode}) => (
                        <ul className="list-disc pl-4 my-1.5 space-y-0.5 marker:text-zinc-600">{children}</ul>
                        ),
                        ol: ({children}: {children ?: React.ReactNode}) => (
                        <ol className="list-decimal pl-4 my-1.5 space-y-0.5">{children}</ol>
                        ),
                        li: ({children}: {children ?: React.ReactNode}) => (
                        <li className="text-[12px] leading-relaxed text-gray-200">{children}</li>
                        ),
                        strong: ({children}: {children ?: React.ReactNode}) => (
                        <strong className="font-semibold text-gray-100">{children}</strong>
                        ),
                        em: ({children}: {children ?: React.ReactNode}) => (
                        <em className="italic text-zinc-400">{children}</em>
                        ),
  hr: () => <hr className="my-2 border-t border-zinc-800" />,
                        code: ({children, className}: any) => (
                        <code className={`${className || ""} rounded bg-zinc-800/90 px-1.5 py-0.5 text-[11px] font-mono text-emerald-300 border border-zinc-700/40`}>
                          {children}
                        </code>
                        ),
                        table: ({children}: {children ?: React.ReactNode}) => (
                        <div className="my-1.5 w-full max-w-full overflow-x-auto">
                          <table className="w-max min-w-[min(100%,48rem)] border-collapse border border-zinc-600 text-[11px]">{children}</table>
                        </div>
                        ),
                        thead: ({children}: {children ?: React.ReactNode}) => (
                        <thead className="bg-zinc-800/90">{children}</thead>
                        ),
                        tbody: ({children}: {children ?: React.ReactNode}) => <tbody>{children}</tbody>,
                        tr: ({children}: {children ?: React.ReactNode}) => <tr className="border-zinc-600">{children}</tr>,
                        th: ({children}: {children ?: React.ReactNode}) => (
                        <th className="border border-zinc-600 px-1.5 py-0.5 text-left font-semibold text-gray-100 whitespace-pre-wrap break-words max-w-[20rem]">
                          {children}
                        </th>
                        ),
                        td: ({children}: {children ?: React.ReactNode}) => (
                        <td className="border border-zinc-600 px-1.5 py-0.5 align-top text-gray-200 whitespace-pre-wrap break-words max-w-[20rem] [&>p]:m-0">
                          {children}
                        </td>
                        ),
};

                        function ChatMessageRow({message: m }: {message: Message }) {
  const wall = getMessageTimeMs(m);
                        const timeStr = wall != null ? formatMessageWallTime(wall) : null;
                        if (m.sender === "user") {
    return (
                        <div className="flex w-full flex-col items-end gap-0.5">
                          <div className="max-w-[min(100%,28rem)] rounded-2xl border border-zinc-700/60 bg-zinc-800/90 px-2.5 py-1.5 text-[12px] leading-relaxed text-gray-100">
                            {m.text}
                          </div>
                          {timeStr && (
                            <span className="pr-0.5 text-[9px] tabular-nums" style={{ color: C.textMuted }}>{timeStr} 보냄</span>
                          )}
                        </div>
                        );
  }
                        if (m.sender === "agent") {
    return (
                        <div className="w-full min-w-0 max-w-full space-y-0.5 text-[12px] leading-[1.6] text-gray-200">
                          <div className="[&:empty]:hidden">
                            <ReactMarkdown remarkPlugins={[remarkGfm]} components={chatMdComponents as any}>
                              {normalizeChatMarkdown(m.text)}
                            </ReactMarkdown>
                          </div>
                          {timeStr && (
                            <p className="pl-0.5 text-[9px] tabular-nums" style={{ color: C.textMuted }}>{timeStr} 수신</p>
  pre: ({children}: {children ?: React.ReactNode}) => (
                          <pre className="my-2 rounded-lg bg-zinc-900 border border-zinc-800 px-3 py-2.5 overflow-x-auto text-[11px] font-mono leading-relaxed">
                            {children}
                          </pre>
                          ),
                          blockquote: ({children}: {children ?: React.ReactNode}) => (
                          <blockquote className="border-l-2 border-zinc-700 pl-3 my-1.5 text-zinc-400 italic">{children}</blockquote>
                          ),
                          a: ({children, href}: any) => (
                          <a href={href} target="_blank" rel="noopener noreferrer" className="text-blue-400 underline underline-offset-2 hover:text-blue-300 transition-colors">
                            {children}
                          </a>
                          ),
                          table: ({children}: {children ?: React.ReactNode}) => (
                          <div className="my-2 overflow-x-auto">
                            <table className="w-full text-[11px] border-collapse">{children}</table>
                          </div>
                          ),
                          th: ({children}: {children ?: React.ReactNode}) => (
                          <th className="border border-zinc-700 px-2 py-1.5 text-left font-medium text-gray-200 bg-zinc-800/60">{children}</th>
                          ),
                          td: ({children}: {children ?: React.ReactNode}) => (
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

                          return {displayed, done};
}

                          function ChatBubble({msg}: {msg: Message }) {
  const timeStr = msg.timestamp ? formatTimestamp(msg.timestamp) : "";
                          const {displayed, done} = useTypewriter(msg.text, msg.streaming === true);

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
                          <div className="flex w-full justify-center text-[11px]" style={{ color: C.textSub }}>
                            {m.text}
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