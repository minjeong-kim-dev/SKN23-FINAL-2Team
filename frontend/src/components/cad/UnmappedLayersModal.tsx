/*
 * File: frontend/src/components/cad/UnmappedLayersModal.tsx
 * Description: MappingAgent unmapped 레이어에 대해 표준 용어(배관)를 지정·저장
 */

import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import {
  fetchPipingStandardTerms,
  saveLayerMappings,
  type LayerMappingRow,
  type StandardTermRow,
} from "../../api/cadApi";

const C = {
  bg: "#1e1e1e",
  panel: "#252526",
  border: "#3c3c3c",
  text: "#cccccc",
  sub: "#858585",
  accent: "#0078d4",
} as const;

type Props = {
  open: boolean;
  onClose: () => void;
  /** 레이어(또는 미분류) 이름 */
  layerNames: string[];
  onSaved: () => void;
};

export default function UnmappedLayersModal({ open, onClose, layerNames, onSaved }: Props) {
  const [terms, setTerms] = useState<StandardTermRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** 레이어명 → standard_term_id */
  const [choices, setChoices] = useState<Record<string, string>>({});
  /** 레이어명 → layer_role (arch|mep|aux, 선택) */
  const [roles, setRoles] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!open) return;
    setError(null);
    setLoading(true);
    setChoices({});
    setRoles({});
    fetchPipingStandardTerms()
      .then((d) => {
        setTerms(d.terms || []);
      })
      .catch((e) => {
        setError(axiosErrorMessage(e));
      })
      .finally(() => setLoading(false));
  }, [open, layerNames.length, layerNames.join("|")]);

  if (!open) return null;
  if (typeof document === "undefined") return null;

  const labelForTerm = (t: StandardTermRow) => {
    const c = t.category ? String(t.category).trim() : "";
    return c ? `${c} · ${t.standard_name}` : t.standard_name;
  };

  const handleSave = async () => {
    const orgId = (localStorage.getItem("skn23_org_id") || "").trim();
    if (!orgId) {
      setError("조직 ID가 없습니다. 설정에서 API·라이선스 등록을 완료하세요.");
      return;
    }
    const mappings = layerNames
      .map((name) => {
        const id = choices[name];
        if (!id) return null;
        const row: LayerMappingRow = { source_key: name, standard_term_id: id };
        const lr = (roles[name] || "").trim();
        if (lr === "arch" || lr === "mep" || lr === "aux") row.layer_role = lr;
        return row;
      })
      .filter(Boolean) as LayerMappingRow[];
    if (mappings.length === 0) {
      setError("저장할 항목을 한 개 이상 선택하세요.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await saveLayerMappings(orgId, mappings);
      onSaved();
      onClose();
    } catch (e) {
      setError(axiosErrorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  return createPortal(
    <div
      className="fixed inset-0 z-[10000] flex items-center justify-center p-3 sm:p-4"
      style={{ background: "rgba(0,0,0,0.55)" }}
      role="dialog"
      aria-modal="true"
    >
      <div
        className="w-full max-w-lg max-h-[min(92dvh,640px)] overflow-hidden rounded border shadow-xl"
        style={{ background: C.panel, borderColor: C.border }}
      >
        <div className="px-4 py-3 border-b" style={{ borderColor: C.border }}>
          <h2 className="text-sm font-semibold" style={{ color: C.text }}>
            미등록 레이어 · 블록명
          </h2>
          <p className="text-xs mt-1" style={{ color: C.sub }}>
            이 도면에서 사전에 매핑되지 않은 이름이 {layerNames.length}개 있습니다. 표준 용어(배관)에 연결하면
            이후 추출·검토에 반영됩니다.
          </p>
        </div>

        <div className="px-4 py-3 max-h-[min(60vh,420px)] overflow-y-auto text-xs">
          {loading && <p style={{ color: C.sub }}>표준 용어 목록을 불러오는 중…</p>}
          {error && (
            <p className="mb-2" style={{ color: "#f48771" }}>
              {error}
            </p>
          )}
          {!loading && terms.length === 0 && !error && (
            <p style={{ color: C.sub }}>
              DB에 배관 표준 용어(standard_terms, domain=piping)가 없습니다. 관리자에게 시드 등록을 요청하세요.
            </p>
          )}
          {!loading &&
            terms.length > 0 &&
            layerNames.map((name) => (
              <div key={name} className="mb-3 flex flex-col gap-1">
                <span style={{ color: C.sub }}>{name}</span>
                <select
                  className="w-full rounded border px-2 py-1.5 outline-none"
                  style={{
                    background: C.bg,
                    borderColor: C.border,
                    color: C.text,
                  }}
                  value={choices[name] || ""}
                  onChange={(e) =>
                    setChoices((prev) => ({ ...prev, [name]: e.target.value }))
                  }
                >
                  <option value="">— 용어 선택 —</option>
                  {terms.map((t) => (
                    <option key={t.id} value={t.id}>
                      {labelForTerm(t)}
                    </option>
                  ))}
                </select>
                <span style={{ color: C.sub }}>레이어 역할(선택 · DB 오버라이드)</span>
                <select
                  className="w-full rounded border px-2 py-1.5 outline-none"
                  style={{
                    background: C.bg,
                    borderColor: C.border,
                    color: C.text,
                  }}
                  value={roles[name] || ""}
                  onChange={(e) =>
                    setRoles((prev) => ({ ...prev, [name]: e.target.value }))
                  }
                >
                  <option value="">— 휴리스틱 자동 —</option>
                  <option value="arch">건축·구조 (arch)</option>
                  <option value="mep">설비·배관 (mep)</option>
                  <option value="aux">보조(DIM·해치 등, aux)</option>
                </select>
              </div>
            ))}
        </div>

        <div
          className="px-4 py-3 flex justify-end gap-2 border-t"
          style={{ borderColor: C.border }}
        >
          <button
            type="button"
            className="px-3 py-1.5 rounded text-xs"
            style={{ color: C.sub }}
            onClick={onClose}
            disabled={saving}
          >
            닫기
          </button>
          <button
            type="button"
            className="px-3 py-1.5 rounded text-xs text-white"
            style={{ background: C.accent }}
            onClick={handleSave}
            disabled={saving || loading || terms.length === 0}
          >
            {saving ? "저장 중…" : "선택 항목 저장"}
          </button>
        </div>
      </div>
    </div>,
    document.body
  );
}

function axiosErrorMessage(e: unknown): string {
  if (typeof e === "object" && e && "response" in e) {
    const r = (e as { response?: { data?: { detail?: string } } }).response;
    if (r?.data?.detail) return String(r.data.detail);
  }
  if (e instanceof Error) return e.message;
  return "요청에 실패했습니다.";
}
