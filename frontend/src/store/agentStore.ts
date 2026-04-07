/*
File : front/src/store/agentStore.ts
Author : 김지우
Create : 2026-03-31
Description : Zustand를 사용해 에이전트 대화 내역과 캐드에서 넘어온 데이터를 전역으로 관리

Modification History :
- 2026-03-31 (김지우) : 초기 생성
*/

import { create } from "zustand";

interface Message {
  id: string;
  sender: "user" | "agent";
  text: string;
}

interface AgentState {
  messages: Message[];
  cadData: any;
  addMessage: (msg: Message) => void;
  setCadData: (data: any) => void;
}

export const useAgentStore = create<AgentState>((set) => ({
  messages: [
    {
      id: "1",
      sender: "agent",
      text: "CAD-Agent가 준비되었습니다. 도면을 분석할까요?",
    },
  ],
  cadData: null,
  addMessage: (msg) => set((state) => ({ messages: [...state.messages, msg] })),
  setCadData: (data) => set({ cadData: data }),
}));
