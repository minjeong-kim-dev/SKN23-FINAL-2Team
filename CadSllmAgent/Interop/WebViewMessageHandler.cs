using System;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.EditorInput;

using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.Interop
{
    public class WebViewMessageHandler
    {
        private CoreWebView2? _coreWebView;

        public void Initialize(CoreWebView2 coreWebView)
        {
            _coreWebView = coreWebView;
            coreWebView.WebMessageReceived += OnWebMessageReceived;
        }

        private void OnWebMessageReceived(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            string jsonMessage = e.TryGetWebMessageAsString();
            if (string.IsNullOrEmpty(jsonMessage)) return;

            // 널 허용 타입(?) 적용 및 명시적 별칭(AcApp) 사용
            Document? doc = AcApp.DocumentManager.MdiActiveDocument;
            Editor? ed = doc?.Editor;

            try
            {
                using (JsonDocument jsonDoc = JsonDocument.Parse(jsonMessage))
                {
                    JsonElement root = jsonDoc.RootElement;
                    string action = root.GetProperty("action").GetString() ?? "";

                    if (action == "EXTRACT_DATA")
                    {
                        ed?.WriteMessage("\n[CAD-Agent] 프론트엔드로부터 데이터 추출 명령 수신 완료.\n");

                        string responsePayload = "{\"action\": \"CAD_DATA_EXTRACTED\", \"payload\": {\"count\": 5}}";
                        _coreWebView?.PostWebMessageAsString(responsePayload);
                    }
                    else if (action == "USER_CHAT")
                    {
                        string text = root.GetProperty("payload").GetProperty("text").GetString() ?? "";
                        ed?.WriteMessage($"\n[CAD-Agent] 사용자 대화 수신: {text}\n");
                    }
                }
            }
            catch (Exception ex)
            {
                ed?.WriteMessage($"\n[CAD-Agent] 메시지 파싱 오류: {ex.Message}\n");
            }
        }
    }
}