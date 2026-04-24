/*
 * File        : frontend/src/components/chat/AgentChat.tsx
 * Author      : 김지우
 * Create      : 2026-03-31
 * Modified    : 2026-04-24 — 실시간 경과 타이머 + 전송 시각(초) + 파이프라인 한 줄
 * Description : AI 에이전트 대화 창 — 백엔드 연동 상태·진행 메시지 실시간 표시
 *               children  : 메시지 목록 · 도메인 불일치 카드 등 App.tsx가 주입
 *               bottomSlot: 입력창 위에 렌더할 검토 버튼 등
 *               onSend    : 전송 콜백 (App.tsx가 소켓 전송 처리)
 *               isConnected: WebSocket 연결 여부
 */
import React, { useState, useEffect, useRef } from "react";
import { useAgentStore } from "../../store/agentStore";

// ── 연결 상태 배지 ────────────────────────────────────────────────────────────
function ConnectionBadge({ connected }: { connected: boolean }) {
  return (
    <span
      className={`inline-flex items-center gap-1 text-[10px] font-medium px-2 py-0.5 rounded-full
        ${connected
          ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-400"
          : "bg-red-100 text-red-600 dark:bg-red-900/40 dark:text-red-400"}`}
    >
      <span
        className={`w-1.5 h-1.5 rounded-full ${connected ? "bg-emerald-500 animate-pulse" : "bg-red-500"}`}
      />
      {connected ? "연결됨" : "연결 끊김"}
    </span>
  );
}

// ── 파이프라인 진행 스트립 ────────────────────────────────────────────────────
function PipelineProgressStrip() {
  const isAnalyzing = useAgentStore((s) => s.isAnalyzing);
  const anchor      = useAgentStore((s) => s.progressClockAnchor);
  const line        = useAgentStore((s) => s.progressLine);
  const legacy      = useAgentStore((s) => s.progressMessage);
  const [, setTick] = useState(0);

  useEffect(() => {
    if (!isAnalyzing) return;
    if (anchor == null && !line && !legacy) return;
    const id = window.setInterval(() => setTick((n) => n + 1), 100);
    return () => clearInterval(id);
  }, [isAnalyzing, anchor, line, legacy]);

  if (!isAnalyzing) return null;
  if (anchor == null && !line && !legacy) return null;

  const wall = new Date().toLocaleTimeString("ko-KR", {
    hour: "2-digit", minute: "2-digit", hour12: false,
  });
  const desc  = line?.message || legacy || "처리 중…";
  const stage = line?.stage;

  return (
    <div className="border-t border-gray-200/20 bg-transparent px-3 py-2 dark:border-gray-600/30">
      <div className="flex items-center gap-2 min-w-0 text-[11px]">
        <div
          className="w-3.5 h-3.5 flex-shrink-0 rounded-full border-2 border-sky-500/80 border-t-transparent animate-spin"
          aria-hidden
        />
        <span className="min-w-0 flex-1 truncate text-slate-700 dark:text-slate-200" title={desc}>
          {desc}
        </span>
        {stage && (
          <span className="shrink-0 text-[9px] px-1.5 py-0.5 rounded-md bg-slate-200/80 dark:bg-slate-700/80 text-slate-600 dark:text-slate-300 max-w-[7rem] truncate">
            {stage}
          </span>
        )}
        <span className="shrink-0 text-[9px] font-mono tabular-nums text-slate-500 dark:text-slate-500 border-l border-slate-200 dark:border-slate-700 pl-2">
          {wall}
        </span>
      </div>
    </div>
  );
}

// ── 분석 단계 텍스트 ──────────────────────────────────────────────────────────
const ANALYZING_STEPS = [
  "도면 데이터 파싱 중...",
  "시방서 규정 검색 중...",
  "위반 항목 분석 중...",
  "수정 대안 계산 중...",
  "리포트 생성 중...",
];

// ── Props ─────────────────────────────────────────────────────────────────────
interface AgentChatProps {
  onSend: (text: string) => void;
  isConnected: boolean;
  bottomSlot?: React.ReactNode;
  children?: React.ReactNode;
}

