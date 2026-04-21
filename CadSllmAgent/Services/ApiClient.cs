/*
 * File    : CadSllmAgent/Services/ApiClient.cs
 * Author  : 김지우
 * Date : 2026-04-12
 * Description : Python FastAPI 서버와 REST 통신을 담당하는 클라이언트
 */
using System;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;
using System.Collections.Generic;
using Autodesk.AutoCAD.ApplicationServices;
using CadSllmAgent.Models;
using CadSllmAgent.Extraction;
using CadSllmAgent.UI;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.Services
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class ApiClient
    {
        private static readonly HttpClient _httpClient = new HttpClient
        {
            BaseAddress = new Uri("http://localhost:8000"),
            Timeout = TimeSpan.FromMinutes(5)
        };

        private static readonly JsonSerializerOptions _jsonOptions = new JsonSerializerOptions
        {
            PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
            DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull
        };

        /// <summary>선택 변경 시 React 쪽 객체 수 실시간 반영 (빈 목록 = 전부 해제).</summary>
        public static async Task BroadcastSelectionAsync(IReadOnlyList<string> activeHandles)
        {
            try
            {
                var requestBody = new { active_object_ids = activeHandles };
                string json = JsonSerializer.Serialize(requestBody, _jsonOptions);
                var content = new StringContent(json, Encoding.UTF8, "application/json");
                using var resp = await _httpClient.PostAsync("/api/v1/cad/selection", content);
            }
            catch
            {
                /* UI 동기화 실패는 도면 작업을 막지 않음 */
            }
        }

        /// <param name="focusDrawing">선택 구간만 담은 스냅샷. 있으면 서버가 전체(<paramref name="fullDrawing"/>)와 비교·국소 검토에 사용.</param>
        public static async Task SendCadDataAsync(CadDrawingData fullDrawing, CadDrawingData? focusDrawing = null)
        {
            var ed = AcApp.DocumentManager.MdiActiveDocument?.Editor;

            try
            {
                var activeIds = CadDataExtractor.GetActiveSelectionHandles();

                var cacheSessionId = Guid.NewGuid().ToString();
                var requestBody = new
                {
                    session_id = cacheSessionId,
                    action = "CAD_DATA_EXTRACTED",
                    payload = new
                    {
                        drawing_data = fullDrawing,
                        focus_drawing_data = focusDrawing,
                        active_object_ids = activeIds,
                        org_id     = PluginEntry.OrgId,
                        device_id  = PluginEntry.DeviceId,
                        machine_id = PluginEntry.MachineId,
                    }
                };

                string json = JsonSerializer.Serialize(requestBody, _jsonOptions);
                var content = new StringContent(json, Encoding.UTF8, "application/json");

                ed?.WriteMessage($"\n[CAD-Agent] AI 서버로 도면 데이터 전송 중... (MachineId: {PluginEntry.MachineId})");

                var response = await _httpClient.PostAsync("/api/v1/cad/analyze", content);

                if (response.IsSuccessStatusCode)
                {
                    // WebSocket CAD_DATA_READY를 놓쳐도(재연결 등) Redis 키와 React cad_session 동기화
                    try
                    {
                        var bridge = new { action = "CAD_ANALYZE_COMPLETE", session_id = cacheSessionId };
                        AgentPalette.PostMessage(JsonSerializer.Serialize(bridge, _jsonOptions));
                    }
                    catch { /* noop */ }

                    if (focusDrawing != null && focusDrawing.EntityCount > 0)
                    {
                        ed?.WriteMessage(
                            $"\n[CAD-Agent] 전송 성공 (전체 {fullDrawing.EntityCount}개 + 선택 스냅샷 {focusDrawing.EntityCount}개, 핸들 {activeIds.Count}개). "
                            + "전체 맥락과 관심 구간을 함께 분석합니다.");
                    }
                    else if (activeIds.Count > 0)
                    {
                        ed?.WriteMessage(
                            $"\n[CAD-Agent] 전송 성공 (전체 도면, 선택 대상 {activeIds.Count}개). AI 분석이 시작되었습니다.");
                    }
                    else
                    {
                        ed?.WriteMessage($"\n[CAD-Agent] 전송 성공 (전체 도면). AI 분석이 시작되었습니다.");
                    }
                }
                else
                {
                    string errorDetail = await response.Content.ReadAsStringAsync();
                    ed?.WriteMessage($"\n[CAD-Agent] 전송 실패: {response.StatusCode}");
                    ed?.WriteMessage($"\n[상세 원인]: {errorDetail}");
                }
            }
            catch (Exception ex)
            {
                ed?.WriteMessage($"\n[CAD-Agent] 통신 오류: {ex.Message}");
            }
        }
    }
}