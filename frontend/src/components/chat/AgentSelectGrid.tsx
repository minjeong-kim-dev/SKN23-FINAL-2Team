import React, { useState } from "react";
import { Building2, Check, Flame, Wrench, X, Zap } from "lucide-react";

const agents = [
  {
    id: "전기",
    icon: <Zap className="h-12 w-12" />,
    desc: "전기 배선, 조명, 전력 설비 등을 분석합니다.",
  },
  {
    id: "배관",
    icon: <Wrench className="h-12 w-12" />,
    desc: "급수, 배수, 위생, 소화 배관 등을 분석합니다.",
  },
  {
    id: "건축",
    icon: <Building2 className="h-12 w-12" />,
    desc: "건축 구조, 공간, 마감 등을 분석합니다.",
  },
  {
    id: "소방",
    icon: <Flame className="h-12 w-12" />,
    desc: "소화 설비, 감지기, 피난 동선 등을 분석합니다.",
  },
];

export default function AgentSelectGrid({
  selectedId,
  onPick,
  variant = "header",
}: {
  selectedId: string;
  onPick: (id: string) => void;
  variant?: "header" | "idle";
}) {
  const isIdle = variant === "idle";

  // 헤더 모드일 때는 콤팩트한 그리드 반환
  if (!isIdle) {
    return (
      <div className="grid w-full grid-cols-2 gap-2">
        {agents.map((agent) => {
          const active = selectedId === agent.id;
          return (
            <button
              key={agent.id}
              onClick={() => onPick(agent.id)}
              className={`flex flex-col items-center justify-center rounded-lg border p-3 text-center transition ${
                active
                  ? "border-blue-500 bg-blue-500/10"
                  : "border-slate-800 bg-slate-900/60 hover:border-slate-700"
              }`}
            >
              <div className={`mb-1 ${active ? "text-blue-400" : "text-slate-500"}`}>
                {React.cloneElement(agent.icon as React.ReactElement, { className: "h-6 w-6" })}
              </div>
              <span className={`text-[11px] font-bold ${active ? "text-white" : "text-slate-400"}`}>
                {agent.id}
              </span>
            </button>
          );
        })}
      </div>
    );
  }

  // Idle 모드일 때는 화면 전체를 차지하는 UI로 반환 (테두리 없음)
  return (
    <section className="flex h-full w-full flex-col bg-[#07111f] p-8 text-white">
      <header className="mb-10 mt-10 flex flex-col items-center justify-center text-center">
        <h2 className="text-3xl font-bold">도메인 에이전트 선택</h2>
        <p className="mt-4 text-sm text-slate-400">
          분석할 도메인 에이전트를 선택해주세요.
        </p>
      </header>

      <div className="mx-auto grid w-full max-w-5xl flex-1 grid-cols-2 gap-6 pb-10">
        {agents.map((agent) => {
          const active = selectedId === agent.id;

          return (
            <button
              key={agent.id}
              onClick={() => onPick(agent.id)}
              className={`relative flex flex-col items-center justify-center rounded-2xl border p-8 text-center transition-all hover:-translate-y-1 hover:border-blue-500/60 hover:shadow-2xl hover:shadow-blue-500/10 ${
                active
                  ? "border-blue-500 bg-blue-500/15"
                  : "border-slate-800 bg-slate-900/60 hover:bg-slate-800/80"
              }`}
            >
              {active && (
                <span className="absolute right-4 top-4 flex h-8 w-8 items-center justify-center rounded-full bg-blue-500 shadow-lg">
                  <Check className="h-5 w-5 text-white" />
                </span>
              )}

              <div className={`${active ? "text-blue-300" : "text-slate-400"} mb-2`}>
                {React.cloneElement(agent.icon as React.ReactElement, { className: "h-16 w-16" })}
              </div>

              <h3 className="mt-6 text-2xl font-bold">{agent.id}</h3>
              <p className="mt-4 px-6 text-sm leading-relaxed text-slate-400 line-clamp-2">
                {agent.desc}
              </p>
            </button>
          );
        })}
      </div>
    </section>
  );
}