// ── 컴포넌트 ──────────────────────────────────────────────────────────────────
export default function AgentChat({
  onSend,
  isConnected,
  bottomSlot,
  children,
}: AgentChatProps) {
  const { messages, isAnalyzing } = useAgentStore();
  const [input, setInput]         = useState("");
  const [isWorking, setIsWorking] = useState(false);
  const [stepIdx, setStepIdx]     = useState(0);
  const prevMsgCount = useRef(messages.length);
  const stepTimer    = useRef<ReturnType<typeof setInterval> | null>(null);
  const textareaRef  = useRef<HTMLTextAreaElement>(null);

  // 새 agent 메시지 도착 → isWorking 해제
  useEffect(() => {
    if (messages.length > prevMsgCount.current) {
      const last = messages[messages.length - 1];
      if (last?.sender === "agent") setIsWorking(false);
    }
    prevMsgCount.current = messages.length;
  }, [messages]);

  // isAnalyzing 시작/종료 → 단계 텍스트 순환
  useEffect(() => {
    if (isAnalyzing) {
      setStepIdx(0);
      stepTimer.current = setInterval(() => {
        setStepIdx((i) => (i + 1) % ANALYZING_STEPS.length);
      }, 2200);
    } else {
      if (stepTimer.current) {
        clearInterval(stepTimer.current);
        stepTimer.current = null;
      }
    }
    return () => {
      if (stepTimer.current) clearInterval(stepTimer.current);
    };
  }, [isAnalyzing]);

  const handleSend = () => {
    if (!input.trim() || !isConnected) return;
    setIsWorking(true);
    onSend(input.trim());
    setInput("");
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleInput = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    e.target.style.height = "auto";
    e.target.style.height = `${Math.min(e.target.scrollHeight, 120)}px`;
  };

  const showLoader = isWorking || isAnalyzing;

  return (
    <div className="flex flex-col h-full bg-[#1e1e1e] text-gray-300">

      {/* 헤더 — 연결 상태 */}
      <div className="flex items-center justify-between px-3 py-2 border-b border-[#2a2a2a]">
        <span className="text-xs font-semibold text-gray-500 tracking-wide uppercase">
          CAD Agent
        </span>
        <ConnectionBadge connected={isConnected} />
      </div>

      {/* 메시지 스크롤 영역 */}
      <div className="flex-1 overflow-y-auto py-4">
        <div className="max-w-2xl mx-auto px-4 flex flex-col gap-4">
          {children}

          {/* 로딩 인디케이터 */}
          {showLoader && (
            <div className="flex items-start gap-2.5">
              <div className="mt-0.5 w-5 h-5 rounded-full bg-zinc-700 flex items-center justify-center shrink-0">
                <svg className="w-2.5 h-2.5 text-zinc-400" fill="currentColor" viewBox="0 0 8 8">
                  <circle cx="4" cy="4" r="3" />
                </svg>
              </div>
              <div className="flex flex-col gap-1.5">
                <span className="flex gap-1 pt-1.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-zinc-500 animate-bounce [animation-delay:0ms]" />
                  <span className="w-1.5 h-1.5 rounded-full bg-zinc-500 animate-bounce [animation-delay:150ms]" />
                  <span className="w-1.5 h-1.5 rounded-full bg-zinc-500 animate-bounce [animation-delay:300ms]" />
                </span>
                {isAnalyzing && (
                  <span key={stepIdx} className="text-[11px] text-zinc-500 animate-pulse">
                    {ANALYZING_STEPS[stepIdx]}
                  </span>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* 파이프라인 진행 스트립 */}
      <PipelineProgressStrip />

      {/* 입력 영역 */}
      <div className="shrink-0 py-3 border-t border-zinc-800">
        <div className="max-w-2xl mx-auto px-4">
          {bottomSlot && <div className="pb-2">{bottomSlot}</div>}
          <div className="relative flex items-end bg-zinc-800/60 border border-zinc-700/60 rounded-xl focus-within:border-zinc-500 transition-colors">
            <textarea
              ref={textareaRef}
              value={input}
              onChange={handleInput}
              onKeyDown={handleKeyDown}
              disabled={!isConnected}
              className="flex-1 max-h-36 py-2.5 pl-3.5 pr-11 bg-transparent text-[13px] text-gray-200 placeholder-zinc-600 focus:outline-none resize-none disabled:opacity-40"
              placeholder={isConnected ? "메시지를 입력하세요... (Shift+Enter: 줄바꿈)" : "서버 연결 중..."}
              rows={1}
            />
            <button
              type="button"
              onClick={handleSend}
              disabled={!input.trim() || !isConnected}
              className="absolute right-2 bottom-2 p-1.5 rounded-lg text-zinc-500 hover:text-zinc-200 hover:bg-zinc-700 disabled:opacity-30 disabled:cursor-not-allowed transition-all"
              title="전송 (Enter)"
            >
              <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 19l9 2-9-18-9 18 9-2zm0 0v-8" />
              </svg>
            </button>
          </div>
        </div>
      </div>

    </div>
  );
}
