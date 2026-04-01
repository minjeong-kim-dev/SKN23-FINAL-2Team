/*
File : front/src/App.tsx
Author : 김지우
Create : 2026-03-31
Description : 메인 애플리케이션

Modification History :
- 2026-03-31 (김지우) : 초기 생성
*/
import React, { useState, useEffect, useRef } from 'react';

type ChatMessage = {
  sender: 'agent' | 'user';
  text: React.ReactNode;
};

function App() {
  const [agent, setAgent] = useState<string>('배관');
  const [isReviewing, setIsReviewing] = useState<boolean>(false);
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([]);
  const chatEndRef = useRef<HTMLDivElement>(null);

  // 안티그래피티 UI 스타일의 초깔끔한 인트로 메시지
  const getAgentIntro = (agentName: string) => {
    return (
      <div className="flex flex-col gap-4 text-[13px] leading-relaxed text-zinc-300">
        <div>
          <span className="font-semibold text-white">{agentName} 에이전트</span>가 활성화되었습니다.
        </div>
        <div className="space-y-1.5 text-zinc-400">
          <p>이 에이전트는 다음 워크플로우를 지원합니다:</p>
          <ul className="list-disc list-inside ml-1 space-y-1">
            <li>도면 데이터 무결성 검사 및 JSON 파싱</li>
            <li>관련 규격 DB 실시간 RAG 검색</li>
            <li>위반 객체 RevCloud 및 주석 자동 마킹</li>
            <li>해결 방안 AI 제안 및 리포트 내보내기</li>
          </ul>
        </div>
      </div>
    );
  };

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const selectedAgent = params.get('agent') || '배관';
    setAgent(selectedAgent);
    setChatHistory([{ sender: 'agent', text: getAgentIntro(selectedAgent) }]);

    const handleMessage = (event: any) => {
      try {
        const data = typeof event.data === 'string' ? JSON.parse(event.data) : event.data;
        if (data.action === 'CHANGE_AGENT') {
          const newAgent = data.payload;
          setAgent(newAgent);
          setChatHistory([{ sender: 'agent', text: getAgentIntro(newAgent) }]);
          setIsReviewing(false);
        }
      } catch (e) {
        console.error('메시지 파싱 에러:', e);
      }
    };

    if (window.chrome?.webview) {
      window.chrome.webview.addEventListener('message', handleMessage);
    }
    return () => {
      if (window.chrome?.webview) {
        window.chrome.webview.removeEventListener('message', handleMessage);
      }
    };
  }, []);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [chatHistory]);

  const handleStartReview = () => {
    if (isReviewing) return;
    setIsReviewing(true);

    if (window.chrome?.webview) {
      window.chrome.webview.postMessage(
        JSON.stringify({ action: 'START_REVIEW', payload: { targetAgent: agent } })
      );
    }

    // 1단계: 분석 시작 메시지
    setChatHistory(prev => [...prev, {
      sender: 'agent',
      text: <span className="text-zinc-400 animate-pulse">도면 데이터를 분석하고 규격 DB를 대조하고 있습니다...</span>
    }]);

    // 2단계: 결과 반환 (챗봇 대답 형식)
    setTimeout(() => {
      const mockFoundCount = Math.floor(Math.random() * 8) + 1;
      const resultMessage = (
        <div className="flex flex-col gap-2">
          <div className="font-semibold text-white flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-red-500"></span>
            검토 완료 — 위반 사항 {mockFoundCount}건 발견
          </div>
          <p className="text-zinc-400 text-[13px] leading-relaxed">
            도면에서 {mockFoundCount}건의 규격 위반이 감지되었습니다. 위반 객체 주변에 RevCloud와 주석이 생성되었습니다. 상세 내용은 도면을 확인하거나 리포트를 출력해 주세요.
          </p>
        </div>
      );

      // 로딩 메시지 제거하고 결과 덮어쓰기
      setChatHistory(prev => {
        const newHistory = [...prev];
        newHistory[newHistory.length - 1] = { sender: 'agent', text: resultMessage };
        return newHistory;
      });
      setIsReviewing(false);
    }, 2500);
  };

  return (
    // 전체 배경: 완전 다크하고 고급스러운 색상 (#09090b - zinc-950)
    <div className="min-h-screen bg-[#09090b] text-zinc-100 font-sans flex flex-col selection:bg-indigo-500/30">

      {/* 1. 심플한 헤더 (카드형 제거, 텍스트만 깔끔하게 배치) */}
      <header className="px-5 py-4 border-b border-white/5 flex items-center gap-2.5 shrink-0">
        <svg className="w-4 h-4 text-zinc-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19.428 15.428a2 2 0 00-1.022-.547l-2.387-.477a6 6 0 00-3.86.517l-.318.158a6 6 0 01-3.86.517L6.05 15.21a2 2 0 00-1.806.547M8 4h8l-1 1v5.172a2 2 0 00.586 1.414l5 5c1.26 1.26.367 3.414-1.415 3.414H4.828c-1.782 0-2.674-2.154-1.414-3.414l5-5A2 2 0 009 10.172V5L8 4z"></path></svg>
        <h1 className="text-[14px] font-semibold tracking-wide text-zinc-200">
          CAD-Agent <span className="text-zinc-500 font-normal ml-1">{agent}</span>
        </h1>
      </header>

      {/* 2. 대화 영역 (말풍선 배경 없애고 텍스트 위주로 세련되게) */}
      <main className="flex-1 overflow-y-auto p-5 scrollbar-hide">
        <div className="flex flex-col gap-6 max-w-3xl mx-auto pb-4">
          {chatHistory.map((msg, index) => (
            <div key={index} className="flex items-start gap-4">
              {/* 에이전트/유저 아이콘 */}
              <div className={`shrink-0 w-7 h-7 rounded-md flex items-center justify-center border ${msg.sender === 'agent'
                  ? 'bg-zinc-900 border-zinc-800 text-indigo-400'
                  : 'bg-zinc-800 border-zinc-700 text-zinc-300'
                }`}>
                {msg.sender === 'agent' ? (
                  <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 24 24"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.41 0-8-3.59-8-8s3.59-8 8-8 8 3.59 8 8-3.59 8-8 8zm-1-13h2v6h-2zm0 8h2v2h-2z" /></svg>
                ) : (
                  <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 24 24"><path d="M12 12c2.21 0 4-1.79 4-4s-1.79-4-4-4-4 1.79-4 4 1.79 4 4 4zm0 2c-2.67 0-8 1.34-8 4v2h16v-2c0-2.66-5.33-4-8-4z" /></svg>
                )}
              </div>

              {/* 메시지 내용 */}
              <div className="flex-1 mt-0.5">
                {msg.text}
              </div>
            </div>
          ))}
          <div ref={chatEndRef} />
        </div>
      </main>

      {/* 3. 하단 액션 & 입력 영역 (네가 준 예시의 하단 프롬프트 스타일) */}
      <div className="p-4 bg-[#09090b] shrink-0 border-t border-white/5">
        <div className="max-w-3xl mx-auto flex flex-col gap-3">

          {/* 검토 버튼: 챗봇 바로 아래 위치, 디자인을 인풋과 통일감 있게 맞춤 */}
          {agent !== '자유질의' && (
            <button
              onClick={handleStartReview}
              disabled={isReviewing}
              className={`w-full py-2.5 px-4 rounded-lg text-[13px] font-medium transition-all flex items-center justify-center gap-2 border ${isReviewing
                  ? 'bg-zinc-900 border-zinc-800 text-zinc-500 cursor-not-allowed'
                  : 'bg-zinc-100 hover:bg-white border-transparent text-zinc-900'
                }`}
            >
              {isReviewing ? (
                <>
                  <svg className="animate-spin w-4 h-4 text-zinc-500" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle><path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path></svg>
                  분석 중...
                </>
              ) : (
                <>
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M14.752 11.168l-3.197-2.132A1 1 0 0010 9.87v4.263a1 1 0 001.555.832l3.197-2.132a1 1 0 000-1.664z"></path><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M21 12a9 9 0 11-18 0 9 9 0 0118 0z"></path></svg>
                  {agent} 도면 검토 시작
                </>
              )}
            </button>
          )}

          {/* 질문 입력창: Cursor/Gemini 스타일의 둥근 테두리 없는 깔끔한 폼 */}
          <div className="relative flex items-center bg-[#18181b] border border-white/10 rounded-xl overflow-hidden focus-within:border-white/20 focus-within:bg-[#27272a]/50 transition-colors">
            <button className="pl-3.5 pr-2 text-zinc-500 hover:text-zinc-300 transition-colors">
              <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 4v16m8-8H4"></path></svg>
            </button>
            <input
              type="text"
              placeholder="Ask anything, @ to mention, / for workflows..."
              className="w-full bg-transparent py-3.5 pr-4 text-[13px] text-zinc-200 outline-none placeholder:text-zinc-600"
            />
            <button className="mr-2 p-1.5 rounded-md text-zinc-500 hover:text-zinc-300 hover:bg-zinc-800 transition-colors">
              <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M14 5l7 7m0 0l-7 7m7-7H3"></path></svg>
            </button>
          </div>

        </div>
      </div>

    </div>
  );
}

export default App;