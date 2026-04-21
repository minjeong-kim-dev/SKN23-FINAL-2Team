/*
 * File    : CadSllmAgent/Services/SocketMessageHandler.cs
 * Author  : 김지우
 * Date : 2026-04-12
 * Description : 
 * Python 백엔드로부터 수신한 WebSocket 메시지를 파싱하여 AutoCAD 명령을 실행.
 * 기존 WebViewMessageHandler의 로직을 계승하되, 통신 채널을 WebSocket으로 전환.
 */
using System;
using System.Collections.Generic;
using System.Text.Json;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.EditorInput;
using CadSllmAgent.Review;
using CadSllmAgent.Extraction;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;
using CadSllmAgent.Models;

namespace CadSllmAgent.Services
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class SocketMessageHandler
    {
        private static List<AnnotatedEntity> _pendingEntities = new();

        // 파이썬 서버에서 메시지가 오면 호출될 함수
        public static void HandleMessage(string jsonMessage)
        {
            Document? doc = AcApp.DocumentManager.MdiActiveDocument;
            Editor? ed = doc?.Editor;

            try
            {
                using var jsonDoc = JsonDocument.Parse(jsonMessage);
                JsonElement root = jsonDoc.RootElement;
                string action = root.GetProperty("action").GetString() ?? "";

                switch (action)
                {
                    case "EXTRACT_DATA": // 백엔드에서 데이터 추출을 원격으로 요청할 경우
                        HandleExtractData(ed);
                        break;

                    case "REVIEW_RESULT": // 파이썬 AI의 검토 결과 수신
                        HandleReviewResult(root, ed);
                        break;

                    case "APPROVE_FIX": // 리액트 -> 파이썬 -> C#으로 전달된 승인 명령
                        HandleApproveFix(root, ed);
                        break;

                    case "REJECT_FIX": // 리액트 -> 파이썬 -> C#으로 전달된 거절 명령
                        HandleRejectFix(root, ed);
                        break;

                    case "ZOOM_TO_ENTITY": // 리액트에서 카드 클릭 시 해당 위치로 이동
                        HandleZoomToEntity(root, ed);
                        break;

                    default:
                        ed?.WriteMessage($"\n[CAD-Agent] 알 수 없는 액션: {action}");
                        break;
                }
            }
            catch (Exception ex)
            {
                ed?.WriteMessage($"\n[CAD-Agent] 메시지 처리 오류: {ex.Message}");
            }
        }

        private static void HandleExtractData(Editor? ed)
        {
            try
            {
                // 전체 도면은 항상 추출. 선택이 있으면 같은 요청에 선택 구간 스냅샷을 추가로 실어
                // 서버/LLM이 전체 맥락과 관심 영역을 함께 보도록 함.
                ed?.WriteMessage("\n[CAD-Agent] 도면 전체 추출 중... (선택이 있으면 해당 구간 스냅샷도 함께 전송)\n");
                var focus = CadDataExtractor.ExtractSelected();
                var full = CadDataExtractor.Extract();
                if (focus != null && focus.EntityCount > 0)
                {
                    ed?.WriteMessage($"[CAD-Agent] 선택 스냅샷: {focus.EntityCount}개 엔티티 (전체 {full.EntityCount}개와 병행 전송)\n");
                    _ = ApiClient.SendCadDataAsync(full, focus);
                }
                else
                {
                    _ = ApiClient.SendCadDataAsync(full, null);
                }
            }
            catch (Exception ex)
            {
                ed?.WriteMessage($"\n[EXT-01 오류] {ex.Message}");
            }
        }

        private static void HandleReviewResult(JsonElement root, Editor? ed)
        {
            var payload = root.GetProperty("payload");
            var result = JsonSerializer.Deserialize<ReviewResult>(payload.GetRawText());
            if (result == null) return;

            _pendingEntities = result.AnnotatedEntities;
            RevCloudDrawer.DrawAll(_pendingEntities);
            ed?.WriteMessage($"\n[CAD-Agent] AI 검토 결과 반영 완료 ({_pendingEntities.Count}건)");
        }

        // ── [ActionAgent 연동 방향 결정] ──────────────────────────────────────────
        // APPROVE_FIX 수신 시 C# DrawingPatcher가 도면을 직접 수정합니다.
        // (Python ActionAgent 경유 없이 C# 직접 수정 방식으로 확정)
        //
        // 흐름:
        //   React UI → APPROVE_FIX (WebSocket) → Python relay
        //     → CAD WebSocket → SocketMessageHandler.HandleApproveFix
        //     → DrawingPatcher.ApplyFix (handle 기반 AutoCAD entity 수정)
        //     → RevCloudDrawer.RemoveCloud (RevCloud 마크 제거)
        //
        // Python ActionAgent(call_action_agent)는 도면 수정 "명령 생성" 단계에서
        // JSON pending_fix를 구성하는 역할이며, 실제 CAD 적용은 C#이 담당합니다.
        private static void HandleApproveFix(JsonElement root, Editor? ed)
        {
            string violationId = root.GetProperty("payload").GetProperty("violation_id").GetString() ?? "";
            var targets = violationId == "ALL"
                ? _pendingEntities
                : _pendingEntities.FindAll(e => e.Violation?.Id == violationId);

            int success = 0;
            foreach (var entity in targets)
            {
                if (DrawingPatcher.ApplyFix(entity)) success++;
            }
            ed?.WriteMessage($"\n[CAD-Agent] 수정 승인 처리 완료: {success}건");
        }

        private static void HandleZoomToEntity(JsonElement root, Editor? ed)
        {
            if (ed == null) return;
            try
            {
                var bbox = root.GetProperty("payload").GetProperty("bbox");
                double x1 = bbox.GetProperty("x1").GetDouble();
                double y1 = bbox.GetProperty("y1").GetDouble();
                double x2 = bbox.GetProperty("x2").GetDouble();
                double y2 = bbox.GetProperty("y2").GetDouble();

                const double pad = 500.0;
                var view = ed.GetCurrentView();
                view.CenterPoint = new Autodesk.AutoCAD.Geometry.Point2d(
                    (x1 + x2) / 2.0, (y1 + y2) / 2.0);
                view.Height = (y2 - y1) + pad * 2;
                view.Width  = (x2 - x1) + pad * 2;
                ed.SetCurrentView(view);
            }
            catch (Exception ex)
            {
                ed.WriteMessage($"\n[CAD-Agent] ZoomToEntity 오류: {ex.Message}");
            }
        }

        private static void HandleRejectFix(JsonElement root, Editor? ed)
        {
            string violationId = root.GetProperty("payload").GetProperty("violation_id").GetString() ?? "";

            RevCloudDrawer.RemoveCloud(violationId);
            ed?.WriteMessage($"\n[CAD-Agent] 위반 {violationId} 거절 — RevCloud 제거 완료\n");
        }

    }
}