import React, { useState, useMemo } from "react";
import { C } from "../../constants/theme";
import { labelForAutoFixType } from "../../utils/cadUtils";

export function ViolationDetailModal({ ent, onClose, onZoom, onApprove, onReject, resolved }: any) {
  const v = ent?.violation;
  const vid = v?.id != null && v.id !== "" ? String(v.id) : null;
  const isRes = vid ? resolved.has(vid) : true;
  const fixLabel = labelForAutoFixType(ent);

  const severityColors: Record<string, string> = {
    Critical: "#ef4444",
    Major: "#f97316",
    Minor: "#eab308",
  };
  const sColor = severityColors[v?.severity] || "#9ca3af";

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center sm:items-center" style={{ background: "rgba(0,0,0,0.65)" }} onClick={onClose}>
      <div className="w-full max-w-sm rounded-t-xl sm:rounded-xl overflow-hidden shadow-2xl flex flex-col" style={{ background: C.card, border: `1px solid ${C.border}`, maxHeight: "80vh" }} onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-4 py-3 shrink-0" style={{ borderBottom: `1px solid ${C.border}`, background: C.panel }}>
          <div className="flex items-center gap-2 min-w-0">
            {v?.severity && <span className="shrink-0 text-[10px] font-bold px-1.5 py-0.5 rounded" style={{ background: sColor + "22", color: sColor, border: `1px solid ${sColor}55` }}>{v.severity}</span>}
            <span className="text-[13px] font-semibold truncate" style={{ color: C.textPrimary }}>{v?.rule || v?.description || "위반 항목"}</span>
          </div>
          <button onClick={onClose} className="shrink-0 ml-2 text-[16px] leading-none" style={{ color: C.textMuted }}>✕</button>
        </div>

        <div className="overflow-y-auto px-4 py-3 flex flex-col gap-3 flex-1">
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px]" style={{ color: C.textSub }}>
            {ent?.handle && <span>Handle: <code className="text-gray-300">{ent.handle}</code></span>}
            {ent?.layer && <span>Layer: <code className="text-gray-300">{ent.layer}</code></span>}
            {ent?.type && <span>Type: <code className="text-gray-300">{ent.type}</code></span>}
          </div>

          {v?.description && (
            <div>
              <p className="text-[10px] font-medium mb-1" style={{ color: C.textMuted }}>위반 내용</p>
              <p className="text-[12px] leading-relaxed whitespace-pre-wrap" style={{ color: C.textPrimary }}>{v.description}</p>
            </div>
          )}

          {v?.suggestion && (
            <div className="rounded-md px-3 py-2" style={{ background: "rgba(0,120,212,0.08)", border: `1px solid ${C.accent}44` }}>
              <p className="text-[10px] font-medium mb-1" style={{ color: C.accent }}>권고 조치</p>
              <p className="text-[12px] leading-relaxed whitespace-pre-wrap" style={{ color: "#93c5fd" }}>{v.suggestion}</p>
            </div>
          )}

          {v?.auto_fix && (
            <div className="rounded-md px-3 py-2" style={{ background: "rgba(255,255,255,0.03)", border: `1px solid ${C.border}` }}>
              <p className="text-[10px] font-medium mb-1" style={{ color: C.textMuted }}>자동 수정</p>
              <div className="flex items-center gap-2">
                {fixLabel && <span className="text-[11px] px-1.5 py-0.5 rounded border" style={{ border: `1px solid ${C.border}`, color: C.textSub }}>{fixLabel}</span>}
                <span className="text-[11px]" style={{ color: C.textSub }}>
                  {v.auto_fix.type === "MOVE" && "이동 미리보기 (원본 유지, 빨간 복사본 생성)"}
                  {v.auto_fix.type === "ROTATE" && "회전 미리보기 (원본 유지, 빨간 복사본 생성)"}
                  {v.auto_fix.type === "DELETE" && "삭제 제안 (원본 유지, 확인 후 수동 삭제)"}
                  {!["MOVE", "ROTATE", "DELETE"].includes(v.auto_fix.type || "") && "승인 시 CAD에 즉시 반영"}
                </span>
              </div>
            </div>
          )}
        </div>

        <div className="shrink-0 px-4 py-3 flex gap-2" style={{ borderTop: `1px solid ${C.border}` }}>
          <button type="button" onClick={() => { onZoom(ent); onClose(); }} className="flex-1 py-2 rounded text-[12px] font-medium transition-colors" style={{ background: C.hover, color: C.textPrimary, border: `1px solid ${C.border}` }}>줌인</button>
          {!isRes && vid && (
            <>
              <button type="button" onClick={() => { onReject(vid); onClose(); }} className="py-2 px-3 rounded text-[12px]" style={{ color: C.textSub }}>무시</button>
              <button type="button" onClick={() => { onApprove(vid); onClose(); }} className="flex-1 py-2 rounded text-[12px] font-medium" style={{ background: C.accent, color: "#fff" }}>승인</button>
            </>
          )}
          {(isRes || !vid) && <span className="flex-1 py-2 text-center text-[11px]" style={{ color: C.textMuted }}>{isRes ? "처리 완료" : "승인 불가 (ID 없음)"}</span>}
        </div>
      </div>
    </div>
  );
}

