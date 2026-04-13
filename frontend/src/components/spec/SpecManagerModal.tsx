/*
 * File    : frontend/src/components/spec/SpecManagerModal.tsx
 * Author      : 김지우
 * Create      : 2026-04-06
 * Description : 시방서 등록(S3/DB) 및 자동 파기 관리 모달
 *
 * Modification History :
 *   - 2026-04-06 (김지우) : 초기 구조 생성 및 FastAPI 연동
 *   - 2026-04-07 (김지우) : 라이트/다크모드 자동 대응 및 직관적인 파일 업로드 UI 적용
 */

import React, { useState, useEffect, useRef } from "react";
import { X, Upload, Trash2, FileText } from "lucide-react";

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
  const [file, setFile] = useState<File | null>(null);
  const [comment, setComment] = useState("");
  const [retention, setRetention] = useState<number | "">("");
  const [isUploading, setIsUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // ── 목록 관리 상태 ──
  const [specList, setSpecList] = useState<SpecDocument[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [isLoading, setIsLoading] = useState(false);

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
            expires_at: new Date(
              new Date().setMonth(new Date().getMonth() + 3),
            ).toISOString(),
          },
        ]);
        setIsLoading(false);
      }, 300);
    }
  }, [activeTab]);

  // 핸들러
  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) setFile(e.target.files[0]);
  };

  const handleFileUpload = () => {
    if (!file) return alert("시방서 파일을 선택해주세요.");
    if (!retention) return alert("보관 기간을 선택해주세요.");

    setIsUploading(true);
    setTimeout(() => {
      alert("시방서가 성공적으로 등록되었습니다.");
      setFile(null);
      setComment("");
      setRetention("");
      setIsUploading(false);
      setActiveTab("manage");
    }, 800);
  };

  const handleDelete = () => {
    if (selectedIds.length === 0) return;
    if (window.confirm("선택한 시방서를 파기하시겠습니까?")) {
      setSpecList((prev) =>
        prev.filter((spec) => !selectedIds.includes(spec.id)),
      );
      setSelectedIds([]);
    }
  };

  const handleCancel = () => {
    setFile(null);
    setComment("");
    setRetention("");
    onClose();
  };

  if (!isOpen) return null;

  return (
    // 1. 최상단 컨테이너: 여백 없이 C# 윈도우에 100% 꽉 차도록 설정
    <div className="w-full h-full flex flex-col bg-white dark:bg-[#18181b] text-zinc-900 dark:text-zinc-100 selection:bg-indigo-500/30">
      {/* 2. 상단 네비게이션 (전통적인 탭 스타일 적용) */}
      <div className="shrink-0 flex justify-between items-end px-6 pt-4 bg-zinc-50 dark:bg-[#1f1f22] border-b border-zinc-300 dark:border-zinc-800">
        <div className="flex gap-2">
          <button
            onClick={() => setActiveTab("upload")}
            className={`px-6 py-3 text-[16px] font-bold border-b-[3px] transition-colors ${
              activeTab === "upload"
                ? "border-[#7a7a85] text-[#7a7a85] dark:border-indigo-400 dark:text-indigo-400"
                : "border-transparent text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-300"
            }`}
          >
            시방서 업로드
          </button>
          <button
            onClick={() => setActiveTab("manage")}
            className={`px-6 py-3 text-[16px] font-bold border-b-[3px] transition-colors ${
              activeTab === "manage"
                ? "border-[#7a7a85] text-[#7a7a85] dark:border-indigo-400 dark:text-indigo-400"
                : "border-transparent text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-300"
            }`}
          >
            시방서 관리
          </button>
        </div>
      </div>

      {/* 3. 메인 콘텐츠 영역 (스크롤 생성, 전체 크기는 고정) */}
      <div className="flex-1 overflow-y-auto bg-white dark:bg-[#18181b]">
        {/* ── 탭 1: 시방서 업로드 ── */}
        {activeTab === "upload" && (
          <div className="flex flex-col h-full animate-in fade-in duration-200">
            <div className="flex-1 px-10 py-8 space-y-8">
              {/* 파일 선택 */}
              <div>
                <label className="block text-[15px] font-bold text-zinc-900 dark:text-zinc-100 mb-2">
                  시방서 파일 선택
                </label>
                <div className="flex gap-2">
                  <div className="flex-1 flex items-center px-4 py-3 bg-[#f8f9fa] dark:bg-[#27272a] rounded-md border border-zinc-300 dark:border-zinc-700">
                    <span
                      className={`text-[15px] truncate ${file ? "text-zinc-900 dark:text-white font-medium" : "text-zinc-400 dark:text-zinc-500"}`}
                    >
                      {file ? file.name : "업로드할 시방서 파일을 선택해주세요"}
                    </span>
                  </div>
                  <button
                    onClick={() => fileInputRef.current?.click()}
                    className="shrink-0 px-6 py-3 bg-zinc-100 dark:bg-zinc-800 border border-zinc-300 dark:border-zinc-600 rounded-md text-[15px] font-bold text-zinc-800 dark:text-zinc-200 hover:bg-zinc-200 dark:hover:bg-zinc-700 transition-colors"
                  >
                    찾아보기
                  </button>
                  <input
                    ref={fileInputRef}
                    type="file"
                    className="hidden"
                    accept=".pdf,.txt"
                    onChange={handleFileChange}
                  />
                </div>
              </div>

              {/* 파일 코멘트 */}
              <div>
                <label className="block text-[15px] font-bold text-zinc-900 dark:text-zinc-100 mb-2">
                  파일 코멘트
                </label>
                <textarea
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  maxLength={500}
                  placeholder="시방서에 대한 설명이나 메모를 입력해주세요"
                  className="w-full h-25 px-4 py-3 bg-[#f8f9fa] dark:bg-[#27272a] text-zinc-900 dark:text-zinc-100 placeholder:text-zinc-400 dark:placeholder:text-zinc-500 rounded-md border border-zinc-300 dark:border-zinc-700 outline-none resize-none text-[15px] focus:border-zinc-500 dark:focus:border-zinc-500 transition-colors"
                />
                <div className="text-[13px] text-zinc-500 dark:text-zinc-400 mt-1 text-right">
                  {comment.length} / 500자
                </div>
              </div>

              {/* 파일 보관 기간 */}
              <div>
                <label className="block text-[15px] font-bold text-zinc-900 dark:text-zinc-100 mb-2">
                  파일 보관 기간
                </label>
                <select
                  value={retention}
                  onChange={(e) => setRetention(Number(e.target.value))}
                  className={`w-full px-4 py-3.5 bg-[#f8f9fa] dark:bg-[#27272a] rounded-md border border-zinc-300 dark:border-zinc-700 outline-none text-[15px] appearance-none transition-colors cursor-pointer
                    ${retention === "" ? "text-zinc-400 dark:text-zinc-500" : "text-zinc-900 dark:text-zinc-100 font-medium"}`}
                  style={{
                    backgroundImage: `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' fill='none' viewBox='0 0 24 24' stroke='%23a1a1aa'%3E%3Cpath stroke-linecap='round' stroke-linejoin='round' stroke-width='2' d='M19 9l-7 7-7-7'%3E%3C/path%3E%3C/svg%3E")`,
                    backgroundPosition: "right 16px center",
                    backgroundRepeat: "no-repeat",
                    backgroundSize: "20px",
                  }}
                >
                  <option value="" disabled hidden>
                    보관 기간을 선택해주세요
                  </option>
                  <option value={1}>1개월</option>
                  <option value={2}>2개월</option>
                  <option value={3}>3개월</option>
                  <option value={4}>4개월</option>
                  <option value={5}>5개월</option>
                  <option value={6}>6개월</option>
                  <option value={7}>7개월</option>
                  <option value={8}>8개월</option>
                  <option value={9}>9개월</option>
                  <option value={10}>10개월</option>
                  <option value={11}>11개월</option>
                  <option value={12}>12개월</option>
                </select>
              </div>
            </div>

            {/* 업로드 하단 버튼 영역 */}
            <div className="shrink-0 flex justify-end gap-3 px-10 py-6 bg-zinc-50 dark:bg-[#1f1f22] border-t border-zinc-200 dark:border-zinc-800">
              <button
                onClick={handleCancel}
                className="px-8 py-3 border border-zinc-300 dark:border-zinc-600 rounded-md text-[15px] font-bold text-zinc-800 dark:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-zinc-800 transition-colors"
              >
                닫기
              </button>
              <button
                onClick={handleFileUpload}
                disabled={isUploading || !file}
                className="px-8 py-3 bg-[#7a7a85] dark:bg-indigo-600 hover:bg-[#686873] dark:hover:bg-indigo-500 disabled:opacity-50 text-white rounded-md text-[15px] font-bold flex items-center gap-2 transition-colors"
              >
                <Upload size={18} />
                {isUploading ? "저장 중..." : "저장"}
              </button>
            </div>
          </div>
        )}

        {/* ── 탭 2: 시방서 관리 ── */}
        {activeTab === "manage" && (
          <div className="flex flex-col h-full animate-in fade-in duration-200">
            <div className="flex justify-between items-center px-10 pt-6 pb-4">
              <p className="text-[15px] font-medium text-zinc-600 dark:text-zinc-400">
                총{" "}
                <span className="font-bold text-zinc-900 dark:text-white">
                  {specList.length}
                </span>
                개의 시방서
              </p>
              <button
                onClick={handleDelete}
                disabled={selectedIds.length === 0}
                className="flex items-center gap-2 px-5 py-2.5 bg-white dark:bg-zinc-800 border border-red-300 dark:border-red-900/50 text-red-600 dark:text-red-400 rounded-md text-[14px] font-bold hover:bg-red-50 dark:hover:bg-red-900/20 disabled:opacity-50 transition-colors"
              >
                <Trash2 size={16} /> 삭제
              </button>
            </div>

            {/* 테이블 영역 */}
            <div className="flex-1 px-10 pb-10">
              <div className="h-full border border-zinc-300 dark:border-zinc-700 rounded-md overflow-hidden bg-white dark:bg-[#18181b]">
                <div className="overflow-y-auto h-full scrollbar-thin">
                  <table className="w-full text-left">
                    <thead className="h-10 text-[11px] text-zinc-600 dark:text-zinc-400 bg-[#f8f9fa] dark:bg-[#27272a] sticky top-0 border-b border-zinc-300 dark:border-zinc-700">
                      <tr>
                        <th className="px-5 py-3.5 w-16 text-center border-r border-zinc-200 dark:border-zinc-700">
                          선택
                        </th>
                        <th className="px-5 py-3.5 font-bold border-r border-zinc-200 dark:border-zinc-700">
                          파일명
                        </th>
                        <th className="px-5 py-3.5 font-bold border-r border-zinc-200 dark:border-zinc-700">
                          코멘트
                        </th>
                        <th className="px-5 py-3.5 font-bold">등록/파기일</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                      {isLoading ? (
                        <tr>
                          <td
                            colSpan={4}
                            className="p-10 text-center text-[15px] text-zinc-500"
                          >
                            데이터를 불러오는 중입니다...
                          </td>
                        </tr>
                      ) : specList.length === 0 ? (
                        <tr>
                          <td
                            colSpan={4}
                            className="p-10 text-center text-[15px] text-zinc-500"
                          >
                            등록된 시방서가 없습니다.
                          </td>
                        </tr>
                      ) : (
                        specList.map((spec) => (
                          <tr
                            key={spec.id}
                            className="hover:bg-zinc-50 dark:hover:bg-zinc-800/50 transition-colors text-[14px]"
                          >
                            <td className="px-5 py-4 text-center border-r border-zinc-100 dark:border-zinc-800">
                              <input
                                type="checkbox"
                                checked={selectedIds.includes(spec.id)}
                                onChange={() =>
                                  setSelectedIds((prev) =>
                                    prev.includes(spec.id)
                                      ? prev.filter((i) => i !== spec.id)
                                      : [...prev, spec.id],
                                  )
                                }
                                className="w-4 h-4 rounded-sm border-zinc-300 dark:border-zinc-600 cursor-pointer accent-[#7a7a85] dark:accent-indigo-500"
                              />
                            </td>
                            <td className="px-5 py-4 font-bold text-zinc-900 dark:text-zinc-200 border-r border-zinc-100 dark:border-zinc-800">
                              <div className="flex items-center gap-2">
                                <FileText size={16} className="text-zinc-400" />
                                {spec.file_name}
                              </div>
                            </td>
                            <td className="px-5 py-4 text-zinc-600 dark:text-zinc-400 border-r border-zinc-100 dark:border-zinc-800">
                              {spec.comment}
                            </td>
                            <td className="px-5 py-4 text-[13px] text-zinc-500 dark:text-zinc-400">
                              <div className="mb-1">
                                등록:{" "}
                                {new Date(spec.created_at).toLocaleDateString()}
                              </div>
                              <div className="text-red-500 dark:text-red-400 font-bold">
                                파기:{" "}
                                {new Date(spec.expires_at).toLocaleDateString()}
                              </div>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
