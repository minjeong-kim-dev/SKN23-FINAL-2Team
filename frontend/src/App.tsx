/*
 * File        : frontend/src/App.tsx
 * Author      : 김지우, 김다빈
 * Create      : 2026-03-31
 * Modified    : 2026-04-07
 * Description : AutoCAD Agent 채팅 UI — AutoCAD 다크 테마 적용
 *
 *   WBS: RES-01 (위반 목록 패널), RES-02 (위반 클릭 줌인), RES-05 (구역별 필터링)
 *
 *   화면 상태 머신:
 *     idle → sessions → chat
 *
 *   채팅 화면 탭:
 *     💬 채팅 | ⚠️ 위반 N
 *     - 위반 검출 시 자동으로 위반 탭 전환
 *     - 위반 패널: 레이어별 필터(RES-05) + 카드 클릭 줌인(RES-02)
 *
 *   IPC 메시지 (C# ↔ React):
 *     C# → React:
 *       OPEN_AGENT          { agent, dwg }
 *       CAD_DATA_EXTRACTED  { entity_count, ... }
 *       DEMO_VIOLATIONS     { annotated_entities[] }
 *       FIX_APPLIED         { violation_id }
 *       SET_THEME           { theme: "dark"|"light" }
 *     React → C#:
 *       REACT_READY         {}
 *       EXTRACT_DATA        {}
 *       START_REVIEW        { session_id }
 *       APPROVE_FIX         { violation_id }
 *       REJECT_FIX          { violation_id }
 *       ZOOM_TO_ENTITY      { x1, y1, x2, y2 }  ← RES-02
 *
 * Modification History:
 *   - 2026-03-31 (김지우) : 초기 구조 생성
 *   - 2026-04-05 (김다빈) : 도면 분석 및 검토 기능 구현
 *   - 2026-04-06 (김지우) : URL 파라미터(?view=spec) 독립 모달 렌더링 구조 적용
 *   - 2026-04-07 (김다빈) : AutoCAD 테마 전면 적용, 탭 기반 위반 패널(RES-01),
 *                           클릭 줌인(RES-02), 레이어 필터(RES-05)
 */

import React, { useState, useEffect, useRef, useCallback } from "react";
import { listenFromCad, sendToCad } from "./api/interop";
import {
  fetchSessionList,
  fetchSessionMessages,
  createSession,
  addMessage,
  deleteSession,
  type SessionSummary,
} from "./api/chatApi";
import SpecManagerModal from "./components/spec/SpecManagerModal";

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
type ViolationInfo = {
  id: string;
  severity: "Critical" | "Major" | "Minor";
  rule: string;
  description: string;
  suggestion: string;
  auto_fix: { type: string; attribute_tag?: string; new_value?: string } | null;
};

type AnnotatedEntity = {
  handle: string;
  type: string;
  layer: string;
  bbox: { x1: number; y1: number; x2: number; y2: number };
  violation: ViolationInfo;
};

type UiMessage = { sender: "agent" | "user"; text: React.ReactNode };
type View = "idle" | "sessions" | "chat";
type TabId = "chat" | "violations";

// ── 테스트용 더미 ─────────────────────────────────────────────────
const DUMMY_VIOLATIONS: AnnotatedEntity[] = [
  {
    handle: "1",
    type: "BLOCK",
    layer: "E-CABLE",
    bbox: { x1: 100, y1: 200, x2: 110, y2: 210 },
    violation: {
      id: "V001",
      severity: "Critical",
      rule: "KEC 142.6",
      description: "접지선 단면적 부족 (2.5SQ → 최소 4.0SQ)",
      suggestion: "CABLE_SQ 속성을 4.0으로 변경",
      auto_fix: {
        type: "ATTRIBUTE",
        attribute_tag: "CABLE_SQ",
        new_value: "4.0",
      },
    },
  },
  {
    handle: "2",
    type: "LINE",
    layer: "P-PIPE",
    bbox: { x1: 300, y1: 400, x2: 320, y2: 420 },
    violation: {
      id: "V002",
      severity: "Major",
      rule: "ASME B31.3",
      description: "배관 최소 두께 미달 (Sch.40 → Sch.80)",
      suggestion: "스펙을 Sch.80으로 변경",
      auto_fix: null,
    },
  },
  {
    handle: "3",
    type: "MTEXT",
    layer: "A-ANNO",
    bbox: { x1: 500, y1: 100, x2: 560, y2: 115 },
    violation: {
      id: "V003",
      severity: "Minor",
      rule: "KDS 41 10 00",
      description: "도면 주석 글자 크기 미달 (1.8 → 최소 2.5)",
      suggestion: "TEXT_HEIGHT를 2.5 이상으로 변경",
      auto_fix: { type: "TEXT_HEIGHT", new_value: "2.5" },
    },
  },
];

