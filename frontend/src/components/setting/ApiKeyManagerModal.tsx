/*
 * File    : frontend/src/components/setting/ApiKeyManagerModal.tsx
 * Author      : 김지우
 * Create      : 2026-04-16
 * Description : API Key 관리 모달 (커스텀 알림 시스템 통합, UI 정밀화)
 */

import React, { useState, useEffect } from "react";
import { Key, Eye, EyeOff, Users, Info, ShieldCheck, Check, AlertCircle, X, Trash2 } from "lucide-react";

// ── AutoCAD 다크 테마 색상 ──────────────────────────────────────────
const T = {
  bg: "#1e1e1e",
  panelBg: "#252526",
  cardBg: "#2d2d2d",
  inputBg: "#3c3c3c",
  border: "#3c3c3c",
  borderLight: "#4a4a4a",
  text: "#cccccc",
  textSub: "#999999",
  textMuted: "#666666",
  accent: "#0078d4",
  accentHover: "#1a8ae8",
  hover: "#2a2d2e",
  selected: "#094771",
  danger: "#f14c4c",
  dangerHover: "#d73a3a",
  white: "#e8e8e8",
} as const;

interface ApiKeyEntry {
  id: string;
  userName: string;
  companyName: string;
  createdAt: string;
  isMe?: boolean;
}

interface Props {
  isOpen: boolean;
  onClose: () => void;
}

