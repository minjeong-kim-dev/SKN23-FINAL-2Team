using System;
using System.Collections.Generic;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.EditorInput;
using CadSllmAgent.Review;
using CadSllmAgent.Extraction;
using CadSllmAgent.UI;

using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.Interop
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class WebViewMessageHandler
    {
        private CoreWebView2? _coreWebView;

        // 현재 세션의 annotated_entities 보관 (APPROVE_FIX / REJECT_FIX 에서 참조)
        private List<AnnotatedEntity> _pendingEntities = new();

        // EXT-01 마지막 추출 결과 보관
        private CadDrawingData? _lastExtractedData;

        public void Initialize(CoreWebView2 coreWebView)
        {
            _coreWebView = coreWebView;
            coreWebView.WebMessageReceived += OnWebMessageReceived;
        }

        private void OnWebMessageReceived(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            string jsonMessage = e.TryGetWebMessageAsString();
            if (string.IsNullOrEmpty(jsonMessage)) return;

            Document? doc = AcApp.DocumentManager.MdiActiveDocument;
            Editor?   ed  = doc?.Editor;

            try
            {
                using var jsonDoc = JsonDocument.Parse(jsonMessage);
                JsonElement root  = jsonDoc.RootElement;
                string action     = root.GetProperty("action").GetString() ?? "";

                switch (action)
                {
                    // React 마운트 완료 신호 — 대기 중인 OPEN_AGENT 전송
                    case "REACT_READY":
                        AgentPalette.OnReactReady();
                        break;

                    case "EXTRACT_DATA":
                        HandleExtractData(ed);
                        break;

                    case "USER_CHAT":
                        HandleUserChat(root, ed);
                        break;

                    // ── 검토 결과 수신: RevCloud 일괄 생성 ──────────────
                    // React → C#: { action: "REVIEW_RESULT", payload: ReviewResult }
                    case "REVIEW_RESULT":
                        HandleReviewResult(root, ed);
                        break;

                    // ── 사용자 승인: 도면 직접 수정 후 RevCloud 제거 ────
                    // React → C#: { action: "APPROVE_FIX", payload: { violation_id: "V001" } }
                    //          또는 { action: "APPROVE_FIX", payload: { violation_id: "ALL" } }
                    case "APPROVE_FIX":
                        HandleApproveFix(root, ed);
                        break;

                    // ── 사용자 거절: RevCloud만 제거 ────────────────────
                    // React → C#: { action: "REJECT_FIX", payload: { violation_id: "V001" } }
                    case "REJECT_FIX":
                        HandleRejectFix(root, ed);
                        break;
                }
            }
            catch (Exception ex)
            {
                ed?.WriteMessage($"\n[CAD-Agent] 메시지 파싱 오류: {ex.Message}\n");
            }
        }

        // ── 액션 핸들러 ──────────────────────────────────────────────

        private void HandleExtractData(Editor? ed)
        {
            ed?.WriteMessage("\n[CAD-Agent] 도면 데이터 추출 시작 (EXT-01)\n");
            try
            {
                var data    = CadDataExtractor.Extract();
                var payload = CadDataExtractor.ToJson(data);

                // React로 전송: { action: "CAD_DATA_EXTRACTED", payload: { ...CadDrawingData } }
                string msg = $"{{\"action\":\"CAD_DATA_EXTRACTED\",\"payload\":{payload}}}";
                _coreWebView?.PostWebMessageAsString(msg);

                // 현재 세션에 보관 (REVIEW_RESULT 수신 전 참조용)
                _lastExtractedData = data;
            }
            catch (System.Exception ex)
            {
                ed?.WriteMessage($"\n[EXT-01 오류] {ex.Message}\n");
            }
        }

        private void HandleUserChat(JsonElement root, Editor? ed)
        {
            string text = root.GetProperty("payload").GetProperty("text").GetString() ?? "";
            ed?.WriteMessage($"\n[CAD-Agent] 대화 수신: {text}\n");
        }

        private void HandleReviewResult(JsonElement root, Editor? ed)
        {
            var payload = root.GetProperty("payload");
            var result  = JsonSerializer.Deserialize<ReviewResult>(payload.GetRawText());
            if (result == null) return;

            _pendingEntities = result.AnnotatedEntities;

            ed?.WriteMessage($"\n[CAD-Agent] 검토 결과 수신: {_pendingEntities.Count}건 위반\n");

            RevCloudDrawer.DrawAll(_pendingEntities);

            ed?.WriteMessage($"\n[CAD-Agent] RevCloud 생성 완료 — AI_REVIEW 레이어 확인\n");
        }

        private void HandleApproveFix(JsonElement root, Editor? ed)
        {
            string violationId = root.GetProperty("payload")
                                     .GetProperty("violation_id").GetString() ?? "";

            var targets = violationId == "ALL"
                ? _pendingEntities
                : _pendingEntities.FindAll(e => e.Violation?.Id == violationId);

            int success = 0;
            foreach (var entity in targets)
            {
                if (DrawingPatcher.ApplyFix(entity)) success++;
            }

            ed?.WriteMessage($"\n[CAD-Agent] 수정 완료: {success}/{targets.Count}건\n");

            // React에 완료 알림 → 승인 버튼 UI 제거
            string notify = violationId == "ALL"
                ? "{\"action\":\"FIX_APPLIED\",\"payload\":{\"violation_id\":\"ALL\"}}"
                : $"{{\"action\":\"FIX_APPLIED\",\"payload\":{{\"violation_id\":\"{violationId}\"}}}}";
            _coreWebView?.PostWebMessageAsString(notify);
        }

        private void HandleRejectFix(JsonElement root, Editor? ed)
        {
            string violationId = root.GetProperty("payload")
                                     .GetProperty("violation_id").GetString() ?? "";

            RevCloudDrawer.RemoveCloud(violationId);
            ed?.WriteMessage($"\n[CAD-Agent] 위반 {violationId} 거절 — RevCloud 제거\n");

            string notify = $"{{\"action\":\"FIX_APPLIED\",\"payload\":{{\"violation_id\":\"{violationId}\"}}}}";
            _coreWebView?.PostWebMessageAsString(notify);
        }
    }
}
