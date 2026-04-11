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

                ed?.WriteMessage("\n[CAD-Agent] Python AI 서버에 연결되었습니다.\n");

                // 수신 루프 백그라운드 실행
                _ = ReceiveLoopAsync(ed);
            }
            catch (Exception ex)
            {
                ed?.WriteMessage($"\n[CAD-Agent] 서버 연결 실패 (Python 서버가 켜져 있는지 확인): {ex.Message}\n");
            }
        }

        private static async Task ReceiveLoopAsync(Autodesk.AutoCAD.EditorInput.Editor? ed)
        {
            var buffer = new byte[1024 * 8]; // 대용량 메시지 대비 버퍼

            while (_webSocket.State == WebSocketState.Open)
            {
                try
                {
                    var result = await _webSocket.ReceiveAsync(new ArraySegment<byte>(buffer), CancellationToken.None);

                    if (result.MessageType == WebSocketMessageType.Close)
                    {
                        await _webSocket.CloseAsync(WebSocketCloseStatus.NormalClosure, "Closing", CancellationToken.None);
                        ed?.WriteMessage("\n[CAD-Agent] 서버와 연결이 종료되었습니다.\n");
                        break;
                    }

                    string message = Encoding.UTF8.GetString(buffer, 0, result.Count);

                    // 수신된 메시지를 핸들러로 전달하여 캐드 명령 실행
                    SocketMessageHandler.HandleMessage(message);
                }
                catch
                {
                    break;
                }
            }
        }
    }
}