export default function ApiKeyManagerModal({ isOpen, onClose }: Props) {
  // 초기 상태: 로컬 스토리지에서 등록 여부 확인
  const [isKeyRegistered, setIsKeyRegistered] = useState(() => {
    return localStorage.getItem("skn23_api_key_registered") === "true";
  });
  
  const [activeTab, setActiveTab] = useState<"register" | "manage">(
    isKeyRegistered ? "manage" : "register"
  );

  // ── 데이터 상태 ──
  const [apiKey, setApiKey] = useState(() => localStorage.getItem("skn23_api_key") || "");
  const [showKey, setShowKey] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [keyList, setKeyList] = useState<ApiKeyEntry[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [authError, setAuthError] = useState("");

  // ── 컨펌 및 알림 모달 상태 ──
  const [showConfirmModal, setShowConfirmModal] = useState(false);
  const [showDeleteModal, setShowDeleteModal] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ isOpen: boolean; title: string; message: string; type: "success" | "info" }>({
    isOpen: false,
    title: "",
    message: "",
    type: "info"
  });

  // 더미 데이터 로드 (관리 탭 오픈 시)
  useEffect(() => {
    if (activeTab === "manage") {
      setIsLoading(true);
      setTimeout(() => {
        setKeyList([
          { id: "user-4", userName: "송주엽", companyName: "skn23", createdAt: "2026-04-16", isMe: true },
          { id: "user-1", userName: "김지우", companyName: "skn23", createdAt: "2026-04-12" },
          { id: "user-2", userName: "양창일", companyName: "skn23", createdAt: "2026-04-14" },
          { id: "user-3", userName: "김다빈", companyName: "skn23", createdAt: "2026-04-15" },
        ]);
        setIsLoading(false);
      }, 300);
    }
  }, [activeTab]);

  // ── 핸들러 ──
  const showAlert = (title: string, message: string, type: "success" | "info" = "info") => {
    setNotice({ isOpen: true, title, message, type });
  };

  const handleRegister = async () => {
    setAuthError("");
    if (!apiKey.trim()) {
      setAuthError("API Key를 입력해주세요.");
      return;
    }

    setIsSaving(true);
    try {
      // ★ 테스트용 데모 키(1234) 처리
      if (apiKey === "1234") {
        setTimeout(() => {
          localStorage.setItem("skn23_api_key", apiKey);
          localStorage.setItem("skn23_api_key_registered", "true");
          setIsKeyRegistered(true);
          setShowConfirmModal(false);
          setShowKey(false);
          setActiveTab("manage");
          setIsSaving(false);
          showAlert("등록 성공", "테스트용 API 키가 성공적으로 등록되었습니다.", "success");
        }, 500);
        return;
      }

      // 백엔드 API를 통한 실키 검증
      const response = await fetch("http://localhost:8000/api/v1/licenses/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: apiKey }),
      });

      if (!response.ok) {
        const errorData = await response.json();
        setAuthError(errorData.detail || "유효하지 않은 키입니다. 다시 확인해주세요.");
        setIsSaving(false);
        setShowConfirmModal(false);
        return;
      }

      localStorage.setItem("skn23_api_key", apiKey);
      localStorage.setItem("skn23_api_key_registered", "true");
      setIsKeyRegistered(true);
      setShowConfirmModal(false);
      setShowKey(false);
      setActiveTab("manage");
      showAlert("등록 성공", "API 키가 성공적으로 등록되었습니다.", "success");
    } catch (error) {
      setAuthError("서버와의 통신 중 오류가 발생했습니다.");
      setShowConfirmModal(false);
    } finally {
      setIsSaving(false);
    }
  };

  const confirmDelete = () => {
    if (!showDeleteModal) return;
    setKeyList((prev) => prev.filter((item) => item.id !== showDeleteModal));
    setShowDeleteModal(null);
    showAlert("삭제 완료", "본인 기기 정보가 삭제되었습니다.", "success");
  };

  const requestRegister = () => {
    if (!apiKey.trim()) {
      showAlert("입력 오류", "등록할 API Key를 입력해주세요.");
      return;
    }
    setShowConfirmModal(true);
  };

  const handleClose = () => {
    if (window.chrome?.webview) {
      window.chrome.webview.postMessage("CLOSE_MODAL");
    }
    onClose();
  };

  if (!isOpen) return null;

  return (
    <div style={{ width: "100%", height: "100%", display: "flex", flexDirection: "column", background: T.bg, color: T.text, fontFamily: "'Segoe UI', 'Malgun Gothic', sans-serif", fontSize: "13px", overflow: "hidden", position: "relative" }}>
      {/* 커스텀 우측 상단 종료 버튼 */}
      <div 
        onClick={handleClose}
        style={{ position: "absolute", top: "16px", right: "20px", cursor: "pointer", color: T.textMuted, zIndex: 1000, display: "flex", alignItems: "center", justifyContent: "center", width: "24px", height: "24px", borderRadius: "4px" }}
        onMouseEnter={(e) => (e.currentTarget.style.background = "rgba(255,255,255,0.1)")}
        onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
      >
        <X size={18} />
      </div>

      {/* ── [헤더 섹션] ── */}
      <div style={{ padding: "32px 32px 24px" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "10px", marginBottom: "8px" }}>
          <Key size={24} style={{ color: T.accent }} />
          <h1 style={{ color: T.white, fontSize: "22px", fontWeight: 700, margin: 0 }}>API 관리</h1>
        </div>
        <p style={{ color: T.textSub, fontSize: "13px", margin: 0 }}>API 키와 라이선스를 관리합니다.</p>
      </div>

      {/* ── [토글 탭 바] ── */}
      <div style={{ padding: "0 32px 24px" }}>
        <div style={{ display: "flex", background: T.panelBg, borderRadius: "8px", padding: "4px", border: `1px solid ${T.border}` }}>
          <button 
            onClick={() => setActiveTab("register")}
            style={{ 
              flex: 1, height: "36px", border: "none", borderRadius: "6px", cursor: "pointer", fontSize: "13px", fontWeight: 600,
              background: activeTab === "register" ? T.accent : "transparent",
              color: activeTab === "register" ? "#fff" : T.textSub,
              transition: "all 0.2s ease"
            }}
          >
            등록
          </button>
          <button 
            onClick={() => isKeyRegistered && setActiveTab("manage")}
            disabled={!isKeyRegistered}
            style={{ 
              flex: 1, height: "36px", border: "none", borderRadius: "6px", cursor: isKeyRegistered ? "pointer" : "not-allowed", fontSize: "13px", fontWeight: 600,
              background: activeTab === "manage" ? T.accent : "transparent",
              color: activeTab === "manage" ? "#fff" : (isKeyRegistered ? T.textSub : T.textMuted),
              transition: "all 0.2s ease",
              opacity: isKeyRegistered ? 1 : 0.5
            }}
          >
            라이선스 목록
          </button>
        </div>
      </div>

      {/* ── [메인 콘텐츠 영역] ── */}
      <div style={{ flex: 1, overflowY: "auto", padding: "0 32px 32px", display: "flex", flexDirection: "column" }}>
        
        {/* 1. 등록 탭 */}
        {activeTab === "register" && (
          <div style={{ flex: 1, display: "flex", flexDirection: "column" }}>
            <div style={{ marginBottom: "24px" }}>
              <label style={{ display: "block", color: T.text, fontSize: "13px", fontWeight: 600, marginBottom: "12px" }}>API 키 (64자)</label>
              <div style={{ position: "relative" }}>
                <input
                  type={showKey ? "text" : "password"}
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  placeholder="sk_live_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
                  style={{ 
                    width: "100%", padding: "16px 50px 16px 16px", background: T.inputBg, color: T.white, border: `1px solid ${T.borderLight}`, borderRadius: "8px", 
                    outline: "none", fontSize: "13px", fontFamily: "monospace", boxSizing: "border-box" 
                  }}
                  onFocus={(e) => e.currentTarget.style.borderColor = T.accent}
                  onBlur={(e) => e.currentTarget.style.borderColor = T.borderLight}
                />
                <button 
                  onClick={() => setShowKey(!showKey)} 
                  style={{ position: "absolute", right: "12px", top: "50%", transform: "translateY(-50%)", background: "transparent", border: "none", color: T.textMuted, cursor: "pointer", display: "flex", alignItems: "center", justifyContent: "center" }}
                >
                  {showKey ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
              <div style={{ textAlign: "right", color: T.textMuted, fontSize: "11px", marginTop: "6px" }}>{apiKey.length} / 64자</div>
            </div>

            {authError && (
              <div style={{ display: "flex", alignItems: "center", gap: "6px", color: T.danger, fontSize: "12px", marginBottom: "16px" }}>
                <AlertCircle size={14} /> {authError}
              </div>
            )}

            <div style={{ textAlign: "right", marginBottom: "32px" }}>
              <button 
                onClick={requestRegister}
                disabled={isSaving || !apiKey.trim()}
                style={{ 
                  display: "inline-flex", alignItems: "center", gap: "8px", padding: "10px 24px", 
                  background: (!apiKey.trim() || isSaving) ? T.inputBg : T.accent, 
                  color: "#fff", border: "none", borderRadius: "6px", fontWeight: 600, cursor: "pointer" 
                }}
              >
                <Key size={16} /> 등록하기
              </button>
            </div>

            {/* 주요 안내사항 카드 */}
            <div style={{ background: "rgba(0,0,0,0.15)", borderRadius: "10px", padding: "20px", border: `1px solid ${T.border}` }}>
              <div style={{ fontWeight: 600, color: T.white, marginBottom: "12px", display: "flex", alignItems: "center", gap: "6px" }}>
                <Info size={14} /> 주요 안내사항:
              </div>
              <ul style={{ margin: 0, paddingLeft: "18px", color: T.textSub, fontSize: "12px", listStyleType: "disc", display: "flex", flexDirection: "column", gap: "8px" }}>
                <li>API 키는 대소문자를 구분하며 정확히 64자여야 합니다.</li>
                <li>각 라이선스는 전체 할당량에서 하나를 차지합니다.</li>
                <li>활성화된 라이선스는 다른 기기로 이전할 수 없습니다.</li>
                <li>API 키를 안전하게 보관하고 공유하지 마세요.</li>
              </ul>
            </div>
          </div>
        )}

        {/* 2. 관리/목록 탭 */}
        {activeTab === "manage" && (
          <div style={{ flex: 1, display: "flex", flexDirection: "column" }}>
            {/* 사용 현황 프로그레스 바 */}
            <div style={{ background: T.panelBg, borderRadius: "10px", padding: "20px", border: `1px solid ${T.border}`, marginBottom: "24px" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", marginBottom: "12px" }}>
                <span style={{ fontSize: "14px", color: T.textSub }}>
                  등급 : <span style={{ color: T.accent, fontWeight: 700 }}>PRO</span> 
                  <span style={{ marginLeft: "12px" }}>사용인원: <span style={{ color: T.accent, fontWeight: 700, fontSize: "18px" }}>{keyList.length}/10명</span></span>
                </span>
              </div>
              <div style={{ width: "100%", height: "8px", background: T.inputBg, borderRadius: "4px", overflow: "hidden" }}>
                <div style={{ width: `${(keyList.length / 10) * 100}%`, height: "100%", background: T.accent, borderRadius: "4px" }} />
              </div>
            </div>

            {/* 목록 테이블 */}
            <div style={{ flex: 1 }}>
              <div style={{ display: "flex", padding: "10px 12px", borderBottom: `1px solid ${T.border}`, color: T.textMuted, fontSize: "11px", fontWeight: 600 }}>
                <div style={{ flex: 2 }}>장치 이름</div>
                <div style={{ flex: 1.5 }}>활성화 날짜</div>
                <div style={{ flex: 1, textAlign: "center" }}>상태</div>
                <div style={{ width: "40px", textAlign: "center" }}>관리</div>
              </div>
              {isLoading ? (
                <div style={{ padding: "40px", textAlign: "center", color: T.textMuted }}>데이터를 불러오는 중...</div>
              ) : (
                keyList.map((user) => (
                  <div key={user.id} style={{ display: "flex", alignItems: "center", padding: "14px 12px", borderBottom: `1px solid ${T.border}`, fontSize: "13px" }}>
                    <div style={{ flex: 2, fontWeight: 600, color: T.white }}>{user.userName}</div>
                    <div style={{ flex: 1.5, color: T.textSub, fontSize: "12px" }}>{user.createdAt}</div>
                    <div style={{ flex: 1, display: "flex", justifyContent: "center" }}>
                      <div style={{ background: "rgba(78,201,176,0.1)", color: "#4EC9B0", padding: "4px 10px", borderRadius: "20px", fontSize: "11px", border: "1px solid rgba(78,201,176,0.2)", display: "flex", alignItems: "center", gap: "4px" }}>
                        <Check size={10} /> 활성
                      </div>
                    </div>
                    <div style={{ width: "40px", display: "flex", justifyContent: "center" }}>
                      {user.isMe ? (
                         <button 
                          onClick={() => setShowDeleteModal(user.id)}
                          style={{ background: "transparent", border: "none", color: T.danger, cursor: "pointer", display: "flex", alignItems: "center", justifyContent: "center" }}
                         >
                           <Trash2 size={16} />
                         </button>
                      ) : (
                        <div style={{ color: T.textMuted, opacity: 0.3 }}><Trash2 size={16} /></div>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        )}
      </div>

      {/* ── 공용 모달 레이어 ── */}
      
      {/* 1. 등록 확인 */}
      {showConfirmModal && (
        <div style={{ position: "absolute", top: 0, left: 0, width: "100%", height: "100%", background: "rgba(0,0,0,0.7)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 2000 }}>
          <div style={{ width: "320px", background: T.panelBg, border: `1px solid ${T.border}`, borderRadius: "10px", overflow: "hidden", boxShadow: "0 20px 50px rgba(0,0,0,0.8)" }}>
            <div style={{ padding: "16px", background: "rgba(0,120,212,0.1)", borderBottom: `1px solid ${T.border}`, fontWeight: 600 }}>API 키 등록 확인</div>
            <div style={{ padding: "24px", textAlign: "center", color: T.text }}>API 키를 등록하시겠습니까?</div>
            <div style={{ padding: "16px", display: "flex", gap: "8px" }}>
              <button onClick={handleRegister} style={{ flex: 1, padding: "10px", background: T.accent, color: "#fff", border: "none", borderRadius: "6px", cursor: "pointer" }}>예</button>
              <button onClick={() => setShowConfirmModal(false)} style={{ flex: 1, padding: "10px", background: "transparent", color: T.text, border: `1px solid ${T.border}`, borderRadius: "6px", cursor: "pointer" }}>아니오</button>
            </div>
          </div>
        </div>
      )}

      {/* 2. 장치 삭제 확인 */}
      {showDeleteModal && (
        <div style={{ position: "absolute", top: 0, left: 0, width: "100%", height: "100%", background: "rgba(0,0,0,0.7)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 2000 }}>
          <div style={{ width: "320px", background: T.panelBg, border: `1px solid ${T.danger}`, borderRadius: "10px", overflow: "hidden", boxShadow: "0 20px 50px rgba(0,0,0,0.8)" }}>
            <div style={{ padding: "16px", background: "rgba(241,76,76,0.1)", borderBottom: `1px solid ${T.border}`, fontWeight: 600, color: T.danger }}>삭제 확인</div>
            <div style={{ padding: "24px", textAlign: "center", color: T.text }}>본인 기기를 삭제하시겠습니까?</div>
            <div style={{ padding: "16px", display: "flex", gap: "8px" }}>
              <button onClick={confirmDelete} style={{ flex: 1, padding: "10px", background: T.danger, color: "#fff", border: "none", borderRadius: "6px", cursor: "pointer" }}>예, 삭제합니다</button>
              <button onClick={() => setShowDeleteModal(null)} style={{ flex: 1, padding: "10px", background: "transparent", color: T.text, border: `1px solid ${T.border}`, borderRadius: "6px", cursor: "pointer" }}>취소</button>
            </div>
          </div>
        </div>
      )}

      {/* 3. 공용 알림 (alert 대체) */}
      {notice.isOpen && (
        <div style={{ position: "absolute", top: 0, left: 0, width: "100%", height: "100%", background: "rgba(0,0,0,0.7)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 3000 }}>
          <div style={{ width: "320px", background: T.panelBg, border: `1px solid ${notice.type === "success" ? "#4EC9B0" : T.accent}`, borderRadius: "10px", overflow: "hidden", boxShadow: "0 20px 50px rgba(0,0,0,0.8)" }}>
            <div style={{ padding: "16px", background: notice.type === "success" ? "rgba(78,201,176,0.1)" : "rgba(0,120,212,0.1)", borderBottom: `1px solid ${T.border}`, fontWeight: 600, color: notice.type === "success" ? "#4EC9B0" : T.white }}>
              {notice.title}
            </div>
            <div style={{ padding: "24px", textAlign: "center", color: T.text }}>{notice.message}</div>
            <div style={{ padding: "16px" }}>
              <button 
                onClick={() => setNotice({ ...notice, isOpen: false })} 
                style={{ width: "100%", padding: "10px", background: notice.type === "success" ? "#4EC9B0" : T.accent, color: "#fff", border: "none", borderRadius: "6px", cursor: "pointer", fontWeight: 600 }}
              >
                확인
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
