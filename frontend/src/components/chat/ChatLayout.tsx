import React from "react";
import { C } from "../../constants/theme";
import AgentSelectGrid from "./AgentSelectGrid";

export function Header({
  agent,
  dwg,
  onShowList,
  onNewChat,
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
    <header className="relative z-30 flex h-9 shrink-0 items-center gap-2 px-2 sm:px-3" style={{ borderBottom: `1px solid ${C.border}`, background: C.panel }}>
      {onShowList && (
        <button type="button" onClick={onShowList} className="shrink-0 rounded px-2 py-0.5 text-[11px] font-medium transition-colors hover:text-gray-200" style={{ color: C.textSub, border: `1px solid ${C.border}` }}>
          목록
        </button>
      )}

      <button type="button" onClick={() => setOpen((v) => !v)} className="flex min-w-0 max-w-full flex-1 items-center gap-1 rounded px-2 py-0.5 text-left text-[13px] font-semibold transition-colors" style={{ background: open ? C.hoverStrong : "transparent", color: C.textPrimary }}>
        <span className="truncate">{agent} Agent</span>
        <span className="shrink-0 text-[10px]" style={{ color: C.textMuted }}>▾</span>
      </button>

      {activeCount > 0 && (
        <div className="flex items-center rounded bg-blue-900/40 border border-blue-800/60 overflow-hidden">
          <span className="shrink-0 px-1.5 py-0.5 text-[10px] text-blue-300 font-medium">{activeCount} 선택됨</span>
          <button type="button" onClick={onClearSelection} className="shrink-0 px-1.5 py-0.5 text-[10px] text-blue-400 hover:bg-blue-800/80 hover:text-white transition-colors" title="선택 객체 초기화">✕</button>
        </div>
      )}
      {dwg && <span className="ml-auto hidden min-w-0 max-w-[40%] truncate text-[10px] font-mono sm:inline" style={{ color: C.textMuted }}>{dwg}</span>}
      {onNewChat && (
        <button type="button" onClick={onNewChat} className="ml-auto shrink-0 flex items-center justify-center w-6 h-6 rounded transition-colors hover:text-gray-200" style={{ color: C.textSub, border: `1px solid ${C.border}` }} title="새 채팅">+</button>
      )}

      {open && (
        <>
          <div className="fixed inset-0 z-10" onClick={() => setOpen(false)} />
          <div className="absolute left-0 right-0 top-full z-20 max-h-[min(85vh,420px)] p-1.5 sm:p-2" style={{ width: "100%", maxWidth: "100vw" }}>
            <div className="mx-auto w-full max-w-sm overflow-y-auto overflow-x-hidden rounded-lg p-2 shadow-lg" style={{ background: C.card, border: `1px solid ${C.border}` }}>
              <p className="mb-1.5 text-[10px] font-medium" style={{ color: C.textMuted }}>에이전트 선택 (4)</p>
              <AgentSelectGrid selectedId={agent} onPick={(id) => { setOpen(false); onAgentChange?.(id); }} variant="header" />
            </div>
          </div>
        </>
      )}
    </header>
  );
}

export function TabBar({ activeTab, onTabChange, reviewPendingCount, rightContent }: any) {
  return (
    <div className="flex items-center justify-between border-b border-gray-700 bg-[#252526] pr-2">
      <div className="flex">
        {(["chat", "violations"] as const).map((tab) => (
          <button key={tab} onClick={() => onTabChange(tab)} className={`px-4 py-2 text-xs relative ${activeTab === tab ? "text-white" : "text-gray-400"}`}>
            {tab === "chat" ? "채팅" : "수정 및 검토"}
            {tab === "violations" && reviewPendingCount > 0 && (
              <span className="ml-1 px-1.5 py-0.5 bg-amber-600 text-white rounded text-[10px]">{reviewPendingCount}</span>
            )}
            {activeTab === tab && <div className="absolute bottom-0 left-0 w-full h-[2px] bg-blue-500" />}
          </button>
        ))}
      </div>
      <div className="flex items-center gap-1.5">
        {rightContent}
      </div>
    </div>
  );
}

export function InputBar({ input, setInput, onKey, onSend, placeholder, disabled = false }: any) {
  return (
    <div className="p-3">
      <div className="flex rounded p-1 transition-colors" style={{ background: "#252526", border: `1px solid ${disabled ? "#3c3c3c" : "#555"}`, opacity: disabled ? 0.6 : 1 }}>
        <textarea value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={onKey} placeholder={placeholder} disabled={disabled} className="flex-1 bg-transparent text-[12px] text-white outline-none resize-none" rows={1} />
        <button onClick={onSend} disabled={disabled} className="p-1 transition-colors" style={{ color: disabled ? "#555" : "#0078d4", cursor: disabled ? "not-allowed" : "pointer" }}>전송</button>
      </div>
    </div>
  );
}