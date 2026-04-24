/*
File : front/src/store/agentStore.ts
Author : 김지우
Create : 2026-03-31
Modified: 2026-04-18 (객체 선택 정보 상태 추가)
         2026-04-23 (김다빈) domainMismatch 상태 추가 (도메인 분류기 불일치 감지)
Description : Zustand를 사용해 에이전트 대화 내역, AI 검토 결과 및 현재 선택된 도면 객체를 전역으로 관리
*/

import { create } from "zustand";

export interface MessageSource {
  title: string;
  url?: string;
}

export interface Message {
  id: string;
  sender: "user" | "agent" | "system";
  text: string;
  workedTime?: string;
  timestamp?: string;                  // ISO 8601 — 표시용 시간
  sources?: MessageSource[];           // RAG 출처 (있을 때만 표시)
  streaming?: boolean;                 // true이면 ChatBubble이 타이핑 효과 적용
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

export interface DomainMismatchInfo {
  predicted_domain: string;
  predicted_domain_kr: string;
  original_domain: string;
  original_domain_kr: string;
  probabilities: Record<string, number>;
  session_id: string;
  message: string;
}

interface AgentState {
  messages: Message[];
  isAnalyzing: boolean;
  reviewResults: AnnotatedEntity[];
  activeObjectIds: string[];
  selectedSpecIds: string[];
  selectedTempSpecIds: string[];
  cadEvent: { sessionId: string; ts: number; activeObjectIds: string[] } | null; // 도면 추출 완료 이벤트
  domainMismatch: DomainMismatchInfo | null;

  addMessage: (msg: Message) => void;
  setMessages: (msgs: Message[]) => void;
  setAnalyzing: (status: boolean) => void;
  setReviewResults: (data: { annotated_entities: AnnotatedEntity[] }) => void;
  setActiveObjectIds: (ids: string[]) => void;
  setSelectedSpecIds: (ids: string[]) => void;
  setSelectedTempSpecIds: (ids: string[]) => void;
  setCadSessionId: (sessionId: string, activeObjectIds?: string[]) => void;
  setDomainMismatch: (info: DomainMismatchInfo) => void;
  clearDomainMismatch: () => void;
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
  domainMismatch: null,

  addMessage: (msg) => set((state) => ({ messages: [...state.messages, msg] })),
  setMessages: (msgs) => set({ messages: msgs }),
  setAnalyzing: (status) => set({ isAnalyzing: status }),
  setReviewResults: (data) =>
    set({ reviewResults: data.annotated_entities || [], isAnalyzing: false }),
  setActiveObjectIds: (ids) => set({ activeObjectIds: ids }),
  setSelectedSpecIds: (ids) => set({ selectedSpecIds: ids }),
  setSelectedTempSpecIds: (ids) => set({ selectedTempSpecIds: ids }),
  setCadSessionId: (sessionId, activeObjectIds = []) => set((state) => ({
    cadEvent: { sessionId, ts: Date.now(), activeObjectIds },
    activeObjectIds: activeObjectIds.length > 0 ? activeObjectIds : state.activeObjectIds,
  })),
  setDomainMismatch: (info) => set({ domainMismatch: info, isAnalyzing: false }),
  clearDomainMismatch: () => set({ domainMismatch: null }),
  clearResults: () =>
    set({ reviewResults: [], isAnalyzing: false, activeObjectIds: [], domainMismatch: null }),
}));

export default useAgentStore;

