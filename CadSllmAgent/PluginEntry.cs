using System;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.Windows;
using CadSllmAgent.UI;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class PluginEntry : IExtensionApplication
    {
        public void Initialize()
        {
            AcApp.Idle += Application_Idle;
        }

        public void Terminate() { }

        private void Application_Idle(object? sender, EventArgs e)
        {
            AcApp.Idle -= Application_Idle;
            CreateAgentRibbon();
        }

        private void CreateAgentRibbon()
        {
            try
            {
                RibbonControl ribbon = ComponentManager.Ribbon;
                if (ribbon == null) { Log("[CAD-Agent] 리본 엔진 미준비"); return; }

                // 중복 방지
                foreach (RibbonTab t in ribbon.Tabs)
                    if (t.Id == "CAD_AGENT_TAB") return;

                // ── AI Agent 탭 ───────────────────────────────────────
                var agentTab = new RibbonTab { Title = "AI Agent", Id = "CAD_AGENT_TAB" };

                // ── 에이전트 패널 (Large 버튼 → 드롭다운 접힘 없음) ───
                var panelSrc = new RibbonPanelSource { Title = "에이전트", Id = "CAD_AGENT_PANEL" };

                var agents = new (string id, string label)[]
                {
                    ("전기",     "전기"),
                    ("배관",     "배관"),
                    ("건축",     "건축"),
                    ("소방",     "소방"),
                    ("범용QC",   "범용 QC"),
                    ("자유질의", "자유 질의"),
                };

                foreach (var (id, label) in agents)
                {
                    panelSrc.Items.Add(new RibbonButton
                    {
                        Text             = label,
                        ShowText         = true,
                        Size             = RibbonItemSize.Large,   // Large = 드롭다운 없이 직접 클릭
                        CommandHandler   = new AgentButtonHandler(),
                        CommandParameter = id,
                    });
                }

                agentTab.Panels.Add(new RibbonPanel { Source = panelSrc });
                ribbon.Tabs.Add(agentTab);
                agentTab.IsActive = true;

                Log("[CAD-Agent] AI Agent 리본 로드 완료");
            }
            catch (System.Exception ex)
            {
                Log($"[CAD-Agent] 리본 로드 오류: {ex.Message}");
            }
        }

        private static void Log(string msg) =>
            AcApp.DocumentManager.MdiActiveDocument?.Editor
                .WriteMessage($"\n{msg}\n");
    }

    /// <summary>
    /// 리본 버튼 클릭 핸들러.
    /// CommandParameter(에이전트 ID)를 읽어 AgentPalette.ShowWithAgent() 직접 호출.
    /// SendStringToExecute 없이 바로 처리 → 한 번 클릭으로 팔레트 열림.
    /// </summary>
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class AgentButtonHandler : System.Windows.Input.ICommand
    {
#pragma warning disable CS0067
        public event EventHandler? CanExecuteChanged;
#pragma warning restore CS0067

        public bool CanExecute(object? parameter) => true;

        public void Execute(object? parameter)
        {
            try
            {
                string agentId = parameter is RibbonButton btn
                    ? btn.CommandParameter?.ToString() ?? ""
                    : parameter?.ToString() ?? "";

                if (!string.IsNullOrEmpty(agentId))
                    AgentPalette.ShowWithAgent(agentId);
            }
            catch (System.Exception ex)
            {
                AcApp.DocumentManager.MdiActiveDocument?.Editor
                    .WriteMessage($"\n[CAD-Agent] 버튼 오류: {ex.Message}\n");
            }
        }
    }
}
