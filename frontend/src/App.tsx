/*
 * File        : frontend/src/App.tsx
 * Author      : 김지우, 김다빈
 * Create      : 2026-03-31
 * Modified    : 2026-04-06
 * Description : AutoCAD Agent 채팅 UI 및 시방서 관리 모달 분기 처리
 *
 *   React에서는 에이전트를 선택하지 않는다.
 *   AutoCAD 리본에서 에이전트 버튼 클릭 → C#이 OPEN_AGENT 메시지 전송
 *   → React는 해당 에이전트의 과거 채팅 세션 목록을 메인 화면에 표시
 *   → 사용자가 세션 클릭하면 해당 대화로 진입
 *   → 또는 하단 입력란에 바로 타이핑하면 새 대화 생성
 * 
 * Modification History :
 *   - 2026-03-31 (김지우) : 초기 구조 생성
 *   - 2026-04-05 (김다빈) : 도면 분석 및 검토 기능 구현
 *   - 2026-04-06 (김지우) : URL 파라미터(?view=spec)를 통한 독립 모달 렌더링 구조 적용
 */

import React, { useState, useEffect, useRef, useCallback } from 'react';
import { listenFromCad, sendToCad } from './api/interop';
import {
  fetchSessionList, fetchSessionMessages, createSession,
  addMessage, deleteSession,
  type SessionSummary,
} from './api/chatApi';

// 시방서 관리 모달 컴포넌트 임포트
import SpecManagerModal from './components/spec/SpecManagerModal';

// ── 타입 ──────────────────────────────────────────────────────────
type ViolationInfo = {
  id: string;
  severity: 'Critical' | 'Major' | 'Minor';
  rule: string;
  description: string;
  suggestion: string;
  auto_fix: { type: string; attribute_tag?: string; new_value?: string } | null;
};

type AnnotatedEntity = {
  handle: string; type: string; layer: string;
  bbox: { x1: number; y1: number; x2: number; y2: number };
  violation: ViolationInfo;
};

type UiMessage = { sender: 'agent' | 'user'; text: React.ReactNode };

// ── 화면 상태 ─────────────────────────────────────────────────────
type View = 'idle' | 'sessions' | 'chat';

// ── 더미 ──────────────────────────────────────────────────────────
const DUMMY_VIOLATIONS: AnnotatedEntity[] = [
  {
    handle: '1', type: 'BLOCK', layer: 'E-CABLE',
    bbox: { x1: 0, y1: 0, x2: 10, y2: 10 },
    violation: {
      id: 'V001', severity: 'Critical', rule: 'KEC 142.6',
      description: '접지선 단면적 부족 (2.5SQ → 최소 4.0SQ)',
      suggestion: 'CABLE_SQ 속성을 4.0으로 변경',
      auto_fix: { type: 'ATTRIBUTE', attribute_tag: 'CABLE_SQ', new_value: '4.0' }
    }
  },
  {
    handle: '2', type: 'LINE', layer: 'P-PIPE',
    bbox: { x1: 0, y1: 0, x2: 10, y2: 10 },
    violation: {
      id: 'V002', severity: 'Major', rule: 'ASME B31.3',
      description: '배관 최소 두께 미달 (Sch.40 → Sch.80)',
      suggestion: '스펙을 Sch.80으로 변경', auto_fix: null
    }
  },
];

const isInWebView = () => !!(window as any).chrome?.webview;
const fmtDate = (iso: string) => {
  const d = new Date(iso);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
};

