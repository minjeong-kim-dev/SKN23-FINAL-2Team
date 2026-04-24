/*
 * File        : frontend/src/components/chat/AgentChat.tsx
 * Author      : 김지우
 * Create      : 2026-03-31
 * Modified    : 2026-04-24 (타이핑 로딩 / isAnalyzing 연동)
 * Description : 채팅 UI 레이아웃 컨테이너
 *               - children    : 메시지 목록 · 도메인 불일치 카드 등 App.tsx가 주입
 *               - bottomSlot  : 입력창 위에 렌더할 검토버튼 등
 *               - isWorking   : 전송 후 첫 agent 응답 전까지 로딩 표시
 *               - isAnalyzing : 도면 AI 분석 중(리뷰 모드) 로딩 표시
 */
import { useState, useEffect, useRef } from "react";
import { useAgentStore } from "../../store/agentStore";

interface AgentChatProps {
  onSend: (text: string) => void;
  isConnected: boolean;
  bottomSlot?: React.ReactNode;
  children?: React.ReactNode;
}

/** 단계별 로딩 텍스트 — isAnalyzing(도면 검토) 전용 */
const ANALYZING_STEPS = [
  "도면 데이터 파싱 중...",
  "시방서 규정 검색 중...",
  "위반 항목 분석 중...",
  "수정 대안 계산 중...",
  "리포트 생성 중...",
];

export default function AgentChat({ onSend, isConnected, bottomSlot, children }: AgentChatProps) {
  const { messages, isAnalyzing } = useAgentStore();
  const [input, setInput] = useState("");
  const [isWorking, setIsWorking] = useState(false);
  const [stepIdx, setStepIdx] = useState(0);
  const prevMsgCount = useRef(messages.length);
  const stepTimer = useRef<ReturnType<typeof setInterval> | null>(null);

  /* 새 agent 메시지 도착 → isWorking 해제 */
  useEffect(() => {
    if (messages.length > prevMsgCount.current) {
      const last = messages[messages.length - 1];
      if (last?.sender === "agent") setIsWorking(false);
    }
    prevMsgCount.current = messages.length;
  }, [messages]);

  /* isAnalyzing 시작/종료 → 단계 텍스트 순환 */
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
    onSend(input);
    setInput("");
  };

  const showLoader = isWorking || isAnalyzing;

  return (
    <div className="flex-1 flex flex-col min-h-0 bg-[#1e1e1e] text-gray-300">
      {/* 메시지 스크롤 영역 */}
      <div className="flex-1 overflow-y-auto py-5">
        <div className="max-w-2xl mx-auto px-4 flex flex-col gap-5">
          {children}

          {/* 로딩 인디케이터 */}
          {showLoader && (
            <div className="flex items-start gap-2.5">
              {/* 아이콘 자리 */}
              <div className="mt-0.5 w-5 h-5 rounded-full bg-zinc-700 flex items-center justify-center shrink-0">
                <svg className="w-2.5 h-2.5 text-zinc-400" fill="currentColor" viewBox="0 0 8 8">
                  <circle cx="4" cy="4" r="3" />
                </svg>
              </div>

              <div className="flex flex-col gap-1.5">
                {/* 바운싱 도트 */}
                <span className="flex gap-1 pt-1.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-zinc-500 animate-bounce [animation-delay:0ms]" />
                  <span className="w-1.5 h-1.5 rounded-full bg-zinc-500 animate-bounce [animation-delay:150ms]" />
                  <span className="w-1.5 h-1.5 rounded-full bg-zinc-500 animate-bounce [animation-delay:300ms]" />
                </span>

                {/* 분석 단계 텍스트 (도면 검토 시) */}
                {isAnalyzing && (
                  <span
                    key={stepIdx}
                    className="text-[11px] text-zinc-500 animate-pulse"
                  >
                    {ANALYZING_STEPS[stepIdx]}
                  </span>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* 입력 영역 */}
      <div className="shrink-0 py-3 border-t border-zinc-800">
        <div className="max-w-2xl mx-auto px-4">
          {bottomSlot && <div className="pb-2">{bottomSlot}</div>}
          <div className="relative flex items-end bg-zinc-800/60 border border-zinc-700/60 rounded-xl focus-within:border-zinc-500 transition-colors">
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  handleSend();
                }
              }}
              disabled={!isConnected}
              className="flex-1 max-h-36 py-2.5 pl-3.5 pr-11 bg-transparent text-[13px] text-gray-200 placeholder-zinc-600 focus:outline-none resize-none disabled:opacity-40"
              placeholder={isConnected ? "메시지를 입력하세요..." : "서버 연결 중..."}
              rows={1}
            />
            <button
              type="button"
              onClick={handleSend}
              disabled={!input.trim() || !isConnected}
              className="absolute right-2 bottom-2 p-1.5 rounded-lg text-zinc-500 hover:text-zinc-200 hover:bg-zinc-700 disabled:opacity-30 disabled:cursor-not-allowed transition-all"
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
