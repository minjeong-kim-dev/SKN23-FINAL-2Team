/*
 * File      : src/components/chat/ChatStatusStrip.tsx
 * Author    : 김지우, 김다빈
 * Create    : 2026-04-27 (분리)
 */

import React, { useState, useEffect, useMemo } from "react";
import { useAgentStore } from "../../store/agentStore";
import { C } from "../../constants/theme";

const CLIENT_STATUS_ROTATE_MS = 1800;
const CLIENT_LIVE_UI_MS = 100;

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

export default function ChatStatusStrip({ agentName }: { agentName: string }) {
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