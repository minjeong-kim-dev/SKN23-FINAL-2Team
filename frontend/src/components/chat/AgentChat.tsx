/*
 * File        : frontend/src/components/chat/AgentChat.tsx
 * Author      : 김지우
 * Create      : 2026-03-31
 * Modified    : 2026-04-24 — 실시간 경과 타이머 + 전송 시각(초) + 파이프라인 한 줄
 * Description : AI 에이전트 대화 창 — 백엔드 연동 상태·진행 메시지 실시간 표시
 */

import { useState, useEffect, useRef } from "react";
import { useAgentStore } from "../../store/agentStore";
import { useSocket } from "../../hooks/useSocket";

function ConnectionBadge({ connected }: { connected: boolean }) {
  return (
    <span className={`inline-flex items-center gap-1 text-[10px] font-medium px-2 py-0.5 rounded-full
      ${connected
        ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-400"
        : "bg-red-100 text-red-600 dark:bg-red-900/40 dark:text-red-400"}`}>
      <span className={`w-1.5 h-1.5 rounded-full ${connected ? "bg-emerald-500 animate-pulse" : "bg-red-500"}`} />
      {connected ? "연결됨" : "연결 끊김"}
    </span>
  );
}

function formatTime(id: string) {
  const ts = parseInt(id, 10);
  if (isNaN(ts) || ts < 1000000000000) return "";
  const d = new Date(ts);
  return d.toLocaleTimeString("ko-KR", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

/** 전송 직후 말풍선 모서리용 — 짧게 */
function formatTimeCompact(id: string) {
  const ts = parseInt(id, 10);
  if (isNaN(ts) || ts < 1000000000000) return "";
  const d = new Date(ts);
  return d.toLocaleTimeString("ko-KR", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function PipelineProgressStrip() {
  const isAnalyzing = useAgentStore((s) => s.isAnalyzing);
  const anchor = useAgentStore((s) => s.progressClockAnchor);
  const line = useAgentStore((s) => s.progressLine);
  const legacy = useAgentStore((s) => s.progressMessage);
  const [, setTick] = useState(0);

  useEffect(() => {
    if (!isAnalyzing) return;
    if (anchor == null && !line && !legacy) return;
    const id = window.setInterval(() => setTick((n) => n + 1), 100);
    return () => clearInterval(id);
  }, [isAnalyzing, anchor, line, legacy]);

  if (!isAnalyzing) return null;
  if (anchor == null && !line && !legacy) return null;

  const now = Date.now();
  const wall = new Date(now).toLocaleTimeString("ko-KR", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
  const desc = line?.message || legacy || "처리 중…";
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

export default function AgentChat() {
  const { messages, isAnalyzing, progressLine, progressClockAnchor, addMessage } = useAgentStore();
  const { sendMessage, isConnected } = useSocket();
  const [input, setInput] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // 새 메시지마다 자동 스크롤
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isAnalyzing, progressLine, progressClockAnchor]);

  const handleSend = () => {
    const text = input.trim();
    if (!text) return;
    if (!isConnected) {
      addMessage({ id: Date.now().toString(), sender: "system", text: "⚠ 서버와 연결되지 않았습니다. 잠시 후 다시 시도하세요." });
      return;
    }

    addMessage({ id: Date.now().toString(), sender: "user", text });

    if (text.includes("추출") || text.includes("분석")) {
      sendMessage("EXTRACT_DATA", {});
    } else {
      sendMessage("USER_CHAT", { text });
    }

    setInput("");
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleInput = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    // 자동 높이 조절 (최대 5줄)
    e.target.style.height = "auto";
    e.target.style.height = `${Math.min(e.target.scrollHeight, 120)}px`;
  };

  return (
    <div className="flex flex-col h-full bg-white dark:bg-transparent transition-colors duration-200">

      {/* 헤더 — 연결 상태 */}
      <div className="flex items-center justify-between px-3 py-2 border-b border-gray-100 dark:border-[#2a2a2a]">
        <span className="text-xs font-semibold text-gray-500 dark:text-gray-400 tracking-wide uppercase">
          CAD Agent
        </span>
        <ConnectionBadge connected={isConnected} />
      </div>

      {/* 메시지 영역 */}
      <div className="flex-1 overflow-y-auto px-3 py-3 space-y-2 scrollbar-thin">
        {messages.map((msg) => {
          const isUser = msg.sender === "user";
          const isSystem = msg.sender === "system";
          const time = formatTime(msg.id);

          if (isSystem) {
            return (
              <div key={msg.id} className="flex justify-center">
                <span className="text-[11px] text-amber-600 dark:text-amber-400 bg-amber-50 dark:bg-amber-900/20
                  px-3 py-1 rounded-full border border-amber-200 dark:border-amber-800/50">
                  {msg.text}
                </span>
              </div>
            );
          }

          if (isUser) {
            const tc = formatTimeCompact(msg.id);
            return (
              <div key={msg.id} className="flex flex-col items-end gap-0.5">
                <div className="relative max-w-[88%] min-w-[4rem] rounded-2xl rounded-br-md shadow-sm bg-gradient-to-br from-blue-600 to-blue-700 text-white pl-3 pr-2 py-2">
                  {tc && (
                    <span className="mb-1 block text-right text-[9px] font-medium tabular-nums tracking-tight text-blue-100/90">
                      {tc}
                    </span>
                  )}
                  <p className="text-sm leading-relaxed whitespace-pre-wrap pr-0.5">{msg.text}</p>
                </div>
              </div>
            );
          }

          return (
            <div key={msg.id} className="flex flex-col items-start">
              <div
                className="max-w-[88%] px-3 py-2 rounded-2xl text-sm leading-relaxed shadow-sm
                bg-gray-100 dark:bg-[#2b2b2b] text-gray-800 dark:text-gray-200 rounded-bl-sm"
              >
                {msg.text}
              </div>
              {time && (
                <span className="text-[9px] text-gray-400 dark:text-gray-600 mt-0.5 px-1 tabular-nums">
                  {time}
                </span>
              )}
            </div>
          );
        })}

        <div ref={bottomRef} />
      </div>

      <PipelineProgressStrip />

      {/* 입력 영역 */}
      <div className="p-2.5 border-t border-gray-200 dark:border-[#333333]">
        <div className="flex items-end gap-2">
          <textarea
            ref={textareaRef}
            rows={1}
            value={input}
            onChange={handleInput}
            onKeyDown={handleKeyDown}
            disabled={isAnalyzing}
            className="flex-1 px-3 py-2 rounded-xl text-sm resize-none focus:outline-none transition-colors duration-200
                       bg-gray-50 border border-gray-200 text-gray-900 placeholder-gray-400 focus:border-blue-400
                       dark:bg-[#1e1e1e] dark:border-[#444] dark:text-gray-100 dark:placeholder-gray-600 dark:focus:border-blue-500
                       disabled:opacity-50 disabled:cursor-not-allowed"
            placeholder={isAnalyzing ? "분석 중..." : "명령 또는 질문을 입력하세요... (Shift+Enter: 줄바꿈)"}
            style={{ minHeight: "38px", maxHeight: "120px" }}
          />
          <button
            onClick={handleSend}
            disabled={isAnalyzing || !input.trim()}
            className="p-2 rounded-xl transition-colors duration-200 flex-shrink-0
                       bg-blue-600 hover:bg-blue-700 text-white
                       dark:bg-blue-500 dark:hover:bg-blue-400
                       disabled:opacity-40 disabled:cursor-not-allowed"
            title="전송 (Enter)"
          >
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
              <path d="M3.105 2.288a.75.75 0 00-.826.95l1.414 4.926A1.5 1.5 0 005.135 9.25h6.115a.75.75 0 010 1.5H5.135a1.5 1.5 0 00-1.442 1.086l-1.414 4.926a.75.75 0 00.826.95 28.897 28.897 0 0015.293-7.155.75.75 0 000-1.114A28.897 28.897 0 003.105 2.288z" />
            </svg>
          </button>
        </div>
      </div>
    </div>
  );
}
