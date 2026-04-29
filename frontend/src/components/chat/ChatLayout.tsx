import React from "react";
import { C } from "../../constants/theme";
import AgentSelectGrid from "./AgentSelectGrid";
import { Bot, List, Plus, Send, Square, ArrowRight } from "lucide-react";

import mainLogo from "../../assets/ui/main_logo.png";

/* ================= HEADER ================= */

export function Header({
  onShowList,
  onNewChat,
  isConnected,
}: any) {
  const [isMenuOpen, setIsMenuOpen] = React.useState(false);

  return (
    <header className="relative z-50 flex h-16 items-center justify-between border-b border-slate-800 bg-[#07111f] px-4 backdrop-blur-md">
      
      {/* LEFT */}
      <div className="flex items-center gap-4">
        <img 
          src={mainLogo} 
          alt="Cadence AI Logo"
          className="h-18 object-contain select-none"
          draggable={false}
          style={{
            filter: "invert(1) hue-rotate(180deg) brightness(1.2)",
            mixBlendMode: "screen",
            userSelect: "none",
            pointerEvents: "none"
          }}
        />

        <div className={`flex items-center justify-center p-1.5 rounded-full border transition-all duration-300 ${
          isConnected 
            ? "bg-slate-900/80 border-emerald-500/20 shadow-[0_0_10px_rgba(16,185,129,0.1)]" 
            : "bg-slate-900/80 border-red-500/20 shadow-[0_0_10px_rgba(239,68,68,0.1)]"
        }`}>
          <div className={`h-1.5 w-1.5 rounded-full ${isConnected ? "bg-emerald-500 animate-pulse" : "bg-red-500"}`} />
        </div>
      </div>

      {/* MOBILE HAMBURGER */}
      <button 
        onClick={() => setIsMenuOpen(!isMenuOpen)}
        className="flex md:hidden p-2 rounded-xl border border-slate-700 bg-slate-800/40 text-slate-300 hover:text-white transition-all active:scale-95"
      >
        <List className="h-5 w-5" />
      </button>

      {/* RIGHT (Desktop) */}
      <div className="hidden md:flex items-center gap-2">
        {onShowList && (
          <button
            onClick={onShowList}
            className="flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800/60 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-700 hover:text-white transition"
          >
            <List className="h-4 w-4" />
            목록
          </button>
        )}

        {onNewChat && (
          <button
            onClick={onNewChat}
            className="flex items-center gap-1 rounded-xl bg-[#0b4a94] px-3 py-1.5 text-xs font-semibold text-white shadow-md hover:scale-105 hover:bg-[#0d59b0] transition"
          >
            <Plus className="h-4 w-4" />
            새 채팅
          </button>
        )}
      </div>

      {/* MOBILE DROPDOWN */}
      {isMenuOpen && (
        <div className="absolute inset-x-0 top-full z-40 flex flex-col gap-2 border-b border-slate-800 bg-[#07111f]/95 p-4 backdrop-blur-xl md:hidden animate-in slide-in-from-top-2 duration-200">
          {onShowList && (
            <button
              onClick={() => { onShowList(); setIsMenuOpen(false); }}
              className="flex w-full items-center justify-center gap-2 rounded-xl border border-slate-700 bg-slate-800/60 py-3 text-sm text-slate-300"
            >
              <List className="h-4 w-4" /> 목록 보기
            </button>
          )}
          {onNewChat && (
            <button
              onClick={() => { onNewChat(); setIsMenuOpen(false); }}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#0b4a94] py-3 text-sm font-semibold text-white shadow-lg"
            >
              <Plus className="h-4 w-4" /> 새 채팅 시작
            </button>
          )}
        </div>
      )}

    </header>
  );
}



/* ================= TAB ================= */

export function TabBar({
  activeTab,
  onTabChange,
  reviewPendingCount,
  rightContent,
  dwg,
}: any) {
  return (
    <div className="flex items-center justify-between border-b border-slate-800 bg-[#020817] px-2">

      {/* LEFT TABS */}
      <div className="flex gap-1">
        {(["chat", "violations"] as const).map((tab) => {
          const active = activeTab === tab;

          return (
            <button
              key={tab}
              onClick={() => onTabChange(tab)}
              className={`relative px-4 py-2 text-sm font-medium transition ${
                active
                  ? "text-white"
                  : "text-slate-500 hover:text-white"
              }`}
            >
              {tab === "chat" ? "채팅" : "수정 및 검토"}

              {/* BADGE */}
              {tab === "violations" && reviewPendingCount > 0 && (
                <span className="ml-2 rounded-full bg-amber-500 px-2 py-[2px] text-[10px] text-white">
                  {reviewPendingCount}
                </span>
              )}

              {/* ACTIVE BAR */}
              {active && (
                <div className="absolute bottom-0 left-0 h-[2px] w-full bg-gradient-to-r from-blue-500 to-cyan-400" />
              )}
            </button>
          );
        })}
      </div>

      {/* RIGHT */}
      <div className="flex items-center gap-3 pr-2">
        {dwg && (
          <span className="text-[10px] text-slate-500 font-mono">{dwg}</span>
        )}
        <div className="flex items-center gap-2">{rightContent}</div>
      </div>
    </div>
  );
}

/* ================= INPUT ================= */

export function InputBar({
  input,
  setInput,
  onKey,
  onSend,
  onStop,
  placeholder,
  disabled = false,
  loading = false,
}: any) {
  const textareaRef = React.useRef<HTMLTextAreaElement>(null);

  React.useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
      textareaRef.current.style.height = `${textareaRef.current.scrollHeight}px`;
    }
  }, [input]);

  return (
    <div className="p-4 bg-[#020617]">
      <div
        className={`relative flex items-end gap-3 rounded-[25px] px-5 py-3 transition-all duration-300 ${
          disabled
            ? "bg-slate-900/20 border border-slate-800/50 opacity-50"
            : "bg-[#0f172a] border border-slate-700/50"
        }`}
      >
        <textarea
          ref={textareaRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKey}
          placeholder={placeholder}
          disabled={disabled}
          rows={1}
          className="flex-1 bg-transparent text-[15px] leading-relaxed text-slate-100 outline-none focus:ring-0 focus-visible:!outline-none border-none placeholder:text-slate-500 resize-none max-h-60 py-1.5 no-scrollbar"
          style={{ boxShadow: 'none' }}
        />

        {/* ACTION BUTTON */}
        <div className="flex shrink-0 items-center mb-0.5">
          {loading ? (
            <button
              type="button"
              onClick={onStop}
              className="flex h-9 w-9 items-center justify-center rounded-full bg-red-500/10 border border-red-500/30 text-red-500 hover:bg-red-500/20 transition-all active:scale-90"
            >
              <Square className="h-4 w-4 fill-red-500" />
            </button>
          ) : (
            <button
              onClick={() => {
                if (!disabled && input.trim()) onSend();
              }}
              disabled={disabled || !input.trim()}
              className="flex h-9 w-9 items-center justify-center rounded-full bg-[#0b4a94] text-white shadow-md hover:bg-[#0d59b0] hover:scale-105 active:scale-95 transition-all disabled:opacity-20 disabled:grayscale disabled:scale-100"
            >
              <ArrowRight className="h-5 w-5" />
            </button>
          )}
        </div>
      </div>
    </div>
  );
}