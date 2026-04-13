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
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.Services
{
    public class ApiClient
    {
        // 최신 .NET 관례에 따라 HttpClient는 정적/싱글톤으로 유지
        private static readonly HttpClient _httpClient = new HttpClient
        {
            BaseAddress = new Uri("http://localhost:8000"), // 파이썬 서버 주소
            Timeout = TimeSpan.FromMinutes(5) // 대용량 데이터 고려하여 타임아웃 넉넉히 설정
        };

        /// <summary>
        /// EXT-01: 추출된 도면 데이터를 Python 백엔드로 전송
        /// </summary>
        public static async Task SendCadDataAsync(CadDrawingData data)
        {
            var ed = AcApp.DocumentManager.MdiActiveDocument?.Editor;

            try
            {
                // 1. 데이터 직렬화 (JSON 변환)
                var json = JsonSerializer.Serialize(new
                {
                    action = "CAD_DATA_EXTRACTED",
                    payload = data
                });

                var content = new StringContent(json, Encoding.UTF8, "application/json");

                // 2. Python FastAPI 엔드포인트 호출
                ed?.WriteMessage("\n[CAD-Agent] AI 서버로 도면 데이터 전송 중...");

                var response = await _httpClient.PostAsync("/api/v1/cad/analyze", content);

                // 3. 응답 처리
                if (response.IsSuccessStatusCode)
                {
                    ed?.WriteMessage("\n[CAD-Agent] 전송 성공. AI 분석이 시작되었습니다.");
                }
                else
                {
                    ed?.WriteMessage($"\n[CAD-Agent] 전송 실패: {response.StatusCode}");
                }
            }
            catch (Exception ex)
            {
                ed?.WriteMessage($"\n[CAD-Agent] 통신 오류: {ex.Message}");
            }
        }
    }
}