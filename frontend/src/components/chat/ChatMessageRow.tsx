import React, { useState, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { C } from "../../constants/theme";
import { getMessageTimeMs, formatMessageWallTime, formatTimestamp } from "../../utils/formatters";
import { normalizeChatMarkdown } from "../../utils/normalizeChatMarkdown";
import type { Message } from "../../store/agentStore";
import { Bot, Sparkles, Send, List } from "lucide-react";
import chatLogo from "../../assets/ui/chat_logo.png";

export function CopyBtn({ text }: { text: string }) {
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
        <svg className="w-3 h-3" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M5 13l4 4L19 7" /></svg>
      ) : (
        <svg className="w-3 h-3" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z" /></svg>
      )}
    </button>
  );
}

export function useTypewriter(fullText: string, enabled: boolean) {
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
  }, [fullText, enabled, charsPerTick]);

  return { displayed, done };
}

export const chatMdComponents = {
  h1: ({ children }: any) => <h1 className="text-[13px] font-bold text-gray-100 mt-3 mb-1 first:mt-0">{children}</h1>,
  h2: ({ children }: any) => <h2 className="text-[12px] font-semibold text-gray-100 mt-2.5 mb-1 first:mt-0">{children}</h2>,
  h3: ({ children }: any) => <h3 className="text-[12px] font-semibold text-gray-200 mt-2 mb-0.5 first:mt-0">{children}</h3>,
  h4: ({ children }: any) => <h4 className="text-[11px] font-semibold text-gray-300 mt-1.5 mb-0.5 first:mt-0">{children}</h4>,
  p: ({ children }: any) => <p className="text-[12px] mb-2 last:mb-0 leading-[1.75] text-gray-200">{children}</p>,
  ul: ({ children }: any) => <ul className="list-disc pl-4 my-1.5 space-y-0.5 marker:text-zinc-600">{children}</ul>,
  ol: ({ children }: any) => <ol className="list-decimal pl-4 my-1.5 space-y-0.5">{children}</ol>,
  li: ({ children }: any) => <li className="text-[12px] leading-relaxed text-gray-200">{children}</li>,
  strong: ({ children }: any) => <strong className="font-semibold text-gray-100">{children}</strong>,
  em: ({ children }: any) => <em className="italic text-zinc-400">{children}</em>,
  hr: () => <hr className="my-2 border-t border-zinc-800" />,
  code: ({ children, className }: any) => <code className={`${className || ""} rounded bg-zinc-800/90 px-1.5 py-0.5 text-[11px] font-mono text-emerald-300 border border-zinc-700/40`}>{children}</code>,
  table: ({ children }: any) => <div className="my-1.5 w-full max-w-full overflow-x-auto"><table className="w-max min-w-[min(100%,48rem)] border-collapse border border-zinc-600 text-[11px]">{children}</table></div>,
  thead: ({ children }: any) => <thead className="bg-zinc-800/90">{children}</thead>,
  tbody: ({ children }: any) => <tbody>{children}</tbody>,
  tr: ({ children }: any) => <tr className="border-zinc-600">{children}</tr>,
  th: ({ children }: any) => <th className="border border-zinc-600 px-1.5 py-0.5 text-left font-semibold text-gray-100 whitespace-pre-wrap break-words max-w-[20rem]">{children}</th>,
  td: ({ children }: any) => <td className="border border-zinc-600 px-1.5 py-0.5 align-top text-gray-200 whitespace-pre-wrap break-words max-w-[20rem] [&>p]:m-0">{children}</td>,
  pre: ({ children }: any) => <pre className="my-2 rounded-lg bg-zinc-900 border border-zinc-800 px-3 py-2.5 overflow-x-auto text-[11px] font-mono leading-relaxed">{children}</pre>,
  blockquote: ({ children }: any) => <blockquote className="border-l-2 border-zinc-700 pl-3 my-1.5 text-zinc-400 italic">{children}</blockquote>,
  a: ({ children, href }: any) => <a href={href} target="_blank" rel="noopener noreferrer" className="text-blue-400 underline underline-offset-2 hover:text-blue-300 transition-colors">{children}</a>,
};

function Avatar() {
  return (
    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-blue-500/30 bg-white shadow-inner overflow-hidden">
      <img src={chatLogo} alt="AI Avatar" className="h-full w-full object-cover" />
    </div>
  );
}

export default function ChatMessageRow({ message: m }: { message: Message }) {
  const wall = getMessageTimeMs(m);
  const timeStr = wall != null ? formatMessageWallTime(wall) : null;
  const { displayed, done } = useTypewriter(m.text, m.streaming === true);

  if (m.sender === "user") {
    return (
      <div className="flex w-full flex-col items-end gap-1 px-2">
        <div className="max-w-[85%] rounded-2xl rounded-tr-sm bg-[#e5e5e5] px-4 py-2.5 text-sm font-medium leading-relaxed text-black shadow-md">
          {m.text}
        </div>
        <div className="flex items-center gap-2 pr-1">
          <CopyBtn text={m.text} />
          {timeStr && (
            <span className="text-[10px] text-slate-500 tabular-nums">{timeStr}</span>
          )}
        </div>
      </div>
    );
  }

  if (m.sender === "agent") {
    return (
      <div className="flex w-full items-start gap-3 px-2">
        <Avatar />
        <div className="flex flex-1 flex-col gap-1 items-start">
          <div className="max-w-[95%] rounded-2xl rounded-tl-sm border border-slate-700/50 bg-slate-800/80 px-4 py-2.5 text-sm leading-relaxed text-slate-100 shadow-md backdrop-blur-sm">
            <div className="[&:empty]:hidden">
              <ReactMarkdown remarkPlugins={[remarkGfm]} components={chatMdComponents as any}>
                {normalizeChatMarkdown(displayed)}
              </ReactMarkdown>
              {!done && (
                <span className="inline-block w-0.5 h-3.5 ml-0.5 bg-sky-400 align-middle animate-[blink_0.8s_step-end_infinite]" />
              )}
            </div>
          </div>
          <div className="flex items-center gap-2 pl-1">
            {timeStr && (
              <span className="text-[10px] text-slate-600 tabular-nums">{timeStr}</span>
            )}
            <CopyBtn text={m.text} />
          </div>
        </div>
      </div>
    );
  }
  return null;
}