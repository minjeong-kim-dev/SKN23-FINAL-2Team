/*
 * File    : frontend/src/components/spec/SpecManagerModal.tsx
 * Author      : 김지우
 * Create      : 2026-04-06
 * Description : 시방서 관리 모달 (커스텀 알림 시스템 통합, UI 최적화)
 */

import React, { useState, useEffect, useRef } from "react";
import { Upload, Trash2, FileText, FolderOpen, Search, X, Check, AlertCircle } from "lucide-react";

// ── AutoCAD 다크 테마 색상 ─────────────────────────────────────────
const T = {
  bg:          "#1e1e1e",
  panelBg:     "#252526",
  cardBg:      "#2d2d2d",
  inputBg:     "#3c3c3c",
  border:      "#3c3c3c",
  borderLight: "#4a4a4a",
  text:        "#cccccc",
  textSub:     "#999999",
  textMuted:   "#666666",
  accent:      "#0078d4",
  accentHover: "#1a8ae8",
  hover:       "#2a2d2e",
  selected:    "#094771",
  danger:      "#f14c4c",
  dangerHover: "#d73a3a",
  white:       "#e8e8e8",
} as const;

export interface SpecDocument {
  id: string;
  project_id: string;
  session_id: string;
  file_name: string;
  storage_type: string;
  storage_url: string;
  comment: string;
  status: string;
  expires_at: string;
  created_at: string;
}

interface Props {
  isOpen: boolean;
  onClose: () => void;
}

