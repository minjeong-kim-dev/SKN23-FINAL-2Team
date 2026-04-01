using System;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms.Integration;
using Autodesk.AutoCAD.Windows;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.Wpf;
using CadSllmAgent.Interop;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.UI
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public static class AgentPalette
    {
        static PaletteSet? ps = null;
        static WebView2? webView = null;
        static string currentAgent = "자유질의";

        public static void ShowPalette(string agentName)
        {
            currentAgent = agentName;

            try
            {
                if (ps == null)
                {
                    ps = new PaletteSet("CAD-SLLM AGENT", new Guid("F95D460B-B095-55D2-9CD3-2C6AD009E7F7"));
                    ps.Style = PaletteSetStyles.ShowAutoHideButton | PaletteSetStyles.ShowCloseButton;
                    ps.DockEnabled = DockSides.Left | DockSides.Right;
                    ps.Dock = DockSides.Right;
                    ps.Size = new System.Drawing.Size(450, 800);
                    ps.MinimumSize = new System.Drawing.Size(350, 600);

                    webView = new WebView2();

                    webView.CoreWebView2InitializationCompleted += (s, e) =>
                    {
                        if (e.IsSuccess)
                        {
                            var handler = new WebViewMessageHandler();
                            handler.Initialize(webView.CoreWebView2);
                            LoadAgentUrl();

                            webView.NavigationCompleted += (sender, args) =>
                            {
                                if (args.IsSuccess) SyncAutoCadTheme();
                            };
                        }
                    };

                    ElementHost host = new ElementHost
                    {
                        Dock = System.Windows.Forms.DockStyle.Fill,
                        Child = webView
                    };

                    ps.Add("Agent UI", host);
                }
                else if (webView != null && webView.CoreWebView2 != null)
                {
                    string jsonMessage = $"{{\"action\": \"CHANGE_AGENT\", \"payload\": \"{currentAgent}\"}}";
                    webView.CoreWebView2.PostWebMessageAsJson(jsonMessage);
                }

                ps.Visible = true;

                if (ps.Dock != DockSides.Right)
                {
                    ps.Dock = DockSides.Right;
                }

                if (webView != null && webView.CoreWebView2 == null)
                {
                    _ = InitializeWebViewAsync();
                }
            }
            catch (Exception ex)
            {
                WriteLog($"\n[팔레트 오류]: {ex.Message}\n");
            }
        }

        private static void LoadAgentUrl()
        {
            if (webView != null && webView.CoreWebView2 != null)
            {
                string url = $"http://localhost:5173/?agent={Uri.EscapeDataString(currentAgent)}";
                webView.Source = new Uri(url);
            }
        }

        private static async Task InitializeWebViewAsync()
        {
            try
            {
                string userDataFolder = Path.Combine(Path.GetTempPath(), "CadSllmAgent_WebView2");
                var env = await CoreWebView2Environment.CreateAsync(null, userDataFolder, null);
                await webView!.EnsureCoreWebView2Async(env);
            }
            catch (Exception ex)
            {
                WriteLog($"\n[비동기 로드 오류]: {ex.Message}\n");
            }
        }

        private static void SyncAutoCadTheme()
        {
            try
            {
                short themeValue = (short)AcApp.GetSystemVariable("COLORTHEME");
                string theme = themeValue == 0 ? "dark" : "light";

                string jsonMessage = $"{{\"action\": \"SET_THEME\", \"payload\": \"{theme}\"}}";
                webView?.CoreWebView2.PostWebMessageAsJson(jsonMessage);
            }
            catch (Exception ex)
            {
                WriteLog($"\n[테마 동기화 오류]: {ex.Message}\n");
            }
        }

        private static void WriteLog(string message)
        {
            var doc = AcApp.DocumentManager.MdiActiveDocument;
            if (doc != null)
            {
                doc.Editor.WriteMessage(message);
            }
        }
    }
}