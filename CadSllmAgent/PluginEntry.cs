using System;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.Interop;
using Autodesk.AutoCAD.Interop.Common;
using CadSllmAgent.UI;
using CadSllmAgent.Services;
using CadSllmAgent.Extraction;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class PluginEntry : IExtensionApplication
    {
        /// <summary>
        /// Windows Registry의 MachineGuid — 노트북 고유 식별자.
        /// API 등록 시 백엔드에 전달되어 devices 테이블에 자동 기록됩니다.
        /// </summary>
        public static string MachineId { get; private set; } = "";
        public static string Hostname  { get; private set; } = Environment.MachineName;
        public static string OsUser    { get; private set; } = Environment.UserName;
        public static string OrgId     { get; set; } = "";
        public static string DeviceId  { get; set; } = "";

        public void Initialize()
        {
            try
            {
                MachineId = ReadMachineGuid();
                AcApp.Idle += Application_Idle;
            }
            catch { }
        }

        public void Terminate()
        {
            AcApp.DocumentManager.DocumentActivated -= OnDocumentActivated;
            SocketClient.StopAndDispose();
        }

        private static void OnDocumentActivated(object? sender, DocumentCollectionEventArgs e)
        {
            try
            {
                // 1. 도면이 바뀌었으니 React의 위반사항 UI를 비워라!
                AgentPalette.PostMessage("{\"action\":\"CLEAR_REVIEW_UI\"}");

                // 2. 새 Document에 ImpliedSelectionChanged 재등록 (문서 전환 시 이벤트 복원)
                //    기존 Document의 핸들러는 HookSelectionEvents 내부에서 자동 해제됨
                CadDataExtractor.HookSelectionEvents(forceRehook: true);

                var dir = TempSpecLinkService.GetActiveDwgDirectory();
                if (!string.IsNullOrEmpty(dir))
                    AgentPalette.SyncTempSpecLinkFromDisk(dir);
            }
            catch (System.Exception ex)
            {
                CadDebugLog.Exception("OnDocumentActivated", ex);
            }
        }

        /// <summary>
        /// HKLM\SOFTWARE\Microsoft\Cryptography\MachineGuid 에서
        /// Windows 설치 시 생성된 고유 UUID를 읽습니다.
        /// 읽기 실패 시 "MachineName-UserName" 문자열로 대체합니다.
        /// </summary>
        private static string ReadMachineGuid()
        {
            try
            {
                using var key = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(
                    @"SOFTWARE\Microsoft\Cryptography", writable: false);
                var guid = key?.GetValue("MachineGuid") as string;
                if (!string.IsNullOrWhiteSpace(guid))
                    return guid.Trim().ToLowerInvariant();
            }
            catch { }
            return $"{Environment.MachineName}-{Environment.UserName}".ToLowerInvariant();
        }

        private void Application_Idle(object? sender, EventArgs e)
        {
            try
            {
                AcApp.Idle -= Application_Idle;
                // CreateTopMenuBar();
                CadDataExtractor.HookSelectionEvents();

                try
                {
                    AgentPalette.Show();
                }
                catch (System.Exception ex)
                {
                    CadDebugLog.Exception("AgentPalette.Show", ex);
                    Log($"[CAD-Agent] 팔레트 로드 오류: {ex.Message}");
                }

                _ = SocketClient.ConnectAsync();
            }
            catch (System.Exception ex)
            {
                CadDebugLog.Exception("Application_Idle", ex);
                Log($"[CAD-Agent] 초기화 오류: {ex.Message}\n{ex.StackTrace}");
            }
        }

        private void CreateTopMenuBar()
        {
            try
            {
                // 오토캐드 상단 메뉴바 강제 활성화
                AcApp.SetSystemVariable("MENUBAR", 1);

                // CS0104 해결: 명시적 캐스팅 및 var 키워드 사용으로 모호성 제거
                var acadApp = AcApp.AcadApplication as Autodesk.AutoCAD.Interop.AcadApplication;
                if (acadApp == null)
                {
                    Log("[CAD-Agent] AcadApplication이 null입니다");
                    return;
                }

                var menuGroup = acadApp.MenuGroups.Item(0);
                if (menuGroup == null)
                {
                    Log("[CAD-Agent] MenuGroup이 null입니다");
                    return;
                }

                var popMenus = menuGroup.Menus;
                if (popMenus == null)
                {
                    Log("[CAD-Agent] Menus가 null입니다");
                    return;
                }

                // 중복 생성 방지를 위한 기존 메뉴 삭제
                try
                {
                    var existingMenu = popMenus.Item("Agent");
                    existingMenu.RemoveFromMenuBar();
                }
                catch { }

                // 상단 '도움말' 옆에 들어갈 'Agent' 메뉴 탭 생성
                var agentMenu = popMenus.Add("Agent");

                // 드롭다운 하위 항목 추가
                agentMenu.AddMenuItem(agentMenu.Count, "전기 에이전트", "AELEC ");
                agentMenu.AddMenuItem(agentMenu.Count, "배관 에이전트", "APIPE ");
                agentMenu.AddMenuItem(agentMenu.Count, "건축 에이전트", "AARCH ");
                agentMenu.AddMenuItem(agentMenu.Count, "소방 에이전트", "AFIRE ");
                

                // 구분선 삽입
                agentMenu.AddSeparator(agentMenu.Count);

                // 시방서 모달 항목 추가
                agentMenu.AddMenuItem(agentMenu.Count, "시방서 관리...", "AGENT_SPEC_MANAGE ");
                agentMenu.AddMenuItem(agentMenu.Count, "API키 관리...", "AGENT_KEY_MANAGE ");
                agentMenu.AddMenuItem(agentMenu.Count, "디버그 로그 (명령창)…", "CADAGENTLOG ");
                agentMenu.AddMenuItem(agentMenu.Count, "디버그 로그 (메모장)", "CADAGENTLOGOPEN ");

                // 상단 메뉴바 맨 끝에 삽입
                agentMenu.InsertInMenuBar(acadApp.MenuBar.Count);

                Log("[CAD-Agent] 상단 메뉴바 로드 완료");
            }
            catch (System.Exception ex)
            {
                CadDebugLog.Exception("CreateTopMenuBar", ex);
                Log($"[CAD-Agent] 메뉴 로드 오류: {ex.Message}");
            }
        }

        private static void Log(string msg) =>
            AcApp.DocumentManager.MdiActiveDocument?.Editor.WriteMessage($"\n{msg}\n");
    }
}