export default function SpecManagerModal({ isOpen, onClose }: Props) {
  const [activeTab, setActiveTab] = useState<"upload" | "manage">("upload");

  // ── 업로드 폼 상태 ──
  const [files, setFiles] = useState<File[]>([]);
  const [comment, setComment] = useState("");
  const [retention, setRetention] = useState<number | "">(30);
  const [isUploading, setIsUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // ── 목록 관리 상태 ──
  const [specList, setSpecList] = useState<SpecDocument[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");

  // ── 알림 및 컨펌 상태 ──
  const [notice, setNotice] = useState<{ isOpen: boolean; title: string; message: string; type: "success" | "info" }>({
    isOpen: false,
    title: "",
    message: "",
    type: "info"
  });
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);

  // 더미 데이터 로드
  useEffect(() => {
    if (activeTab === "manage") {
      setIsLoading(true);
      setTimeout(() => {
        setSpecList([
          {
            id: "doc-001",
            project_id: "A",
            session_id: "1",
            storage_type: "s3",
            storage_url: "",
            status: "completed",
            file_name: "A프로젝트_건축시방서_최종.pdf",
            comment: "A프로젝트 시방서",
            created_at: new Date().toISOString(),
            expires_at: new Date(new Date().setMonth(new Date().getMonth() + 3)).toISOString(),
          },
        ]);
        setIsLoading(false);
      }, 300);
    }
  }, [activeTab]);

  // 핸들러
  const showAlert = (title: string, message: string, type: "success" | "info" = "info") => {
    setNotice({ isOpen: true, title, message, type });
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) {
      const newFiles = Array.from(e.target.files);
      setFiles((prev) => [...prev, ...newFiles]);
    }
    if (e.target) e.target.value = "";
  };

  const removeFile = (index: number) => {
    setFiles((prev) => prev.filter((_, i) => i !== index));
  };

  const handleUpload = () => {
    if (files.length === 0) return;
    setIsUploading(true);
    setTimeout(() => {
      showAlert("업로드 성공", `${files.length}개의 파일이 성공적으로 업로드되었습니다.`, "success");
      setIsUploading(false);
      setFiles([]);
      setComment("");
      setActiveTab("manage");
    }, 1500);
  };

  const executeDelete = () => {
    setSpecList((prev) => prev.filter((spec) => !selectedIds.includes(spec.id)));
    setSelectedIds([]);
    setShowDeleteConfirm(false);
    showAlert("삭제 완료", "선택한 시방서가 삭제되었습니다.", "success");
  };

  const handleDeleteRequest = () => {
    if (selectedIds.length === 0) return;
    setShowDeleteConfirm(true);
  };

  const toggleSelectAll = () => {
    if (selectedIds.length === filteredList.length) {
      setSelectedIds([]);
    } else {
      setSelectedIds(filteredList.map((s) => s.id));
    }
  };

  const filteredList = specList.filter((s) =>
    s.file_name.toLowerCase().includes(searchQuery.toLowerCase()) ||
    s.comment.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const fmtDate = (iso: string) => {
    const d = new Date(iso);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  };

  const fmtDateTime = (iso: string) => {
    const d = new Date(iso);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  };

  if (!isOpen) return null;

  return (
    <div style={{ width: "100%", height: "100%", display: "flex", flexDirection: "column", background: T.bg, color: T.text, fontFamily: "'Segoe UI', 'Malgun Gothic', sans-serif", fontSize: "13px", overflow: "hidden", position: "relative" }}>
      {/* 커스텀 우측 상단 종료 버튼 */}
      <div 
        onClick={() => {
          if (window.chrome?.webview) {
            window.chrome.webview.postMessage("CLOSE_MODAL");
          }
          onClose();
        }}
        style={{ position: "absolute", top: "10px", right: "12px", cursor: "pointer", color: T.textMuted, zIndex: 1000, display: "flex", alignItems: "center", justifyContent: "center", width: "24px", height: "24px", borderRadius: "4px" }}
        onMouseEnter={(e) => (e.currentTarget.style.background = "rgba(255,255,255,0.1)")}
        onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
      >
        <X size={18} />
      </div>

      {/* ═══ 1. 상단 탭 바 ═══ */}
      <div style={{ display: "flex", alignItems: "stretch", background: T.panelBg, borderBottom: `1px solid ${T.border}`, height: "40px", flexShrink: 0 }}>
        <button
          onClick={() => setActiveTab("upload")}
          style={{
            display: "flex", alignItems: "center", gap: "6px", padding: "0 20px",
            background: activeTab === "upload" ? T.bg : "transparent",
            color: activeTab === "upload" ? T.white : T.textSub,
            border: "none", borderBottom: activeTab === "upload" ? `2px solid ${T.accent}` : "2px solid transparent",
            cursor: "pointer", fontSize: "13px", fontWeight: activeTab === "upload" ? 600 : 400, transition: "all 0.15s ease",
          }}
        >
          <Upload size={14} /> 시방서 등록
        </button>
        <button
          onClick={() => setActiveTab("manage")}
          style={{
            display: "flex", alignItems: "center", gap: "6px", padding: "0 20px",
            background: activeTab === "manage" ? T.bg : "transparent",
            color: activeTab === "manage" ? T.white : T.textSub,
            border: "none", borderBottom: activeTab === "manage" ? `2px solid ${T.accent}` : "2px solid transparent",
            cursor: "pointer", fontSize: "13px", fontWeight: activeTab === "manage" ? 600 : 400, transition: "all 0.15s ease",
          }}
        >
          <FolderOpen size={14} /> 시방서 관리
        </button>
        <div style={{ flex: 1 }} />
      </div>

      {/* ═══ 2. 메인 콘텐츠 ═══ */}
      <div style={{ flex: 1, overflow: "hidden", display: "flex", flexDirection: "column" }}>

        {/* 탭 1: 시방서 등록 */}
        {activeTab === "upload" && (
          <div style={{ flex: 1, display: "flex", flexDirection: "column", background: T.bg, padding: "24px 32px", overflowY: "auto" }}>
            <div style={{ marginBottom: "24px" }}>
              <div style={{ marginBottom: "10px" }}><div style={{ color: T.white, fontSize: "14px", fontWeight: 600 }}>시방서 파일 선택</div></div>
              <div style={{ display: "flex", gap: "10px", marginBottom: "10px" }}>
                <div style={{ flex: 1, height: "38px", background: T.inputBg, border: `1px solid ${T.border}`, borderRadius: "4px", display: "flex", alignItems: "center", padding: "0 12px", color: T.textSub }}>
                  {files.length > 0 ? `${files.length}개의 파일 선택됨` : "업로드할 시방서를 선택해주세요"}
                </div>
                <button onClick={() => fileInputRef.current?.click()} style={{ padding: "0 20px", height: "38px", background: T.cardBg, color: T.white, border: `1px solid ${T.borderLight}`, borderRadius: "4px", cursor: "pointer", fontSize: "13px" }}>찾아보기</button>
              </div>
              {files.length > 0 && (
                <div style={{ background: "rgba(0,0,0,0.1)", borderRadius: "6px", border: `1px solid ${T.border}`, padding: "4px" }}>
                  {files.map((f, idx) => (
                    <div key={idx} style={{ display: "flex", alignItems: "center", gap: "10px", padding: "6px 12px", borderBottom: idx === files.length - 1 ? "none" : `1px solid ${T.border}`, color: T.text }}>
                      <FileText size={14} style={{ color: T.accent }} />
                      <span style={{ flex: 1, fontSize: "12px" }}>{f.name}</span>
                      <button onClick={() => removeFile(idx)} style={{ background: "transparent", border: "none", color: T.textMuted, cursor: "pointer" }}><Trash2 size={13} /></button>
                    </div>
                  ))}
                </div>
              )}
              <input ref={fileInputRef} type="file" multiple style={{ display: "none" }} onChange={handleFileChange} />
            </div>

            <div style={{ marginBottom: "24px" }}>
              <div style={{ marginBottom: "10px" }}><div style={{ color: T.white, fontSize: "14px", fontWeight: 600 }}>파일 코멘트</div></div>
              <textarea value={comment} onChange={(e) => setComment(e.target.value)} placeholder="설명을 입력해주세요" style={{ width: "100%", height: "100px", background: T.inputBg, color: T.white, border: `1px solid ${T.border}`, borderRadius: "4px", padding: "10px", outline: "none", resize: "none", fontSize: "13px" }} />
            </div>

            <div style={{ marginBottom: "32px" }}>
              <div style={{ marginBottom: "10px" }}><div style={{ color: T.white, fontSize: "14px", fontWeight: 600 }}>파일 보관 기간</div></div>
              <select value={retention} onChange={(e) => setRetention(Number(e.target.value))} style={{ width: "100%", height: "38px", background: T.inputBg, color: T.white, border: `1px solid ${T.border}`, borderRadius: "4px", padding: "0 12px", outline: "none" }}>
                <option value={7}>7일</option><option value={14}>14일</option><option value={30}>30일</option><option value={90}>90일</option><option value={365}>1년</option>
              </select>
            </div>

            <div style={{ display: "flex", justifyContent: "flex-end", gap: "10px", marginTop: "auto", padding: "20px 0", borderTop: `1px solid ${T.border}` }}>
              <button 
                onClick={handleUpload} 
                disabled={files.length === 0 || isUploading} 
                style={{ padding: "0 22px", height: "38px", background: (files.length === 0 || isUploading) ? T.border : T.accent, color: "#fff", border: "none", borderRadius: "4px", cursor: "pointer", fontWeight: 600 }}
              >
                저장
              </button>
              <button 
                onClick={() => { if (window.chrome?.webview) window.chrome.webview.postMessage("CLOSE_MODAL"); onClose(); }} 
                style={{ padding: "0 22px", height: "38px", background: "transparent", color: T.text, border: `1px solid ${T.border}`, borderRadius: "4px", cursor: "pointer" }}
              >
                닫기
              </button>
            </div>
          </div>
        )}

        {/* 탭 2: 시방서 관리 */}
        {activeTab === "manage" && (
          <div style={{ flex: 1, display: "flex", flexDirection: "column", overflow: "hidden" }}>
             <div style={{ display: "flex", alignItems: "center", gap: "8px", padding: "8px 12px", background: T.panelBg, borderBottom: `1px solid ${T.border}`, flexShrink: 0 }}>
              <div style={{ flex: 1, maxWidth: "250px", display: "flex", alignItems: "center", background: T.inputBg, border: `1px solid ${T.border}`, borderRadius: "3px", padding: "0 8px" }}>
                <Search size={14} style={{ color: T.textMuted }} />
                <input type="text" value={searchQuery} onChange={(e) => setSearchQuery(e.target.value)} placeholder="검색..." style={{ flex: 1, padding: "6px", background: "transparent", border: "none", color: T.text, fontSize: "12px", outline: "none" }} />
              </div>
              <div style={{ flex: 1 }} />
              <button onClick={handleDeleteRequest} disabled={selectedIds.length === 0} style={{ display: "flex", alignItems: "center", gap: "4px", padding: "5px 12px", background: selectedIds.length === 0 ? "transparent" : "rgba(241,76,76,0.1)", color: selectedIds.length === 0 ? T.textMuted : T.danger, border: `1px solid ${T.border}`, borderRadius: "3px", fontSize: "12px", cursor: "pointer" }}>
                <Trash2 size={13} /> 삭제
              </button>
            </div>

            {/* 테이블 헤더 추가 */}
            <div style={{ display: "flex", alignItems: "center", padding: "0 12px", height: "32px", background: T.cardBg, borderBottom: `1px solid ${T.border}`, fontSize: "11px", color: T.textSub, fontWeight: 600 }}>
              <div style={{ width: "30px", textAlign: "center" }}><input type="checkbox" checked={selectedIds.length === filteredList.length && filteredList.length > 0} onChange={toggleSelectAll} /></div>
              <div style={{ flex: 2, paddingLeft: "8px" }}>파일명</div>
              <div style={{ flex: 2 }}>코멘트</div>
              <div style={{ flex: 1, textAlign: "center" }}>등록일</div>
              <div style={{ flex: 1, textAlign: "center" }}>파기 예정일</div>
            </div>

            <div style={{ flex: 1, overflowY: "auto" }}>
              {filteredList.map((spec) => (
                <div key={spec.id} onClick={() => setSelectedIds((prev) => prev.includes(spec.id) ? prev.filter((i) => i !== spec.id) : [...prev, spec.id])} style={{ display: "flex", alignItems: "center", padding: "8px 12px", borderBottom: `1px solid ${T.border}`, background: selectedIds.includes(spec.id) ? T.selected : "transparent", cursor: "pointer", fontSize: "12px" }}>
                  <div style={{ width: "30px", textAlign: "center" }}><input type="checkbox" checked={selectedIds.includes(spec.id)} readOnly /></div>
                  <div style={{ flex: 2, fontWeight: 600, paddingLeft: "8px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{spec.file_name}</div>
                  <div style={{ flex: 2, color: T.textSub, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{spec.comment || "-"}</div>
                  <div style={{ flex: 1, textAlign: "center", color: T.textSub }}>{fmtDate(spec.created_at)}</div>
                  <div style={{ flex: 1, textAlign: "center", color: T.danger }}>{fmtDate(spec.expires_at)}</div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* ── 공용 알림 모달 ── */}
      {notice.isOpen && (
        <div style={{ position: "absolute", top: 0, left: 0, width: "100%", height: "100%", background: "rgba(0,0,0,0.7)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 3000 }}>
          <div style={{ width: "300px", background: T.panelBg, border: `1px solid ${notice.type === "success" ? "#4EC9B0" : T.accent}`, borderRadius: "8px", overflow: "hidden" }}>
             <div style={{ padding: "12px 16px", background: notice.type === "success" ? "rgba(78,201,176,0.1)" : "rgba(0,120,212,0.1)", borderBottom: `1px solid ${T.border}`, fontWeight: 600 }}>{notice.title}</div>
             <div style={{ padding: "20px", textAlign: "center", color: T.text }}>{notice.message}</div>
             <div style={{ padding: "12px" }}><button onClick={() => setNotice({ ...notice, isOpen: false })} style={{ width: "100%", padding: "8px", background: notice.type === "success" ? "#4EC9B0" : T.accent, color: "#fff", border: "none", borderRadius: "4px", cursor: "pointer", fontWeight: 600 }}>확인</button></div>
          </div>
        </div>
      )}

      {/* ── 삭제 확인 모달 ── */}
      {showDeleteConfirm && (
        <div style={{ position: "absolute", top: 0, left: 0, width: "100%", height: "100%", background: "rgba(0,0,0,0.7)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 3000 }}>
          <div style={{ width: "300px", background: T.panelBg, border: `1px solid ${T.danger}`, borderRadius: "8px", overflow: "hidden" }}>
             <div style={{ padding: "12px 16px", background: "rgba(241,76,76,0.1)", borderBottom: `1px solid ${T.border}`, fontWeight: 600, color: T.danger }}>삭제 확인</div>
             <div style={{ padding: "20px", textAlign: "center", color: T.text }}>선택한 시방서를 삭제하시겠습니까?</div>
             <div style={{ padding: "12px", display: "flex", gap: "8px" }}>
                <button onClick={executeDelete} style={{ flex: 1, padding: "8px", background: T.danger, color: "#fff", border: "none", borderRadius: "4px", cursor: "pointer" }}>예</button>
                <button onClick={() => setShowDeleteConfirm(false)} style={{ flex: 1, padding: "8px", background: "transparent", color: T.text, border: `1px solid ${T.border}`, borderRadius: "4px", cursor: "pointer" }}>아니오</button>
             </div>
          </div>
        </div>
      )}
    </div>
  );
}
