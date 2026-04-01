using System;
using System.Windows.Forms.Integration;
using Autodesk.AutoCAD.Windows;
using CadSllmAgent.Interop;
using Microsoft.Web.WebView2.Wpf;

namespace CadSllmAgent.UI
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public static class AgentPalette
    {
        static PaletteSet? ps = null;
        static WebView2? webView = null;

        public static void ShowPalette()
        {
            try
            {
                if (ps == null)
                {
                    ps = new PaletteSet("CAD-SLLM AGENT");
                    ps.Style = PaletteSetStyles.ShowPropertiesMenu | PaletteSetStyles.ShowAutoHideButton | PaletteSetStyles.ShowCloseButton;
                    ps.MinimumSize = new System.Drawing.Size(400, 600);

                    webView = new WebView2();
                    
                    // 핵심: WebView2 초기화 이벤트를 분리
                    webView.CoreWebView2InitializationCompleted += (s, e) =>
                    {
                        if (e.IsSuccess)
                        {
                            var handler = new WebViewMessageHandler();
                            handler.Initialize(webView.CoreWebView2);
                            webView.Source = new Uri("http://localhost:5173");
                        }
                    };

                    ElementHost host = new ElementHost
                    {
                        Dock = System.Windows.Forms.DockStyle.Fill,
                        Child = webView
                    };

                    ps.Add("Agent UI", host);
                }

                ps.Visible = true;

                // 비동기 초기화를 안전하게 호출
                if (webView != null && webView.CoreWebView2 == null)
                {
                    webView.EnsureCoreWebView2Async(null);
                }
            }
            catch (System.Exception ex)
            {
                Autodesk.AutoCAD.ApplicationServices.Application.DocumentManager.MdiActiveDocument.Editor.WriteMessage($"\n[팔레트 오류]: {ex.Message}\n");
            }
        }
    }
}