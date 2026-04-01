using System;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.Windows;
using Autodesk.Windows;
using CadSllmAgent.UI;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.commands
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class AgentCommands
    {
        [CommandMethod("LOADRIBBON")]
        public void LoadRibbonManual()
        {
            try
            {
                RibbonControl ribbon = ComponentManager.Ribbon;
                if (ribbon == null)
                {
                    AcApp.DocumentManager.MdiActiveDocument.Editor.WriteMessage("\n[오류] 리본 메뉴 엔진 미준비\n");
                    return;
                }

                foreach (RibbonTab existingTab in ribbon.Tabs)
                {
                    if (existingTab.Id == "CAD_AGENT_TAB") return;
                }

                RibbonTab tab = new RibbonTab { Title = "AI Agent", Id = "CAD_AGENT_TAB" };
                ribbon.Tabs.Add(tab);

                RibbonPanelSource panelSource = new RibbonPanelSource { Title = "에이전트 선택" };
                RibbonPanel panel = new RibbonPanel { Source = panelSource };
                tab.Panels.Add(panel);

                string[] agents = { "전기", "배관", "건축", "소방", "범용QC", "자유질의" };
                string[] commands = { "AELEC ", "APIPE ", "AARCH ", "AFIRE ", "AQC ", "AFREE " };

                for (int i = 0; i < agents.Length; i++)
                {
                    RibbonButton btn = new RibbonButton
                    {
                        Text = agents[i],
                        ShowText = true,
                        CommandParameter = commands[i],
                        CommandHandler = new RibbonCommandHandler()
                    };
                    panelSource.Items.Add(btn);
                }

                //tab.IsActive = true;
                AcApp.DocumentManager.MdiActiveDocument.Editor.WriteMessage("\n[CAD-Agent] 리본 메뉴 로드 성공\n");
            }
            catch (System.Exception ex)
            {
                AcApp.DocumentManager.MdiActiveDocument.Editor.WriteMessage($"\n[리본 메뉴 오류]: {ex.Message}\n");
            }
        }

        [CommandMethod("AELEC")] public void RunElec() => AgentPalette.ShowPalette("전기");
        [CommandMethod("APIPE")] public void RunPipe() => AgentPalette.ShowPalette("배관");
        [CommandMethod("AARCH")] public void RunArch() => AgentPalette.ShowPalette("건축");
        [CommandMethod("AFIRE")] public void RunFire() => AgentPalette.ShowPalette("소방");
        [CommandMethod("AQC")] public void RunQC() => AgentPalette.ShowPalette("범용QC");
        [CommandMethod("AFREE")] public void RunFree() => AgentPalette.ShowPalette("자유질의");
    }

    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class RibbonCommandHandler : System.Windows.Input.ICommand
    {
#pragma warning disable CS0067
        public event EventHandler? CanExecuteChanged;
#pragma warning restore CS0067

        public bool CanExecute(object? parameter) => true;

        public void Execute(object? parameter)
        {
            var doc = AcApp.DocumentManager.MdiActiveDocument;
            if (doc == null || parameter == null) return;

            string commandString = "";

            if (parameter is RibbonButton ribbonBtn && ribbonBtn.CommandParameter != null)
            {
                commandString = ribbonBtn.CommandParameter.ToString() ?? "";
            }
            else if (parameter is string strParam)
            {
                commandString = strParam;
            }

            if (!string.IsNullOrEmpty(commandString))
            {
                doc.SendStringToExecute(commandString, true, false, true);
            }
        }
    }
}