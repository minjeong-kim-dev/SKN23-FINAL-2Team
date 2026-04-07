/*
File : front/src/components/chat/AgentChat.tsx
Author : 김지우
Create : 2026-03-31
Description : 사용자와 AI가 대화하고 도면 제어 명령을 내리는 UI 컴포넌트

Modification History :
- 2026-03-31 (김지우) : 초기 생성
- 2026-03-31 (김지우) : 다크 모드(dark:) Tailwind 클래스 및 트랜지션 적용
*/

import { useState } from "react";
import { useAgentStore } from "../../store/agentStore";
import { sendToCad } from "../../api/interop";

export default function AgentChat() {
  const { messages, addMessage } = useAgentStore();
  const [input, setInput] = useState("");

  const handleSend = () => {
    if (!input.trim()) return;

    addMessage({ id: Date.now().toString(), sender: "user", text: input });

    if (input.includes("추출") || input.includes("분석")) {
      sendToCad("EXTRACT_DATA");
    } else {
      sendToCad("USER_CHAT", { text: input });
    }

    setInput("");
  };

  return (
    // 배경을 부모에 맞게 투명(transparent)하게 처리하여 자연스럽게 어우러지도록 수정
    <div className="flex flex-col h-full bg-white dark:bg-transparent transition-colors duration-300">
      {/* 채팅 내역 영역 */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex ${msg.sender === "user" ? "justify-end" : "justify-start"}`}
          >
            <div
              className={`p-3 rounded-lg max-w-[85%] text-sm shadow-sm
                ${
                  msg.sender === "user"
                    ? "bg-blue-600 text-white"
                    : // 에이전트 메시지: 라이트 모드에선 밝은 회색, 다크 모드에선 짙은 회색(#333333)으로 분기
                      "bg-gray-100 text-gray-800 dark:bg-[#333333] dark:text-gray-200"
                }`}
            >
              {msg.text}
            </div>
          </div>
        ))}
      </div>

      {/* 입력창 영역 */}
      <div className="p-3 border-t border-gray-200 dark:border-[#333333] transition-colors duration-300">
        <div className="flex space-x-2">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleSend()}
            // 입력창 다크 모드 스타일 적용 (배경색, 테두리, 텍스트, placeholder 색상)
            className="flex-1 p-2 rounded text-sm focus:outline-none transition-colors duration-300
                       bg-white border border-gray-300 text-gray-900 placeholder-gray-400 focus:border-blue-500
                       dark:bg-[#1e1e1e] dark:border-[#555555] dark:text-gray-100 dark:placeholder-gray-500 dark:focus:border-blue-400"
            placeholder="도면 검토 명령을 입력하세요..."
          />
          <button
            onClick={handleSend}
            className="px-4 py-2 rounded text-sm font-medium transition-colors duration-300
                       bg-blue-600 hover:bg-blue-700 text-white
                       dark:bg-blue-500 dark:hover:bg-blue-400"
          >
            전송
          </button>
        </div>
      </div>
    </div>
  );
}