// ══════════════════════════════════════════════════════════════════
//  1. 최상위 라우터 컴포넌트 (URL 파라미터 분기)
// ══════════════════════════════════════════════════════════════════
export default function App() {
  // 1. 더 확실한 파라미터 체크 방식 (window.location.search 직접 확인)
  const isSpecView = window.location.search.includes('view=spec');

  // 2. 분기 처리 (모든 Hook 선언보다 위에 두는 것이 안전합니다)
  if (isSpecView) {
    return (
      <div className="w-full h-screen bg-[#1e1e24] overflow-hidden m-0 p-0 flex">
        <SpecManagerModal
          isOpen={true}
          onClose={() => {
            const win = window as any;
            if (win.chrome?.webview) {
              win.chrome.webview.postMessage("CLOSE_MODAL");
            }
          }}
        />
      </div>
    );
  }

  // 3. 일반 채팅창(팔레트)인 경우
  return <ChatApp />;
}

// ══════════════════════════════════════════════════════════════════
//  2. 기존 채팅 앱 컴포넌트
// ══════════════════════════════════════════════════════════════════
function ChatApp() {
  const [view, setView] = useState<View>('idle');
  const [agent, setAgent] = useState('');
  const [dwg, setDwg] = useState('');
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [sessionId, setSessionId] = useState('');
  const [chat, setChat] = useState<UiMessage[]>([]);
  const [violations, setViolations] = useState<AnnotatedEntity[]>([]);
  const [resolved, setResolved] = useState<Set<string>>(new Set());
  const [reviewing, setReviewing] = useState(false);
  const [input, setInput] = useState('');

  const endRef = useRef<HTMLDivElement>(null);

  // ── React 마운트 완료 → C#에 READY 신호 전송 ───────────────────
  useEffect(() => {
    sendToCad('REACT_READY', {});
  }, []);

  // ── C# 메시지 수신 ──────────────────────────────────────────────
  useEffect(() => {
    const off = listenFromCad((d) => {
      if (d.action === 'OPEN_AGENT')
        openAgent(d.payload?.agent ?? '', d.payload?.dwg ?? '');
      if (d.action === 'CAD_DATA_EXTRACTED')
        pushAgent(`도면 추출 완료 — ${d.payload?.entity_count ?? 0}개 엔티티`);
      if (d.action === 'DEMO_VIOLATIONS')
        applyViolations(d.payload?.annotated_entities ?? []);
      if (d.action === 'FIX_APPLIED') {
        const vid = d.payload?.violation_id;
        if (vid === 'ALL') setResolved(new Set(violations.map(v => v.violation.id)));
        else if (vid) setResolved(p => new Set([...p, vid]));
      }
    });
    return off;
  }, [violations]);

  useEffect(() => { endRef.current?.scrollIntoView({ behavior: 'smooth' }); }, [chat]);

  // ── 리본에서 에이전트 선택됨 → 세션 목록 화면 ──────────────────
  const openAgent = useCallback(async (id: string, file: string) => {
    setAgent(id); setDwg(file);
    setSessionId(''); setChat([]); setViolations([]);
    setResolved(new Set()); setReviewing(false);
    const list = await fetchSessionList(id).catch(() => [] as SessionSummary[]);
    setSessions(list);
    setView('sessions');
  }, []);

  // ── 과거 세션 클릭 → 대화 로드 ─────────────────────────────────
  const pickSession = useCallback(async (sid: string) => {
    setSessionId(sid); setViolations([]); setResolved(new Set()); setReviewing(false);
    const msgs = await fetchSessionMessages(sid).catch(() => []);
    setChat(msgs.map(m => ({
      sender: m.role === 'user' ? 'user' as const : 'agent' as const,
      text: <span>{m.content}</span>,
    })));
    setView('chat');
  }, []);

  // ── 세션 삭제 ───────────────────────────────────────────────────
  const delSession = useCallback(async (sid: string, e: React.MouseEvent) => {
    e.stopPropagation();
    await deleteSession(sid);
    setSessions(p => p.filter(s => s.id !== sid));
  }, []);

  // ── 메시지 전송 (세션 목록에서 바로 or 채팅 화면에서) ──────────
  const send = useCallback(async (txt: string) => {
    if (!txt.trim() || !agent) return;

    let sid = sessionId;

    // 세션이 없으면 새로 생성
    if (!sid) {
      const ns = await createSession(agent, dwg);
      sid = ns.id; setSessionId(sid);
      setSessions(p => [ns, ...p]);
      // 새 세션이면 인트로 + 유저 메시지
      setChat([
        { sender: 'agent', text: <Intro agent={agent} /> },
        { sender: 'user', text: <span>{txt}</span> },
      ]);
    } else {
      setChat(p => [...p, { sender: 'user', text: <span>{txt}</span> }]);
    }

    await addMessage(sid, 'user', txt);
    setInput('');
    setView('chat');

    // 데모 응답
    setTimeout(() => pushAgent(`[데모] "${txt}"에 대한 응답입니다.`), 500);
  }, [sessionId, agent, dwg]);

  // ── 세션 목록으로 복귀 ──────────────────────────────────────────
  const backToList = useCallback(async () => {
    const list = await fetchSessionList(agent).catch(() => [] as SessionSummary[]);
    setSessions(list);
    setSessionId(''); setChat([]); setViolations([]); setResolved(new Set());
    setView('sessions');
  }, [agent]);

  // ── 헬퍼 ────────────────────────────────────────────────────────
  const pushAgent = (s: string) => setChat(p => [...p, { sender: 'agent', text: <span>{s}</span> }]);

  const applyViolations = (list: AnnotatedEntity[]) => {
    setViolations(list); setResolved(new Set()); setReviewing(false);
    if (list.length === 0) { pushAgent('위반 사항 없음'); return; }
    setChat(p => [...p, {
      sender: 'agent', text:
        <span className="text-rose-400 font-medium">{list.length}건 규격 위반 검출</span>
    }]);
  };

  const startReview = () => {
    if (reviewing) return; setReviewing(true);
    setViolations([]); setResolved(new Set());
    sendToCad('EXTRACT_DATA', {});
    pushAgent('도면 분석 중...');
    setTimeout(() => { setChat(p => p.slice(0, -1)); applyViolations(DUMMY_VIOLATIONS); }, 1500);
  };

  const approve = (vid: string) => {
    sendToCad('APPROVE_FIX', { violation_id: vid });
    if (!isInWebView()) setResolved(p => new Set([...p, vid]));
  };
  const reject = (vid: string) => {
    sendToCad('REJECT_FIX', { violation_id: vid });
    setResolved(p => new Set([...p, vid]));
  };

  const onKey = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(input); }
  };

  // ══════════════════════════════════════════════════════════════
  //  렌더 (채팅)
  // ══════════════════════════════════════════════════════════════

  return (
    <div className="h-screen flex flex-col" style={{ background: '#101012', color: '#e4e4e7' }}>

      {/* ═══ 화면 1: IDLE — 리본 선택 대기 ═══ */}
      {view === 'idle' && (
        <div className="flex-1 flex items-center justify-center">
          <div className="text-center">
            <div className="w-9 h-9 mx-auto mb-4 rounded-lg flex items-center justify-center"
              style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.06)' }}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                strokeWidth="1.5" className="text-zinc-500">
                <path strokeLinecap="round" strokeLinejoin="round"
                  d="M9.75 3.104v5.714a2.25 2.25 0 01-.659 1.591L5 14.5m4.75-11.396a24.301 24.301 0 014.5 0m0 0v5.714c0 .597.237 1.17.659 1.591L19.8 15.3" />
              </svg>
            </div>
            <p className="text-[13px] text-zinc-400 font-medium">대기 중</p>
            <p className="text-[12px] text-zinc-600 mt-1">리본 메뉴에서 에이전트를 선택하세요</p>

            {/* DEV 전용 — WebView가 아닐 때만 표시 */}
            {!isInWebView() && (
              <div className="mt-6 space-y-1">
                <p className="text-[9px] text-zinc-700 font-mono tracking-widest mb-2">DEV TEST</p>
                {['전기', '배관', '건축', '소방', '자유질의'].map(id => (
                  <button key={id} onClick={() => openAgent(id, 'test.dwg')}
                    className="block w-full py-1 text-[11px] text-zinc-600 hover:text-zinc-300 transition-colors">
                    {id}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ═══ 화면 2: 세션 목록 (에이전트 선택 직후) ═══ */}
      {view === 'sessions' && (
        <>
          {/* 헤더 */}
          <Header agent={agent} dwg={dwg} />

          {/* 세션 리스트 (메인 영역) */}
          <div className="flex-1 overflow-y-auto">
            {sessions.length === 0 ? (
              <div className="flex items-center justify-center h-full">
                <div className="text-center">
                  <p className="text-[13px] text-zinc-500">대화 이력이 없습니다</p>
                  <p className="text-[12px] text-zinc-600 mt-1">아래에 메시지를 입력하여 시작하세요</p>
                </div>
              </div>
            ) : (
              <div className="p-3 flex flex-col gap-1">
                {sessions.map(s => (
                  <button key={s.id} onClick={() => pickSession(s.id)}
                    className="group w-full text-left px-3 py-2.5 rounded-lg flex items-center gap-3
                               transition-colors hover:bg-white/[0.03]"
                    style={{ border: '1px solid transparent' }}>
                    {/* 아이콘 */}
                    <div className="shrink-0 w-8 h-8 rounded-md flex items-center justify-center"
                      style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.06)' }}>
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                        strokeWidth="1.5" className="text-zinc-500">
                        <path strokeLinecap="round" strokeLinejoin="round"
                          d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" />
                      </svg>
                    </div>
                    {/* 내용 */}
                    <div className="flex-1 min-w-0">
                      <div className="text-[13px] text-zinc-200 font-medium truncate group-hover:text-white transition-colors">
                        {s.title || '새 대화'}
                      </div>
                      <div className="flex items-center gap-2 mt-0.5">
                        <span className="text-[11px] text-zinc-600 truncate">{s.dwg_filename}</span>
                        <span className="text-[11px] text-zinc-700">{fmtDate(s.created_at)}</span>
                        <span className="text-[10px] text-zinc-700">{s.message_count}건</span>
                      </div>
                    </div>
                    {/* 삭제 */}
                    <button onClick={(e) => delSession(s.id, e)}
                      className="shrink-0 w-7 h-7 flex items-center justify-center rounded-md
                                 text-zinc-700 hover:text-rose-400 hover:bg-rose-500/10
                                 opacity-0 group-hover:opacity-100 transition-all">
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                        <path strokeLinecap="round" strokeLinejoin="round"
                          d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                      </svg>
                    </button>
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* 하단 입력 (새 대화 시작) */}
          <InputBar input={input} setInput={setInput} onKey={onKey} onSend={() => send(input)}
            placeholder="새 대화를 시작하세요..." />
        </>
      )}

      {/* ═══ 화면 3: 채팅 ═══ */}
      {view === 'chat' && (
        <>
          {/* 헤더 + 뒤로가기 */}
          <Header agent={agent} dwg={dwg} onBack={backToList} />

          {/* 채팅 영역 */}
          <div className="flex-1 overflow-y-auto px-4 py-4">
            <div className="flex flex-col gap-4 max-w-full">
              {chat.map((m, i) => (
                <ChatBubble key={i} sender={m.sender}>{m.text}</ChatBubble>
              ))}
              <div ref={endRef} />
            </div>

            {/* 위반 카드 */}
            {violations.length > 0 && (
              <div className="flex flex-col gap-2.5 mt-4 pb-2">
                <div className="text-[11px] text-zinc-500 font-medium tracking-wide uppercase">
                  검출 항목 ({violations.length})
                </div>
                {violations.map(ent => (
                  <ViolationCard key={ent.violation.id} entity={ent}
                    isResolved={resolved.has(ent.violation.id)}
                    onApprove={() => approve(ent.violation.id)}
                    onReject={() => reject(ent.violation.id)} />
                ))}
              </div>
            )}
          </div>

          {/* 하단 */}
          <div className="shrink-0" style={{ borderTop: '1px solid rgba(255,255,255,0.05)' }}>
            {agent !== '자유질의' && (
              <div className="px-4 pt-2">
                <button onClick={startReview} disabled={reviewing}
                  className={`w-full py-2 rounded-lg text-[12px] font-medium transition-all
                    ${reviewing ? 'text-zinc-600 cursor-wait' : 'text-zinc-300 hover:text-white hover:bg-white/[0.04]'}`}
                  style={{ border: '1px solid rgba(255,255,255,0.06)' }}>
                  {reviewing ? '분석 중...' : '도면 규격 검토'}
                </button>
              </div>
            )}
            <InputBar input={input} setInput={setInput} onKey={onKey} onSend={() => send(input)}
              placeholder="메시지를 입력하세요..." />
          </div>
        </>
      )}
    </div>
  );
}

// ══════════════════════════════════════════════════════════════════
//  공통 컴포넌트
// ══════════════════════════════════════════════════════════════════

function Header({ agent, dwg, onBack }: { agent: string; dwg?: string; onBack?: () => void }) {
  return (
    <header className="flex items-center gap-2 px-3 h-10 shrink-0"
      style={{ borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
      {onBack && (
        <button onClick={onBack}
          className="w-6 h-6 flex items-center justify-center rounded text-zinc-500 hover:text-zinc-200 transition-colors">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path strokeLinecap="round" strokeLinejoin="round" d="M15 19l-7-7 7-7" />
          </svg>
        </button>
      )}
      <span className="text-[13px] font-semibold text-zinc-200">{agent}</span>
      <span className="text-[11px] text-zinc-600">Agent</span>
      {dwg && <span className="ml-auto text-[10px] text-zinc-600 font-mono truncate max-w-[120px]">{dwg}</span>}
    </header>
  );
}

function InputBar({ input, setInput, onKey, onSend, placeholder }: {
  input: string; setInput: (v: string) => void;
  onKey: (e: React.KeyboardEvent<HTMLTextAreaElement>) => void;
  onSend: () => void; placeholder: string;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const dwgInputRef = useRef<HTMLInputElement>(null);
  const specInputRef = useRef<HTMLInputElement>(null);

  const handleFileSelected = (type: 'dwg' | 'spec', file: File) => {
    // TODO: 백엔드 업로드 연동
    console.log(`[${type}] 파일 선택:`, file.name, `(${(file.size / 1024).toFixed(1)}KB)`);
    setMenuOpen(false);
  };

  return (
    <div className="px-3 py-2.5">
      {/* 숨겨진 파일 입력 */}
      <input ref={dwgInputRef} type="file" accept=".dwg,.dxf,.dwf" className="hidden"
        onChange={e => { if (e.target.files?.[0]) handleFileSelected('dwg', e.target.files[0]); e.target.value = ''; }} />
      <input ref={specInputRef} type="file" accept=".pdf,.docx,.xlsx,.hwp" className="hidden"
        onChange={e => { if (e.target.files?.[0]) handleFileSelected('spec', e.target.files[0]); e.target.value = ''; }} />

      <div className="flex items-end gap-2">
        {/* + 버튼 */}
        <div className="relative shrink-0 mb-[3px]">
          <button onClick={() => setMenuOpen(!menuOpen)}
            className={`w-7 h-7 rounded-lg flex items-center justify-center transition-all
              ${menuOpen
                ? 'bg-indigo-500/20 text-indigo-400 rotate-45'
                : 'text-zinc-500 hover:text-zinc-300 hover:bg-white/5'}`}
            style={{ border: '1px solid rgba(255,255,255,0.08)' }}>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path strokeLinecap="round" d="M12 5v14M5 12h14" />
            </svg>
          </button>

          {/* 업로드 메뉴 팝오버 */}
          {menuOpen && (
            <>
              <div className="fixed inset-0 z-10" onClick={() => setMenuOpen(false)} />
              <div className="absolute bottom-9 left-0 z-20 w-44 rounded-xl py-1.5 shadow-xl"
                style={{
                  background: 'rgba(24,24,28,0.98)', border: '1px solid rgba(255,255,255,0.08)',
                  backdropFilter: 'blur(16px)'
                }}>
                <button onClick={() => { dwgInputRef.current?.click(); }}
                  className="w-full flex items-center gap-2.5 px-3 py-2 text-left text-[12px]
                             text-zinc-300 hover:text-white hover:bg-white/[0.04] transition-colors">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                    strokeWidth="1.5" className="text-zinc-500 shrink-0">
                    <path strokeLinecap="round" strokeLinejoin="round"
                      d="M19.5 14.25v-2.625a3.375 3.375 0 00-3.375-3.375h-1.5A1.125 1.125 0 0113.5 7.125v-1.5a3.375 3.375 0 00-3.375-3.375H8.25m2.25 0H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 00-9-9z" />
                  </svg>
                  도면파일 업로드
                </button>
                <button onClick={() => { specInputRef.current?.click(); }}
                  className="w-full flex items-center gap-2.5 px-3 py-2 text-left text-[12px]
                             text-zinc-300 hover:text-white hover:bg-white/[0.04] transition-colors">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                    strokeWidth="1.5" className="text-zinc-500 shrink-0">
                    <path strokeLinecap="round" strokeLinejoin="round"
                      d="M12 6.042A8.967 8.967 0 006 3.75c-1.052 0-2.062.18-3 .512v14.25A8.987 8.987 0 016 18c2.305 0 4.408.867 6 2.292m0-14.25a8.966 8.966 0 016-2.292c1.052 0 2.062.18 3 .512v14.25A8.987 8.987 0 0018 18a8.967 8.967 0 00-6 2.292m0-14.25v14.25" />
                  </svg>
                  시방서 업로드
                </button>
              </div>
            </>
          )}
        </div>

        {/* 입력란 */}
        <div className="relative flex-1 rounded-xl overflow-hidden"
          style={{ border: '1px solid rgba(255,255,255,0.08)', background: 'rgba(255,255,255,0.02)' }}>
          <textarea rows={1} value={input} onChange={e => setInput(e.target.value)} onKeyDown={onKey}
            placeholder={placeholder}
            className="w-full resize-none bg-transparent py-2.5 pl-3 pr-10
                       text-[13px] text-zinc-200 placeholder:text-zinc-600 outline-none leading-snug"
            style={{ maxHeight: '100px', minHeight: '38px' }} />
          <button onClick={onSend}
            className={`absolute right-2 bottom-1.5 w-6 h-6 rounded-md flex items-center justify-center transition-all
              ${input.trim() ? 'bg-indigo-500 text-white' : 'text-zinc-700'}`}>
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 19V5m-7 7l7-7 7 7" />
            </svg>
          </button>
        </div>
      </div>
    </div>
  );
}

function ChatBubble({ sender, children }: { sender: 'agent' | 'user'; children: React.ReactNode }) {
  if (sender === 'user') {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] px-3.5 py-2 rounded-2xl rounded-br-md text-[13px] leading-relaxed"
          style={{ background: 'rgba(99,102,241,0.8)', color: '#fff' }}>
          {children}
        </div>
      </div>
    );
  }
  return (
    <div className="flex gap-2.5">
      <div className="shrink-0 w-6 h-6 rounded-md flex items-center justify-center mt-0.5"
        style={{ background: 'rgba(255,255,255,0.04)', border: '1px solid rgba(255,255,255,0.06)' }}>
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor"
          strokeWidth="2" className="text-zinc-400">
          <path strokeLinecap="round" strokeLinejoin="round" d="M13 10V3L4 14h7v7l9-11h-7z" />
        </svg>
      </div>
      <div className="flex-1 text-[13px] text-zinc-300 leading-relaxed pt-0.5">{children}</div>
    </div>
  );
}

function Intro({ agent }: { agent: string }) {
  return (
    <div className="space-y-1.5">
      <p className="text-zinc-200 font-medium text-[13px]">{agent} 에이전트</p>
      <p className="text-zinc-500 text-[12px] leading-relaxed">
        도면 규격 적합성을 검토하거나 질문해 주세요.
      </p>
    </div>
  );
}

// ── 위반 카드 ─────────────────────────────────────────────────────

const SEV: Record<string, { label: string; color: string; bg: string; border: string }> = {
  Critical: { label: 'CRITICAL', color: '#f87171', bg: 'rgba(239,68,68,0.06)', border: 'rgba(239,68,68,0.12)' },
  Major: { label: 'MAJOR', color: '#fb923c', bg: 'rgba(251,146,60,0.06)', border: 'rgba(251,146,60,0.12)' },
  Minor: { label: 'MINOR', color: '#a1a1aa', bg: 'rgba(255,255,255,0.02)', border: 'rgba(255,255,255,0.06)' },
};

function ViolationCard({ entity, isResolved, onApprove, onReject }: {
  entity: AnnotatedEntity; isResolved: boolean;
  onApprove: () => void; onReject: () => void;
}) {
  const v = entity.violation;
  const s = SEV[v.severity] ?? SEV.Minor;
  return (
    <div className={`rounded-xl p-3 transition-opacity ${isResolved ? 'opacity-30' : ''}`}
      style={{ background: s.bg, border: `1px solid ${s.border}` }}>
      <div className="flex items-center justify-between mb-1.5">
        <div className="flex items-center gap-1.5">
          <span className="text-[10px] font-bold tracking-wider px-1.5 py-0.5 rounded"
            style={{ color: s.color, border: `1px solid ${s.color}25` }}>
            {s.label}
          </span>
          <span className="text-[11px] text-zinc-400 font-mono">{v.rule}</span>
        </div>
        <span className="text-[10px] text-zinc-600 font-mono">{entity.layer}</span>
      </div>
      <p className="text-[12px] text-zinc-200 leading-snug">{v.description}</p>
      <p className="text-[11px] text-zinc-500 mt-0.5">{v.suggestion}</p>
      {v.auto_fix && (
        <div className="mt-1.5 px-2 py-1 rounded text-[10px] font-mono text-zinc-500"
          style={{ background: 'rgba(0,0,0,0.3)' }}>
          {v.auto_fix.type}
          {v.auto_fix.attribute_tag && <span className="text-emerald-400/70 ml-1">[{v.auto_fix.attribute_tag}] = {v.auto_fix.new_value}</span>}
        </div>
      )}
      {!isResolved && (
        <div className="flex gap-2 mt-2.5">
          <button onClick={onApprove}
            className={`flex-1 py-1.5 rounded-lg text-[11px] font-medium transition-all
              ${v.auto_fix ? 'bg-white text-zinc-900 hover:bg-zinc-100' : 'text-zinc-300 hover:text-white'}`}
            style={v.auto_fix ? {} : { border: '1px solid rgba(255,255,255,0.08)' }}>
            {v.auto_fix ? '수정 적용' : '확인'}
          </button>
          <button onClick={onReject}
            className="flex-1 py-1.5 rounded-lg text-[11px] font-medium text-zinc-500 hover:text-zinc-300 transition-all"
            style={{ border: '1px solid rgba(255,255,255,0.06)' }}>
            무시
          </button>
        </div>
      )}
      {isResolved && <div className="mt-2 text-[10px] text-zinc-600 text-center">처리 완료</div>}
    </div>
  );
}