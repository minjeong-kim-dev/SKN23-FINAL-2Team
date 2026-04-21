using System;
using System.IO;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows.Forms.Integration;
using Autodesk.AutoCAD.Windows;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.Wpf;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;
using CadSllmAgent.Services;

namespace CadSllmAgent.UI
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public static class AgentPalette
    {
        static PaletteSet? _ps      = null;
        static WebView2?   _webView = null;
        static bool        _isOn    = false;
        static string      _lastAgent = "";   // 마지막으로 열린 에이전트 ID

        // ── 공개 메서드 ───────────────────────────────────────────────

        /// <summary>
        /// 특정 에이전트로 팔레트를 연다.
        /// 이미 열려있으면 에이전트만 전환, 닫혀있으면 열면서 전환.
        /// React에 OPEN_AGENT 메시지를 전송하여 대화기록 리스트를 표시하게 한다.
        /// </summary>
        public static void ShowWithAgent(string agentId)
        {
            _lastAgent = agentId;

            if (!_isOn)
                OpenPalette();

            // React에 에이전트 전환 + 현재 DWG 파일명 전달
            string dwgName = GetCurrentDwgName();
            var payload = new
            {
                agent = agentId,
                dwg   = dwgName
            };
            string json = JsonSerializer.Serialize(new { action = "OPEN_AGENT", payload });
            PostMessage(json);

            Log($"[CAD-Agent] {agentId} 에이전트 활성화 — {dwgName}");
        }

        /// <summary>팔레트를 연다. 이미 열려있으면 무시.</summary>
        public static void Show()
        {
            if (_isOn) return;
            OpenPalette();
        }

        /// <summary>팔레트 ON/OFF 토글.</summary>
        public static void Toggle()
        {
            if (_isOn) ClosePalette();
            else
            {
                OpenPalette();
                // 마지막 에이전트가 있으면 복원
                if (!string.IsNullOrEmpty(_lastAgent))
                    ShowWithAgent(_lastAgent);
            }
        }

        // ── 내부 구현 ─────────────────────────────────────────────────

        private static void OpenPalette()
        {
            try
            {
                if (_ps == null)
                {
                    _ps = new PaletteSet(
                        "CAD-SLLM AGENT",
                        new Guid("F95D460B-B095-55D2-9CD3-2C6AD009E7F7"));

                    _ps.Style      = PaletteSetStyles.ShowAutoHideButton |
                                     PaletteSetStyles.ShowCloseButton;
                    _ps.DockEnabled = DockSides.Left | DockSides.Right;
                    _ps.Dock        = DockSides.Right;
                    _ps.Size        = new System.Drawing.Size(450, 800);
                    _ps.MinimumSize = new System.Drawing.Size(350, 600);

                    _ps.StateChanged += (s, e) =>
                    {
                        if (_ps != null && !_ps.Visible)
                            SetOff();
                    };

                    _webView = new WebView2();

                    _webView.CoreWebView2InitializationCompleted += (s, e) =>
                    {
                        if (!e.IsSuccess) return;

                        // React → C# 메시지 수신 (REACT_READY 등)
                        _webView.CoreWebView2.WebMessageReceived += (sender, args) =>
                        {
                            try
                            {
                                var raw = args.TryGetWebMessageAsString();
                                if (string.IsNullOrEmpty(raw)) return;

                                using var doc = System.Text.Json.JsonDocument.Parse(raw);
                                string action = doc.RootElement
                                    .GetProperty("action").GetString() ?? "";

                                if (action == "REACT_READY")
                                    OnReactReady();
                                else if (action == "SESSION_INFO")
                                {
                                    var p = doc.RootElement.GetProperty("payload");
                                    PluginEntry.OrgId    = p.TryGetProperty("org_id",    out var o) ? (o.GetString() ?? "") : "";
                                    PluginEntry.DeviceId = p.TryGetProperty("device_id", out var d) ? (d.GetString() ?? "") : "";
                                    Log($"[CAD-Agent] SESSION_INFO 수신 → OrgId={PluginEntry.OrgId}, DeviceId={PluginEntry.DeviceId}");
                                }
                                else if (action == "TEMP_SPEC_SELECTION")
                                {
                                    var payload = doc.RootElement.GetProperty("payload");
                                    HandleTempSpecSelectionPayload(payload);
                                }
                            }
                            catch (System.Exception ex)
                            {
                                Log($"[CAD-Agent] WebMessage 파싱 오류: {ex.Message}");
                            }
                        };

                        _webView.Source = new Uri("http://localhost:5173/");

                        // 테마 동기화. 에이전트 전환(OPEN_AGENT)은 REACT_READY 수신 후 전송.
                        _webView.NavigationCompleted += (sender, args) =>
                        {
                            if (args.IsSuccess) SyncTheme();
                        };
                    };

                    var host = new ElementHost
                    {
                        Dock  = System.Windows.Forms.DockStyle.Fill,
                        Child = _webView
                    };
                    _ps.Add("Agent UI", host);
                }

                _ps.Visible = true;
                _ps.Dock    = DockSides.Right;

                if (_webView != null && _webView.CoreWebView2 == null)
                    _ = InitWebViewAsync();

                SetOn();
            }
            catch (System.Exception ex)
            {
                Log($"[팔레트 오류]: {ex.Message}");
            }
        }

        private static void ClosePalette()
        {
            if (_ps != null) _ps.Visible = false;
            SetOff();
        }

        // ── 상태 동기화 ───────────────────────────────────────────────

        /// <summary>
        /// React 마운트 완료(REACT_READY) 수신 시 호출.
        /// 1) 노트북 고유 식별자(MACHINE_INFO)를 먼저 전송한다.
        ///    → React API 등록 창에서 machine_id를 백엔드로 함께 보내어
        ///      devices 테이블에 자동 기록할 수 있게 한다.
        /// 2) 대기 중인 에이전트가 있으면 OPEN_AGENT 메시지를 전송한다.
        /// </summary>
        public static void OnReactReady()
        {
            // ── 1) 노트북 식별 정보 전달 ─────────────────────────────────────────
            var machineJson = JsonSerializer.Serialize(new
            {
                action  = "MACHINE_INFO",
                payload = new
                {
                    machine_id = PluginEntry.MachineId,
                    hostname   = PluginEntry.Hostname,
                    os_user    = PluginEntry.OsUser,
                }
            });
            PostMessage(machineJson);

            // ── 2) 에이전트 복원 ──────────────────────────────────────────────────
            if (string.IsNullOrEmpty(_lastAgent)) return;
            string dwgName = GetCurrentDwgName();
            string agentJson = JsonSerializer.Serialize(new
            {
                action  = "OPEN_AGENT",
                payload = new { agent = _lastAgent, dwg = dwgName }
            });
            PostMessage(agentJson);
        }

        private static void SetOn()  => _isOn = true;
        private static void SetOff() => _isOn = false;

        // ── 유틸 ─────────────────────────────────────────────────────

        /// <summary>현재 활성 DWG 파일명을 반환한다.</summary>
        private static string GetCurrentDwgName()
        {
            try
            {
                var doc = AcApp.DocumentManager.MdiActiveDocument;
                if (doc != null && !string.IsNullOrEmpty(doc.Name))
                    return Path.GetFileName(doc.Name);
            }
            catch { }
            return "untitled.dwg";
        }

        private static async Task InitWebViewAsync()
        {
            try
            {
                string folder = Path.Combine(Path.GetTempPath(), "CadSllmAgent_WebView2");
                var env = await CoreWebView2Environment.CreateAsync(null, folder, null);
                await _webView!.EnsureCoreWebView2Async(env);
            }
            catch (System.Exception ex)
            {
                Log($"[WebView2 초기화 오류]: {ex.Message}");
            }
        }

        private static void SyncTheme()
        {
            try
            {
                short val   = (short)AcApp.GetSystemVariable("COLORTHEME");
                string theme = val == 0 ? "dark" : "light";
                _webView?.CoreWebView2.PostWebMessageAsJson(
                    $"{{\"action\":\"SET_THEME\",\"payload\":\"{theme}\"}}");
            }
            catch (System.Exception ex)
            {
                Log($"[테마 동기화 오류]: {ex.Message}");
            }
        }

        /// <summary>React(WebView2)에 JSON 메시지를 직접 전송한다.</summary>
        public static void PostMessage(string json)
        {
            try { _webView?.CoreWebView2?.PostWebMessageAsString(json); }
            catch (System.Exception ex) { Log($"[PostMessage 오류]: {ex.Message}"); }
        }

        /// <summary>시방서 모달 등에서 연동 메타 수신 시 DWG 폴더에 기록 후 팔레트 React에 브로드캐스트.</summary>
        public static void HandleTempSpecSelectionPayload(System.Text.Json.JsonElement payload)
        {
            try
            {
                var dwgDir = TempSpecLinkService.GetActiveDwgDirectory();
                if (!string.IsNullOrEmpty(dwgDir))
                    TempSpecLinkService.WriteLinkJson(dwgDir, payload.GetRawText());
                var msg = "{\"action\":\"TEMP_SPEC_LINK_LOADED\",\"payload\":" + payload.GetRawText() + "}";
                PostMessage(msg);
            }
            catch (System.Exception ex)
            {
                Log($"[TEMP_SPEC_SELECTION 처리 오류]: {ex.Message}");
            }
        }

        /// <summary>디스크의 link.json을 읽어 팔레트 React에 전달 (도면 전환 시).</summary>
        public static void SyncTempSpecLinkFromDisk(string? dwgDir = null)
        {
            try
            {
                dwgDir ??= TempSpecLinkService.GetActiveDwgDirectory();
                if (string.IsNullOrEmpty(dwgDir)) return;
                var json = TempSpecLinkService.ReadLinkJson(dwgDir);
                if (string.IsNullOrEmpty(json)) return;
                var trimmed = json.Trim();
                if (!trimmed.StartsWith("{")) return;
                PostMessage("{\"action\":\"TEMP_SPEC_LINK_LOADED\",\"payload\":" + trimmed + "}");
            }
            catch (System.Exception ex)
            {
                Log($"[SyncTempSpecLinkFromDisk 오류]: {ex.Message}");
            }
        }

        private static void Log(string msg) =>
            AcApp.DocumentManager.MdiActiveDocument?.Editor
                .WriteMessage($"\n{msg}\n");
    }
}
