/*
File : front/src/store/agentStore.ts
Author : 김지우
Create : 2026-03-31
Modified: 2026-04-18 (객체 선택 정보 상태 추가)
Description : Zustand를 사용해 에이전트 대화 내역, AI 검토 결과 및 현재 선택된 도면 객체를 전역으로 관리
*/

import { create } from "zustand";

export interface Message {
  id: string;
  sender: "user" | "agent" | "system";
  text: string;
}

export interface Violation {
  id: string;
  rule?: string;
  severity?: "Critical" | "Major" | "Minor";
  description: string;
  suggestion?: string;
  auto_fix?: any;
}

export interface AnnotatedEntity {
  handle: string;
  violation?: Violation;
}

interface AgentState {
  messages: Message[];
  isAnalyzing: boolean;
  reviewResults: AnnotatedEntity[];
  activeObjectIds: string[];
  selectedSpecIds: string[];
  selectedTempSpecIds: string[];
  cadEvent: { sessionId: string; ts: number } | null;

  addMessage: (msg: Message) => void;
  setMessages: (msgs: Message[]) => void;
  setAnalyzing: (status: boolean) => void;
  setReviewResults: (data: { annotated_entities: AnnotatedEntity[] }) => void;
  setActiveObjectIds: (ids: string[]) => void;
  setSelectedSpecIds: (ids: string[]) => void;
  setSelectedTempSpecIds: (ids: string[]) => void;
  setCadSessionId: (id: string) => void;
  clearResults: () => void;
}

export const useAgentStore = create<AgentState>((set) => ({
  messages: [
    {
      id: "1",
      sender: "agent",
      text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요.",
    },
  ],
  isAnalyzing: false,
  reviewResults: [],
  activeObjectIds: [],
  selectedSpecIds: [],
  selectedTempSpecIds: [],
  cadEvent: null,

  addMessage: (msg) => set((state) => ({ messages: [...state.messages, msg] })),
  setMessages: (msgs) => set({ messages: msgs }),
  setAnalyzing: (status) => set({ isAnalyzing: status }),
  setReviewResults: (data) =>
    set({ reviewResults: data.annotated_entities || [], isAnalyzing: false }),
  setActiveObjectIds: (ids) => set({ activeObjectIds: ids }),
  setSelectedSpecIds: (ids) => set({ selectedSpecIds: ids }),
  setSelectedTempSpecIds: (ids) => set({ selectedTempSpecIds: ids }),
  setCadSessionId: (id) => set({ cadEvent: { sessionId: id, ts: Date.now() } }),
  clearResults: () => set({ reviewResults: [], isAnalyzing: false, activeObjectIds: [] }),
}));

export default useAgentStore;