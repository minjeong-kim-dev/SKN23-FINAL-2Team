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
using Autodesk.AutoCAD.ApplicationServices;
using CadSllmAgent.Models;
using CadSllmAgent.Extraction; // ✨ 추가: CadDataExtractor 사용
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.Services
{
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

        public static async Task SendCadDataAsync(CadDrawingData data)
        {
            var ed = AcApp.DocumentManager.MdiActiveDocument?.Editor;

            try
            {
                // ✨ 1. 현재 도면에서 선택된 객체들의 Handle 추출
                var activeIds = CadDataExtractor.GetActiveSelectionHandles();

                // ✨ 2. Python 백엔드 규격에 맞게 payload 뎁스 구성
                var requestBody = new
                {
                    session_id = Guid.NewGuid().ToString(),
                    action = "CAD_DATA_EXTRACTED",
                    payload = new
                    {
                        drawing_data = data,
                        active_object_ids = activeIds,
                        org_id    = PluginEntry.OrgId,
                        device_id = PluginEntry.DeviceId,
                    }
                };

                string json = JsonSerializer.Serialize(requestBody, _jsonOptions);
                var content = new StringContent(json, Encoding.UTF8, "application/json");

                ed?.WriteMessage("\n[CAD-Agent] AI 서버로 도면 데이터 전송 중...");

                var response = await _httpClient.PostAsync("/api/v1/cad/analyze", content);

                if (response.IsSuccessStatusCode)
                {
                    ed?.WriteMessage($"\n[CAD-Agent] 전송 성공 (선택 객체: {activeIds.Count}개). AI 분석이 시작되었습니다.");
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