import React from "react";
import { C, AGENT_CARDS } from "../../constants/theme";

export default function AgentSelectGrid({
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