const isInWebView = () => !!(window as any).chrome?.webview;
const fmtDate = (iso: string) => {
  const d = new Date(iso);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

// ══════════════════════════════════════════════════════════════════
//  1. 최상위 라우터 컴포넌트
// ══════════════════════════════════════════════════════════════════
export default function App() {
  const isSpecView = window.location.search.includes("view=spec");
  if (isSpecView) {
    return (
      <div
        className="w-full h-screen overflow-hidden m-0 p-0 flex"
        style={{ background: C.bg }}
      >
        <SpecManagerModal
          isOpen={true}
          onClose={() => {
            const win = window as any;
            if (win.chrome?.webview)
              win.chrome.webview.postMessage("CLOSE_MODAL");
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
  const [view, setView] = useState<View>("idle");
  const [agent, setAgent] = useState("");
  const [dwg, setDwg] = useState("");
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [sessionId, setSessionId] = useState("");
  const [chat, setChat] = useState<UiMessage[]>([]);
  const [violations, setViolations] = useState<AnnotatedEntity[]>([]);
  const [resolved, setResolved] = useState<Set<string>>(new Set());
  const [reviewing, setReviewing] = useState(false);
  const [input, setInput] = useState("");
  const [activeTab, setActiveTab] = useState<TabId>("chat");

  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    sendToCad("REACT_READY", {});
  }, []);

  useEffect(() => {
    const off = listenFromCad((d) => {
      if (d.action === "OPEN_AGENT")
        openAgent(d.payload?.agent ?? "", d.payload?.dwg ?? "");
      if (d.action === "CAD_DATA_EXTRACTED")
        pushAgent(`도면 추출 완료 — ${d.payload?.entity_count ?? 0}개 엔티티`);
      if (d.action === "DEMO_VIOLATIONS")
        applyViolations(d.payload?.annotated_entities ?? []);
      if (d.action === "FIX_APPLIED") {
        const vid = d.payload?.violation_id;
        if (vid === "ALL")
          setResolved(new Set(violations.map((v) => v.violation.id)));
        else if (vid) setResolved((p) => new Set([...p, vid]));
      }
    });
    return off;
  }, [violations]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chat]);

  // ── 핸들러 ──────────────────────────────────────────────────────
  const openAgent = useCallback(async (id: string, file: string) => {
    setAgent(id);
    setDwg(file);
    setSessionId("");
    setChat([]);
    setViolations([]);
    setResolved(new Set());
    setReviewing(false);
    setActiveTab("chat");
    const list = await fetchSessionList(id).catch(() => [] as SessionSummary[]);
    setSessions(list);
    setView("sessions");
  }, []);

  const pickSession = useCallback(async (sid: string) => {
    setSessionId(sid);
    setViolations([]);
    setResolved(new Set());
    setReviewing(false);
    setActiveTab("chat");
    const msgs = await fetchSessionMessages(sid).catch(() => []);
    setChat(
      msgs.map((m) => ({
        sender: m.role === "user" ? ("user" as const) : ("agent" as const),
        text: <span>{m.content}</span>,
      })),
    );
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
        setChat([
          { sender: "agent", text: <Intro agent={agent} /> },
          { sender: "user", text: <span>{txt}</span> },
        ]);
      } else {
        setChat((p) => [...p, { sender: "user", text: <span>{txt}</span> }]);
      }
      await addMessage(sid, "user", txt);
      setInput("");
      setView("chat");
      setTimeout(() => pushAgent(`[데모] "${txt}"에 대한 응답입니다.`), 500);
    },
    [sessionId, agent, dwg],
  );

  const backToList = useCallback(async () => {
    const list = await fetchSessionList(agent).catch(
      () => [] as SessionSummary[],
    );
    setSessions(list);
    setSessionId("");
    setChat([]);
    setViolations([]);
    setResolved(new Set());
    setActiveTab("chat");
    setView("sessions");
  }, [agent]);

  const pushAgent = (s: string) =>
    setChat((p) => [...p, { sender: "agent", text: <span>{s}</span> }]);

  const applyViolations = (list: AnnotatedEntity[]) => {
    setViolations(list);
    setResolved(new Set());
    setReviewing(false);
    if (list.length === 0) {
      pushAgent("위반 사항이 검출되지 않았습니다.");
      return;
    }
    pushAgent(`${list.length}건의 규격 위반이 검출되었습니다.`);
    setActiveTab("violations"); // RES-01: 위반 발생 시 자동 탭 전환
  };

  const startReview = () => {
    if (reviewing) return;
    setReviewing(true);
    setViolations([]);
    setResolved(new Set());
    setActiveTab("chat");
    sendToCad("EXTRACT_DATA", {});
    pushAgent("도면 분석 중...");
    setTimeout(() => {
      setChat((p) => p.slice(0, -1));
      applyViolations(DUMMY_VIOLATIONS);
    }, 1500);
  };

  // RES-02: 위반 카드 클릭 → AutoCAD 줌인
  const zoomToEntity = (entity: AnnotatedEntity) => {
    sendToCad("ZOOM_TO_ENTITY", entity.bbox);
  };

  const approve = (vid: string) => {
    sendToCad("APPROVE_FIX", { violation_id: vid });
    // 데모 모드: C#에서 FIX_APPLIED가 오지 않으므로 직접 처리
    if (!isInWebView()) {
      if (vid === "ALL")
        setResolved(new Set(violations.map((v) => v.violation.id)));
      else setResolved((p) => new Set([...p, vid]));
    }
  };
  const reject = (vid: string) => {
    sendToCad("REJECT_FIX", { violation_id: vid });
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
    <div
      className="h-screen flex flex-col"
      style={{ background: C.bg, color: C.textPrimary }}
    >
      {/* ═══ IDLE ═══ */}
      {view === "idle" && (
        <div className="flex-1 flex items-center justify-center">
          <div className="text-center">
            <div
              className="w-10 h-10 mx-auto mb-4 rounded flex items-center justify-center"
              style={{ background: C.panel, border: `1px solid ${C.border}` }}
            >
              <svg
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke={C.textMuted}
                strokeWidth="1.5"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M9.75 3.104v5.714a2.25 2.25 0 01-.659 1.591L5 14.5M14.25 3.104v5.714c0 .597.237 1.17.659 1.591L19.8 15.3"
                />
              </svg>
            </div>
            <p className="text-[13px] font-medium" style={{ color: C.textSub }}>
              대기 중
            </p>
            <p className="text-[12px] mt-1" style={{ color: C.textMuted }}>
              리본 메뉴에서 에이전트를 선택하세요
            </p>
            {!isInWebView() && (
              <div className="mt-6 space-y-1">
                <p
                  className="text-[9px] font-mono tracking-widest mb-2"
                  style={{ color: C.textMuted }}
                >
                  DEV TEST
                </p>
                {["전기", "배관", "건축", "소방", "자유질의"].map((id) => (
                  <button
                    key={id}
                    onClick={() => openAgent(id, "test.dwg")}
                    className="block w-full py-1 text-[11px] transition-colors"
                    style={{ color: C.textMuted }}
                    onMouseEnter={(e) =>
                      (e.currentTarget.style.color = C.textPrimary)
                    }
                    onMouseLeave={(e) =>
                      (e.currentTarget.style.color = C.textMuted)
                    }
                  >
                    {id}
                  </button>
                ))}
              </div>
            )}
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
                  <p className="text-[13px]" style={{ color: C.textSub }}>
                    대화 이력이 없습니다
                  </p>
                  <p
                    className="text-[12px] mt-1"
                    style={{ color: C.textMuted }}
                  >
                    아래에 메시지를 입력하여 시작하세요
                  </p>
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
                    onMouseEnter={(e) =>
                      (e.currentTarget.style.background = C.hover)
                    }
                    onMouseLeave={(e) =>
                      (e.currentTarget.style.background = "transparent")
                    }
                  >
                    <div
                      className="shrink-0 w-7 h-7 rounded flex items-center justify-center"
                      style={{
                        background: C.panel,
                        border: `1px solid ${C.border}`,
                      }}
                    >
                      <svg
                        width="13"
                        height="13"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke={C.textMuted}
                        strokeWidth="1.5"
                      >
                        <path
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z"
                        />
                      </svg>
                    </div>
                    <div className="flex-1 min-w-0">
                      <div
                        className="text-[13px] font-medium truncate"
                        style={{ color: C.textPrimary }}
                      >
                        {s.title || "새 대화"}
                      </div>
                      <div className="flex items-center gap-2 mt-0.5">
                        <span
                          className="text-[11px] truncate"
                          style={{ color: C.textMuted }}
                        >
                          {s.dwg_filename}
                        </span>
                        <span
                          className="text-[11px]"
                          style={{ color: C.textMuted }}
                        >
                          {fmtDate(s.created_at)}
                        </span>
                        <span
                          className="text-[10px]"
                          style={{ color: C.textMuted }}
                        >
                          {s.message_count}건
                        </span>
                      </div>
                    </div>
                    <button
                      onClick={(e) => delSession(s.id, e)}
                      className="shrink-0 w-6 h-6 flex items-center justify-center rounded
                                 opacity-0 group-hover:opacity-100 transition-all"
                      style={{ color: C.textMuted }}
                      onMouseEnter={(e) =>
                        (e.currentTarget.style.color = "#f87171")
                      }
                      onMouseLeave={(e) =>
                        (e.currentTarget.style.color = C.textMuted)
                      }
                    >
                      <svg
                        width="13"
                        height="13"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                      >
                        <path
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"
                        />
                      </svg>
                    </button>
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

          {/* 탭 바 (RES-01) */}
          <TabBar
            activeTab={activeTab}
            onTabChange={setActiveTab}
            violationCount={
              violations.filter((v) => !resolved.has(v.violation.id)).length
            }
          />

          {/* 콘텐츠 영역 */}
          <div className="flex-1 overflow-y-auto">
            {/* 채팅 탭 */}
            {activeTab === "chat" && (
              <div className="flex flex-col gap-3 px-4 py-4 max-w-full">
                {chat.map((m, i) => (
                  <ChatBubble key={i} sender={m.sender}>
                    {m.text}
                  </ChatBubble>
                ))}
                <div ref={endRef} />
              </div>
            )}

            {/* 위반 목록 탭 (RES-01, RES-02, RES-05) */}
            {activeTab === "violations" && (
              <ViolationPane
                violations={violations}
                resolved={resolved}
                onApprove={approve}
                onReject={reject}
                onZoom={zoomToEntity}
              />
            )}
          </div>

          {/* 하단 바 */}
          <div
            className="shrink-0"
            style={{ borderTop: `1px solid ${C.border}` }}
          >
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
                  {reviewing ? "분석 중..." : "도면 규격 검토"}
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
//  공통 컴포넌트
// ══════════════════════════════════════════════════════════════════

function Header({
  agent,
  dwg,
  onBack,
}: {
  agent: string;
  dwg?: string;
  onBack?: () => void;
}) {
  return (
    <header
      className="flex items-center gap-2 px-3 h-9 shrink-0"
      style={{ borderBottom: `1px solid ${C.border}`, background: C.panel }}
    >
      {onBack && (
        <button
          onClick={onBack}
          className="w-6 h-6 flex items-center justify-center rounded transition-colors"
          style={{ color: C.textSub }}
          onMouseEnter={(e) => (e.currentTarget.style.color = C.textPrimary)}
          onMouseLeave={(e) => (e.currentTarget.style.color = C.textSub)}
        >
          <svg
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M15 19l-7-7 7-7"
            />
          </svg>
        </button>
      )}
      <span
        className="text-[13px] font-semibold"
        style={{ color: C.textPrimary }}
      >
        {agent}
      </span>
      <span className="text-[11px]" style={{ color: C.textMuted }}>
        Agent
      </span>
      {dwg && (
        <span
          className="ml-auto text-[10px] font-mono truncate max-w-[120px]"
          style={{ color: C.textMuted }}
        >
          {dwg}
        </span>
      )}
    </header>
  );
}

// ── 탭 바 (RES-01) ───────────────────────────────────────────────
function TabBar({
  activeTab,
  onTabChange,
  violationCount,
}: {
  activeTab: TabId;
  onTabChange: (tab: TabId) => void;
  violationCount: number;
}) {
  return (
    <div
      className="flex shrink-0"
      style={{ borderBottom: `1px solid ${C.border}`, background: C.panel }}
    >
      {(["chat", "violations"] as TabId[]).map((tab) => {
        const isActive = activeTab === tab;
        const label = tab === "chat" ? "채팅" : "위반";
        return (
          <button
            key={tab}
            onClick={() => onTabChange(tab)}
            className="flex items-center gap-1.5 px-4 py-2 text-[12px] font-medium transition-all relative"
            style={{
              color: isActive ? C.textPrimary : C.textSub,
              background: "transparent",
            }}
            onMouseEnter={(e) => {
              if (!isActive) e.currentTarget.style.color = C.textPrimary;
            }}
            onMouseLeave={(e) => {
              if (!isActive) e.currentTarget.style.color = C.textSub;
            }}
          >
            {tab === "chat" ? (
              <svg
                width="12"
                height="12"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z"
                />
              </svg>
            ) : (
              <svg
                width="12"
                height="12"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M12 9v4m0 4h.01M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"
                />
              </svg>
            )}
            {label}
            {/* 위반 건수 배지 */}
            {tab === "violations" && violationCount > 0 && (
              <span
                className="px-1.5 py-0.5 rounded text-[10px] font-bold"
                style={{
                  background: isActive ? C.accent : "rgba(239,68,68,0.2)",
                  color: isActive ? "#fff" : "#f87171",
                }}
              >
                {violationCount}
              </span>
            )}
            {/* 활성 탭 언더라인 */}
            {isActive && (
              <span
                className="absolute bottom-0 left-0 right-0 h-[2px]"
                style={{ background: C.accent }}
              />
            )}
          </button>
        );
      })}
    </div>
  );
}

// ── 위반 목록 패널 (RES-01, RES-02, RES-05) ──────────────────────
function ViolationPane({
  violations,
  resolved,
  onApprove,
  onReject,
  onZoom,
}: {
  violations: AnnotatedEntity[];
  resolved: Set<string>;
  onApprove: (vid: string) => void;
  onReject: (vid: string) => void;
  onZoom: (entity: AnnotatedEntity) => void;
}) {
  // RES-05: 레이어별 필터
  const layers = Array.from(new Set(violations.map((v) => v.layer))).sort();
  const [filter, setFilter] = useState<string>("ALL");

  const filtered =
    filter === "ALL"
      ? violations
      : violations.filter((v) => v.layer === filter);

  const unresolvedCount = violations.filter(
    (v) => !resolved.has(v.violation.id),
  ).length;

  if (violations.length === 0) {
    return (
      <div className="flex items-center justify-center h-full">
        <div className="text-center">
          <svg
            width="32"
            height="32"
            viewBox="0 0 24 24"
            fill="none"
            stroke={C.textMuted}
            strokeWidth="1.5"
            className="mx-auto mb-3"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z"
            />
          </svg>
          <p className="text-[13px]" style={{ color: C.textSub }}>
            위반 사항 없음
          </p>
          <p className="text-[12px] mt-1" style={{ color: C.textMuted }}>
            도면 규격 검토를 실행하세요
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full">
      {/* 요약 헤더 */}
      <div
        className="px-3 py-2 flex items-center justify-between shrink-0"
        style={{ borderBottom: `1px solid ${C.borderSubtle}` }}
      >
        <span className="text-[11px] font-medium" style={{ color: C.textSub }}>
          미처리 {unresolvedCount} / 전체 {violations.length}건
        </span>
        {unresolvedCount > 0 && (
          <button
            onClick={() => onApprove("ALL")}
            className="text-[11px] px-2 py-0.5 rounded transition-colors"
            style={{ color: C.accent, border: `1px solid ${C.accentDim}` }}
            onMouseEnter={(e) =>
              (e.currentTarget.style.background = C.accentDim)
            }
            onMouseLeave={(e) =>
              (e.currentTarget.style.background = "transparent")
            }
          >
            전체 승인
          </button>
        )}
      </div>

      {/* 레이어 필터 (RES-05) */}
      <div
        className="px-3 py-2 flex gap-1.5 flex-wrap shrink-0"
        style={{ borderBottom: `1px solid ${C.borderSubtle}` }}
      >
        {["ALL", ...layers].map((l) => {
          const isActive = filter === l;
          return (
            <button
              key={l}
              onClick={() => setFilter(l)}
              className="px-2.5 py-0.5 rounded text-[11px] font-medium transition-all"
              style={{
                background: isActive ? C.accent : C.panel,
                color: isActive ? "#fff" : C.textSub,
                border: `1px solid ${isActive ? C.accent : C.border}`,
              }}
            >
              {l === "ALL" ? "전체" : l}
            </button>
          );
        })}
      </div>

      {/* 위반 카드 목록 */}
      <div className="flex-1 overflow-y-auto px-3 py-2 flex flex-col gap-2">
        {filtered.map((ent) => (
          <ViolationCard
            key={ent.violation.id}
            entity={ent}
            isResolved={resolved.has(ent.violation.id)}
            onApprove={() => onApprove(ent.violation.id)}
            onReject={() => onReject(ent.violation.id)}
            onZoom={() => onZoom(ent)}
          />
        ))}
      </div>
    </div>
  );
}

// ── 입력 바 ──────────────────────────────────────────────────────
function InputBar({
  input,
  setInput,
  onKey,
  onSend,
  placeholder,
}: {
  input: string;
  setInput: (v: string) => void;
  onKey: (e: React.KeyboardEvent<HTMLTextAreaElement>) => void;
  onSend: () => void;
  placeholder: string;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const dwgInputRef = useRef<HTMLInputElement>(null);
  const specInputRef = useRef<HTMLInputElement>(null);

  const handleFileSelected = (type: "dwg" | "spec", file: File) => {
    console.log(
      `[${type}] 파일 선택:`,
      file.name,
      `(${(file.size / 1024).toFixed(1)}KB)`,
    );
    setMenuOpen(false);
  };

  return (
    <div className="px-3 py-2">
      <input
        ref={dwgInputRef}
        type="file"
        accept=".dwg,.dxf,.dwf"
        className="hidden"
        onChange={(e) => {
          if (e.target.files?.[0]) handleFileSelected("dwg", e.target.files[0]);
          e.target.value = "";
        }}
      />
      <input
        ref={specInputRef}
        type="file"
        accept=".pdf,.docx,.xlsx,.hwp"
        className="hidden"
        onChange={(e) => {
          if (e.target.files?.[0])
            handleFileSelected("spec", e.target.files[0]);
          e.target.value = "";
        }}
      />

      <div className="flex items-end gap-2">
        {/* + 버튼 */}
        <div className="relative shrink-0 mb-[3px]">
          <button
            onClick={() => setMenuOpen(!menuOpen)}
            className="w-7 h-7 rounded flex items-center justify-center transition-all"
            style={{
              border: `1px solid ${menuOpen ? C.accent : C.border}`,
              color: menuOpen ? C.accent : C.textSub,
              background: menuOpen ? C.accentDim : "transparent",
              transform: menuOpen ? "rotate(45deg)" : "none",
            }}
          >
            <svg
              width="13"
              height="13"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path strokeLinecap="round" d="M12 5v14M5 12h14" />
            </svg>
          </button>

          {menuOpen && (
            <>
              <div
                className="fixed inset-0 z-10"
                onClick={() => setMenuOpen(false)}
              />
              <div
                className="absolute bottom-9 left-0 z-20 w-44 rounded py-1 shadow-xl"
                style={{ background: C.panel, border: `1px solid ${C.border}` }}
              >
                {[
                  {
                    label: "도면파일 업로드",
                    ref: dwgInputRef,
                    icon: "M19.5 14.25v-2.625a3.375 3.375 0 00-3.375-3.375h-1.5A1.125 1.125 0 0113.5 7.125v-1.5a3.375 3.375 0 00-3.375-3.375H8.25m2.25 0H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 00-9-9z",
                  },
                  {
                    label: "시방서 업로드",
                    ref: specInputRef,
                    icon: "M12 6.042A8.967 8.967 0 006 3.75c-1.052 0-2.062.18-3 .512v14.25A8.987 8.987 0 016 18c2.305 0 4.408.867 6 2.292m0-14.25a8.966 8.966 0 016-2.292c1.052 0 2.062.18 3 .512v14.25A8.987 8.987 0 0018 18a8.967 8.967 0 00-6 2.292m0-14.25v14.25",
                  },
                ].map(({ label, ref, icon }) => (
                  <button
                    key={label}
                    onClick={() => ref.current?.click()}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left text-[12px] transition-colors"
                    style={{ color: C.textPrimary }}
                    onMouseEnter={(e) =>
                      (e.currentTarget.style.background = C.hover)
                    }
                    onMouseLeave={(e) =>
                      (e.currentTarget.style.background = "transparent")
                    }
                  >
                    <svg
                      width="13"
                      height="13"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke={C.textMuted}
                      strokeWidth="1.5"
                      className="shrink-0"
                    >
                      <path
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        d={icon}
                      />
                    </svg>
                    {label}
                  </button>
                ))}
              </div>
            </>
          )}
        </div>

        {/* 입력란 */}
        <div
          className="relative flex-1 rounded overflow-hidden"
          style={{ border: `1px solid ${C.border}`, background: C.panel }}
        >
          <textarea
            rows={1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKey}
            placeholder={placeholder}
            className="w-full resize-none bg-transparent py-2 pl-3 pr-9
                       text-[13px] outline-none leading-snug"
            style={{
              maxHeight: "100px",
              minHeight: "36px",
              color: C.textPrimary,
            }}
          />
          <button
            onClick={onSend}
            className="absolute right-1.5 bottom-1.5 w-6 h-6 rounded flex items-center justify-center transition-all"
            style={{
              background: input.trim() ? C.accent : "transparent",
              color: input.trim() ? "#fff" : C.textMuted,
            }}
          >
            <svg
              width="11"
              height="11"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.5"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M12 19V5m-7 7l7-7 7 7"
              />
            </svg>
          </button>
        </div>
      </div>
    </div>
  );
}

// ── 채팅 버블 ────────────────────────────────────────────────────
function ChatBubble({
  sender,
  children,
}: {
  sender: "agent" | "user";
  children: React.ReactNode;
}) {
  if (sender === "user") {
    return (
      <div className="flex justify-end">
        <div
          className="max-w-[85%] px-3 py-2 rounded text-[13px] leading-relaxed"
          style={{ background: C.accent, color: "#fff" }}
        >
          {children}
        </div>
      </div>
    );
  }
  return (
    <div className="flex gap-2">
      <div
        className="shrink-0 w-6 h-6 rounded flex items-center justify-center mt-0.5"
        style={{ background: C.panel, border: `1px solid ${C.border}` }}
      >
        <svg
          width="11"
          height="11"
          viewBox="0 0 24 24"
          fill="none"
          stroke={C.textSub}
          strokeWidth="2"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M13 10V3L4 14h7v7l9-11h-7z"
          />
        </svg>
      </div>
      <div
        className="flex-1 text-[13px] leading-relaxed pt-0.5"
        style={{ color: C.textPrimary }}
      >
        {children}
      </div>
    </div>
  );
}

function Intro({ agent }: { agent: string }) {
  return (
    <div className="space-y-1">
      <p className="text-[13px] font-medium" style={{ color: C.textPrimary }}>
        {agent} 에이전트
      </p>
      <p className="text-[12px] leading-relaxed" style={{ color: C.textSub }}>
        도면 규격 적합성을 검토하거나 질문해 주세요.
      </p>
    </div>
  );
}

// ── 위반 카드 (RES-02: onZoom 추가) ─────────────────────────────
const SEV: Record<
  string,
  { label: string; color: string; bg: string; border: string }
> = {
  Critical: {
    label: "CRITICAL",
    color: "#f87171",
    bg: "rgba(239,68,68,0.07)",
    border: "rgba(239,68,68,0.2)",
  },
  Major: {
    label: "MAJOR",
    color: "#fb923c",
    bg: "rgba(251,146,60,0.07)",
    border: "rgba(251,146,60,0.2)",
  },
  Minor: {
    label: "MINOR",
    color: "#858585",
    bg: "rgba(255,255,255,0.02)",
    border: "#3c3c3c",
  },
};

function ViolationCard({
  entity,
  isResolved,
  onApprove,
  onReject,
  onZoom,
}: {
  entity: AnnotatedEntity;
  isResolved: boolean;
  onApprove: () => void;
  onReject: () => void;
  onZoom: () => void;
}) {
  const v = entity.violation;
  const s = SEV[v.severity] ?? SEV.Minor;

  return (
    <div
      className={`rounded transition-opacity ${isResolved ? "opacity-30" : ""}`}
      style={{ background: s.bg, border: `1px solid ${s.border}` }}
    >
      {/* 카드 헤더: 클릭 → 줌인 (RES-02) */}
      <button
        onClick={onZoom}
        disabled={isResolved}
        className="w-full text-left px-3 py-2.5 flex items-start justify-between gap-2 group"
        title="클릭하면 AutoCAD에서 해당 위치로 이동합니다"
      >
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-1">
            <span
              className="text-[10px] font-bold tracking-wider px-1.5 py-0.5 rounded"
              style={{ color: s.color, border: `1px solid ${s.color}30` }}
            >
              {s.label}
            </span>
            <span
              className="text-[11px] font-medium truncate"
              style={{ color: C.textPrimary }}
            >
              {v.rule}
            </span>
          </div>
          <p className="text-[12px] leading-snug" style={{ color: C.textSub }}>
            {v.description}
          </p>
          <p className="text-[11px] mt-1" style={{ color: C.textMuted }}>
            {entity.layer} · {entity.type}
          </p>
        </div>
        {/* 줌인 아이콘 힌트 */}
        {!isResolved && (
          <svg
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke={C.textMuted}
            strokeWidth="1.5"
            className="shrink-0 mt-0.5 opacity-0 group-hover:opacity-100 transition-opacity"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M21 21l-5.197-5.197m0 0A7.5 7.5 0 105.196 5.196a7.5 7.5 0 0010.607 10.607zM10.5 7.5v6m3-3h-6"
            />
          </svg>
        )}
      </button>

      {/* 수정 제안 + 액션 버튼 */}
      {!isResolved && (
        <div
          className="px-3 pb-2.5 flex items-center justify-between gap-2"
          style={{ borderTop: `1px solid ${s.border}` }}
        >
          <p className="text-[11px] flex-1" style={{ color: C.textMuted }}>
            {v.suggestion}
          </p>
          <div className="flex gap-1.5 shrink-0">
            {v.auto_fix && (
              <button
                onClick={(e) => {
                  e.stopPropagation();
                  onApprove();
                }}
                className="px-2.5 py-1 rounded text-[11px] font-medium transition-colors"
                style={{
                  background: C.accentDim,
                  color: C.accent,
                  border: `1px solid ${C.accent}40`,
                }}
                onMouseEnter={(e) => (
                  (e.currentTarget.style.background = C.accent),
                  (e.currentTarget.style.color = "#fff")
                )}
                onMouseLeave={(e) => (
                  (e.currentTarget.style.background = C.accentDim),
                  (e.currentTarget.style.color = C.accent)
                )}
              >
                승인
              </button>
            )}
            <button
              onClick={(e) => {
                e.stopPropagation();
                onReject();
              }}
              className="px-2.5 py-1 rounded text-[11px] transition-colors"
              style={{ color: C.textMuted, border: `1px solid ${C.border}` }}
              onMouseEnter={(e) =>
                (e.currentTarget.style.color = C.textPrimary)
              }
              onMouseLeave={(e) => (e.currentTarget.style.color = C.textMuted)}
            >
              무시
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
