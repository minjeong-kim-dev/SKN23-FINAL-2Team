/*
 * File    : CadSllmAgent/Services/SocketClient.cs
 * Author  : 김지우
 * Date : 2026-04-12
 * Description : Python 백엔드와 WebSocket 연결 유지 및 수신 대기
 */
using System;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Autodesk.AutoCAD.ApplicationServices;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.Services
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class SocketClient
    {
        private static ClientWebSocket _webSocket = new ClientWebSocket();
        private static readonly string _wsUri = "ws://localhost:8000/ws/cad";

        public static async Task ConnectAsync()
        {
            var ed = AcApp.DocumentManager.MdiActiveDocument?.Editor;
            try
            {
                if (_webSocket.State == WebSocketState.Open) return;

                _webSocket = new ClientWebSocket();
                await _webSocket.ConnectAsync(new Uri(_wsUri), CancellationToken.None);

                CadDebugLog.Info($"WebSocket connected {_wsUri}");
                ed?.WriteMessage("\n[CAD-Agent] Python AI 서버에 연결되었습니다.\n");

                // 수신 루프 백그라운드 실행
                _ = ReceiveLoopAsync(ed);
            }
            catch (Exception ex)
            {
                CadDebugLog.Exception("SocketClient.ConnectAsync", ex);
                ed?.WriteMessage($"\n[CAD-Agent] 서버 연결 실패 (Python 서버가 켜져 있는지 확인): {ex.Message}\n");
                ed?.WriteMessage($"[CAD-Agent] 자세한 내용: CADAGENTLOG → {CadDebugLog.GetLogFilePath()}\n");
            }
        }

        private static async Task ReceiveLoopAsync(Autodesk.AutoCAD.EditorInput.Editor? ed)
        {
            var frameBuffer = new byte[1024 * 64]; // 64KB 프레임 버퍼
            var messageBuffer = new System.IO.MemoryStream();

            while (_webSocket.State == WebSocketState.Open)
            {
                try
                {
                    // 멀티 프레임 메시지를 EndOfMessage까지 누적
                    messageBuffer.SetLength(0);
                    WebSocketReceiveResult result;
                    do
                    {
                        result = await _webSocket.ReceiveAsync(
                            new ArraySegment<byte>(frameBuffer), CancellationToken.None);
                        if (result.MessageType != WebSocketMessageType.Close)
                            messageBuffer.Write(frameBuffer, 0, result.Count);
                    }
                    while (!result.EndOfMessage);

                    if (result.MessageType == WebSocketMessageType.Close)
                    {
                        await _webSocket.CloseAsync(
                            WebSocketCloseStatus.NormalClosure, "Closing", CancellationToken.None);
                        ed?.WriteMessage("\n[CAD-Agent] 서버와 연결이 종료되었습니다.\n");
                        break;
                    }

                    string message = Encoding.UTF8.GetString(messageBuffer.ToArray());
                    SocketMessageHandler.HandleMessage(message);
                }
                catch (Exception ex)
                {
                    CadDebugLog.Exception("SocketClient.ReceiveLoopAsync", ex);
                    ed?.WriteMessage($"\n[CAD-Agent] WebSocket 수신 오류: {ex.Message} (CADAGENTLOG)\n");
                    break;
                }
            }
        }
    }
}