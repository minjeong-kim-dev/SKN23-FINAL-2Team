using System;
using System.IO;
using System.Windows;
using Microsoft.Web.WebView2.Wpf;
using Microsoft.Web.WebView2.Core;

namespace CadSllmAgent.UI
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class SpecReactWindow : Window
    {
        private WebView2 _webView;

        public SpecReactWindow()
        {
            this.Title = "시방서 관리 (Specification Management)";
            this.Width = 850;
            this.Height = 650;
            this.ResizeMode = ResizeMode.NoResize;
            this.WindowStartupLocation = WindowStartupLocation.CenterScreen;
            this.Background = new System.Windows.Media.SolidColorBrush(
                System.Windows.Media.Color.FromRgb(30, 30, 36));

            _webView = new WebView2();
            this.Content = _webView;

            // ★ [핵심 해결책] 
            // 생성자에서 InitializeAsync()를 부르면 오토캐드와 충돌(까만 화면)합니다.
            // 반드시 창이 화면에 'Loaded(로드됨)' 된 이후에 웹뷰를 켜야 합니다!
            this.Loaded += SpecReactWindow_Loaded;
        }

        // 창이 화면에 나타난 직후에 실행되는 부분
        private async void SpecReactWindow_Loaded(object sender, RoutedEventArgs e)
        {
            try
            {
                string folder = Path.Combine(Path.GetTempPath(), "CadSllm_SpecModal");
                var env = await CoreWebView2Environment.CreateAsync(null, folder, null);
                await _webView.EnsureCoreWebView2Async(env);

                // ★ Source 속성 대신 확실한 Navigate 메서드 사용
                _webView.CoreWebView2.Navigate("http://localhost:5173/?view=spec");

                // 리액트에서 "CLOSE_MODAL" 신호를 보내면 C# 창 닫기
                _webView.CoreWebView2.WebMessageReceived += (s, args) =>
                {
                    if (args.TryGetWebMessageAsString() == "CLOSE_MODAL")
                    {
                        this.Close();
                    }
                };
            }
            catch (Exception ex)
            {
                // CS0104 모호성 에러 방지를 위해 System.Windows 명시
                System.Windows.MessageBox.Show(
                    $"웹 화면을 불러오지 못했습니다:\n{ex.Message}",
                    "오류",
                    System.Windows.MessageBoxButton.OK,
                    System.Windows.MessageBoxImage.Error
                );
            }
        }
    }
}