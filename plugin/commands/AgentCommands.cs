using System;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.Windows;
using Autodesk.Windows;
using CadSllmAgent.UI;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.Commands
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class AgentCommands
    {
        // 1. 핵심 UI 띄우기 (절대 실패하면 안 되는 메인 기능)
        [CommandMethod("STARTAGENT")]
        public void StartAgent()
        {
            try
            {
                AgentPalette.ShowPalette();
            }
            catch (Exception ex)
            {
                AcApp.DocumentManager.MdiActiveDocument.Editor.WriteMessage($"\n[UI 오류]: {ex.Message}\n");
            }
        }

        // 2. 리본 메뉴는 캐드가 완전히 켜진 후 수동으로 안전하게 띄우기
        [CommandMethod("LOADRIBBON")]
        public void LoadRibbonManual()
        {
            try
            {
                RibbonControl ribbon = ComponentManager.Ribbon;
                if (ribbon == null)
                {
                    AcApp.DocumentManager.MdiActiveDocument.Editor.WriteMessage("\n[오류] 아직 리본 메뉴 엔진이 준비되지 않았습니다.\n");
                    return;
                }

                // 탭 중복 생성 방지
                foreach (RibbonTab existingTab in ribbon.Tabs)
                {
                    if (existingTab.Id == "CAD_AGENT_TAB")
                    {
                        AcApp.DocumentManager.MdiActiveDocument.Editor.WriteMessage("\n[알림] 이미 AI Agent 탭이 존재합니다.\n");
                        return;
                    }
                }

                RibbonTab tab = new RibbonTab { Title = "AI Agent", Id = "CAD_AGENT_TAB" };
                ribbon.Tabs.Add(tab);

                RibbonPanelSource panelSource = new RibbonPanelSource { Title = "Copilot" };
                RibbonPanel panel = new RibbonPanel { Source = panelSource };
                tab.Panels.Add(panel);

                RibbonButton button = new RibbonButton
                {
                    Text = "에이전트 실행",
                    ShowText = true,
                    CommandParameter = "STARTAGENT ",
                    CommandHandler = new RibbonCommandHandler()
                };

                panelSource.Items.Add(button);
                tab.IsActive = true;

                AcApp.DocumentManager.MdiActiveDocument.Editor.WriteMessage("\n[CAD-Agent] 상단 리본 메뉴 로드 성공!\n");
            }
            catch (Exception ex)
            {
                AcApp.DocumentManager.MdiActiveDocument.Editor.WriteMessage($"\n[리본 메뉴 오류]: {ex.Message}\n");
            }
        }
    }

    // 리본 버튼 클릭 시 명령어 전달을 위한 핸들러
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class RibbonCommandHandler : System.Windows.Input.ICommand
    {
        public event EventHandler? CanExecuteChanged;
        public bool CanExecute(object? parameter) => true;
        public void Execute(object? parameter)
        {
            var doc = AcApp.DocumentManager.MdiActiveDocument;
            if (doc != null && parameter != null)
            {
                doc.SendStringToExecute((string)parameter, true, false, true);
            }
        }
    }
}