export function ViolationPane({ violations, resolved, onApprove, onReject, onZoom, onApproveAll, onRejectAll }: any) {
  const [detailEnt, setDetailEnt] = useState<any>(null);

  if (!violations || violations.length === 0) {
    return <div className="p-4 text-center text-[12px] text-gray-500" style={{ color: C.textMuted }}>검토·수정 대기 항목이 없습니다.</div>;
  }

  const { list, groups } = useMemo(() => {
    const rows = violations.map((ent: any, idx: number) => {
      const rawId = ent.violation?.id;
      const vid = rawId != null && rawId !== "" ? String(rawId) : null;
      const isRes = vid ? resolved.has(vid) : true;
      return { ent, idx, vid, isRes };
    });
    const keyOf = (v: any) => {
      const a = (v?.rule || "").trim();
      const b = (v?.description || "").trim();
      const c = (v?.suggestion || "").trim();
      if (a || b || c) return `${a}|||${b}|||${c}`;
      return `id:${v?.id ?? "?"}`;
    };
    const m = new Map<string, typeof rows>();
    for (const item of rows) {
      const v = item.ent.violation;
      const k = keyOf(v);
      if (!m.has(k)) m.set(k, []);
      m.get(k)!.push(item);
    }
    return { list: rows, groups: Array.from(m.entries()) };
  }, [violations, resolved]);

  const pending = list.filter((x: any) => x.vid && !x.isRes);

  const severityBadge = (sev?: string) => {
    if (!sev) return null;
    const map: Record<string, { bg: string; color: string }> = {
      Critical: { bg: "rgba(239,68,68,0.15)", color: "#fca5a5" },
      Major: { bg: "rgba(249,115,22,0.15)", color: "#fdba74" },
      Minor: { bg: "rgba(234,179,8,0.15)", color: "#fde047" },
    };
    const s = map[sev] || { bg: "rgba(156,163,175,0.15)", color: "#9ca3af" };
    return <span className="shrink-0 text-[9px] font-bold px-1 py-0.5 rounded" style={{ background: s.bg, color: s.color }}>{sev}</span>;
  };

  return (
    <>
      {detailEnt && <ViolationDetailModal ent={detailEnt} onClose={() => setDetailEnt(null)} onZoom={onZoom} onApprove={onApprove} onReject={onReject} resolved={resolved} />}
      <div className="p-3 space-y-2">
        <p className="text-[11px] px-0.5 leading-relaxed" style={{ color: C.textSub }}>아래에서 <strong style={{ color: C.textPrimary }}>수정 승인</strong>을 누르면 AutoCAD에 반영됩니다.</p>
        <div className="flex items-center justify-between px-0.5">
          <span className="text-[11px]" style={{ color: C.textSub }}>총 <strong style={{ color: C.textPrimary }}>{violations.length}건</strong> · 미처리 <strong style={{ color: "#fbbf24" }}>{pending.length}건</strong></span>
          {pending.length > 0 && (
            <div className="flex items-center gap-1.5">
              <button type="button" onClick={onRejectAll} className="text-[11px] font-medium px-2.5 py-1 rounded" style={{ background: "rgba(248,113,113,0.2)", color: "#fca5a5", border: "1px solid rgba(248,113,113,0.4)" }}>전체 무시 ({pending.length})</button>
              <button type="button" onClick={onApproveAll} className="text-[11px] font-medium px-2.5 py-1 rounded" style={{ background: C.accent, color: "#fff" }}>모두 승인 ({pending.length})</button>
            </div>
          )}
        </div>

        {groups.map(([gKey, items], gi) => {
          const first = items[0];
          const v0 = first.ent.violation;
          const groupResolved = items.every((x: any) => x.isRes);
          const n = items.length;
          const ruleText = v0?.rule || v0?.description || `항목 ${first.ent.handle ?? first.idx + 1}`;

          return (
            <div key={`g-${gKey.slice(0, 80)}-${gi}`} className="rounded-lg overflow-hidden" style={{ border: `1px solid ${groupResolved ? C.borderSubtle : C.border}`, background: C.card, opacity: groupResolved ? 0.45 : 1 }}>
              <div className="px-3 py-2" style={{ borderBottom: `1px solid ${C.borderSubtle}`, background: "rgba(255,255,255,0.02)" }}>
                <div className="flex items-start gap-1.5 min-w-0">
                  {severityBadge(v0?.severity)}
                  <span className="text-[12px] font-semibold leading-snug flex-1 min-w-0" style={{ color: C.textPrimary }}>{ruleText.length > 80 ? ruleText.slice(0, 80) + "…" : ruleText}</span>
                  {n > 1 && <span className="shrink-0 text-[9px] px-1.5 py-0.5 rounded-full font-medium" style={{ background: "rgba(251,191,36,0.15)", color: "#fbbf24" }}>×{n}</span>}
                </div>
                {v0?.description && v0.description !== ruleText && <p className="text-[11px] mt-1 leading-snug line-clamp-2" style={{ color: C.textSub }}>{v0.description}</p>}
              </div>

              <ul className="divide-y list-none p-0 m-0" style={{ borderColor: C.borderSubtle }}>
                {items.map((row: any, subIdx: number) => {
                  const { ent, idx, vid, isRes } = row;
                  const v = ent.violation;
                  const fixLabel = labelForAutoFixType(ent);
                  const canAct = Boolean(vid);
                  const instanceLabel = n > 1 ? `#${subIdx + 1}  H:${ent.handle || "?"}${ent.layer ? `  ·  ${ent.layer}` : ""}` : `H:${ent.handle || "?"}${ent.layer ? `  ·  ${ent.layer}` : ""}`;

                  return (
                    <li key={`${vid ?? idx}`} className={`px-3 py-2.5 ${isRes ? "opacity-40" : ""}`}>
                      <div className="flex items-center gap-2">
                        <code className="text-[10px] flex-1 min-w-0 truncate" style={{ color: C.textMuted }}>{instanceLabel}</code>
                        {fixLabel && <span className="shrink-0 text-[9px] px-1 py-0.5 rounded" style={{ background: "rgba(255,255,255,0.05)", color: C.textSub, border: `1px solid ${C.borderSubtle}` }}>{fixLabel}</span>}
                        <button type="button" title="AutoCAD에서 해당 위치로 줌인" onClick={() => onZoom(ent)} className="shrink-0 text-[11px] px-1.5 py-0.5 rounded transition-colors" style={{ color: "#60a5fa", background: "rgba(96,165,250,0.1)", border: "1px solid rgba(96,165,250,0.25)" }}>⊕</button>
                        <button type="button" title="상세 보기" onClick={() => setDetailEnt(ent)} className="shrink-0 text-[11px] px-1.5 py-0.5 rounded transition-colors" style={{ color: C.textSub, background: "rgba(255,255,255,0.05)", border: `1px solid ${C.borderSubtle}` }}>⋯</button>
                      </div>

                      {n === 1 && v?.suggestion && <p className="text-[11px] mt-1.5 leading-snug pl-2" style={{ color: "#93c5fd", borderLeft: "2px solid rgba(96,165,250,0.3)" }}>{v.suggestion.length > 100 ? v.suggestion.slice(0, 100) + "…" : v.suggestion}</p>}

                      {!isRes && canAct && (
                        <div className="flex justify-end gap-2 mt-2">
                          <button type="button" onClick={() => onReject(vid!)} className="text-[11px] px-2 py-1 rounded transition-colors" style={{ color: C.textMuted }}>무시</button>
                          <button type="button" onClick={() => onApprove(vid!)} className="text-[11px] font-medium px-3 py-1 rounded" style={{ background: C.accent, color: "#fff" }}>승인</button>
                        </div>
                      )}
                      {!isRes && !canAct && <p className="text-[10px] mt-1.5" style={{ color: "#f97316" }}>항목 ID 없음 — 백엔드 로그 확인</p>}
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })}
      </div>
    </>
  );
}