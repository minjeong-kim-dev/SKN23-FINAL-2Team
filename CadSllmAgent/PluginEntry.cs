using System;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.Windows;
using CadSllmAgent.commands;

namespace CadSllmAgent
{
    public class PluginEntry : IExtensionApplication
    {
        public void Initialize()
        {
            // 오토캐드가 부팅을 완전히 마치고 대기 상태(Idle)가 될 때 리본을 그리도록 예약합니다.
            Application.Idle += Application_Idle;
        }

        public void Terminate()
        {
        }

        private void Application_Idle(object sender, EventArgs e)
        {
            // 무한 반복을 막기 위해 한 번 실행되면 즉시 이벤트를 해제합니다.
            Application.Idle -= Application_Idle;
            LoadRibbonAutomatically();
        }

        private void LoadRibbonAutomatically()
        {
            try
            {
                RibbonControl ribbon = ComponentManager.Ribbon;

                if (ribbon == null)
                {
                    Application.DocumentManager.MdiActiveDocument?.Editor.WriteMessage("\n[오류] 리본 메뉴 엔진이 아직 준비되지 않았습니다.\n");
                    return;
                }

                // 탭이 이미 있는지 확인
                foreach (RibbonTab existingTab in ribbon.Tabs)
                {
                    if (existingTab.Id == "CAD_AGENT_TAB") return;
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

                Application.DocumentManager.MdiActiveDocument?.Editor.WriteMessage("\n[시스템] AI Agent 리본 메뉴가 로드되었습니다.\n");
            }
            catch (System.Exception ex)
            {
                // 실패 시 오토캐드 명령창에 에러 원인을 빨간불 켜듯 알려줍니다.
                Application.DocumentManager.MdiActiveDocument?.Editor.WriteMessage($"\n[리본 메뉴 치명적 오류]: {ex.Message}\n{ex.StackTrace}\n");
            }
        }
    }
}