/*
File : front/src/store/agentStore.ts
Author : 김지우
Create : 2026-03-31
Modified: 2026-04-12 (Python Hub & Spoke 통신 구조로 개편)
Description : Zustand를 사용해 에이전트 대화 내역과 AI 검토 결과를 전역으로 관리
*/

import { create } from "zustand";


export interface Message {
  id: string;
  sender: "user" | "agent" | "system";
  text: string;
}

export interface Violation {
  id: string;
  description: string;
}

export interface AnnotatedEntity {
  handle: string;
  violation?: Violation;
}

interface AgentState {
  // 상태 (State)
  messages: Message[];
  isAnalyzing: boolean;                // AI 분석 진행 중 여부 (로딩 스피너용)
  reviewResults: AnnotatedEntity[];    // 파이썬에서 넘겨준 위반 사항 리스트

  // 액션 (Actions)
  addMessage: (msg: Message) => void;
  setAnalyzing: (status: boolean) => void;
  setReviewResults: (data: { annotated_entities: AnnotatedEntity[] }) => void;
  clearResults: () => void;            // 초기화
}


export const useAgentStore = create<AgentState>((set) => ({
  // 1. 초기 상태
  messages: [
    {
      id: "1",
      sender: "agent",
      text: "CAD-Agent가 준비되었습니다. 오토캐드에서 분석을 시작해 주세요.",
    },
  ],
  isAnalyzing: false,
  reviewResults: [],

  // 2. 액션 함수들
  addMessage: (msg) => set((state) => ({ messages: [...state.messages, msg] })),
  
  setAnalyzing: (status) => set({ isAnalyzing: status }),
  
  setReviewResults: (data) => 
    set({ 
      reviewResults: data.annotated_entities || [],
      isAnalyzing: false // 결과가 오면 로딩은 자동으로 꺼짐
    }),
    
  clearResults: () => set({ reviewResults: [], isAnalyzing: false }),
}));

export default useAgentStore;