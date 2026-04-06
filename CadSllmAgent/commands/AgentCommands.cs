using System;
using Autodesk.AutoCAD.Runtime;
using CadSllmAgent.UI;

namespace CadSllmAgent.commands
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class AgentCommands
    {
        // ── 에이전트별 AutoCAD 커맨드 ────────────────────────────────
        // 커맨드 라인에서 직접 에이전트를 열 수 있다.

        [CommandMethod("AELEC")]
        public void OpenElec() => AgentPalette.ShowWithAgent("전기");

        [CommandMethod("APIPE")]
        public void OpenPipe() => AgentPalette.ShowWithAgent("배관");

        [CommandMethod("AARCH")]
        public void OpenArch() => AgentPalette.ShowWithAgent("건축");

        [CommandMethod("AFIRE")]
        public void OpenFire() => AgentPalette.ShowWithAgent("소방");

        [CommandMethod("AQC")]
        public void OpenQc() => AgentPalette.ShowWithAgent("범용QC");

        [CommandMethod("AFREE")]
        public void OpenFree() => AgentPalette.ShowWithAgent("자유질의");

        // ── 유틸리티 ─────────────────────────────────────────────────

        /// <summary>팔레트 토글 (열려있으면 닫고, 닫혀있으면 마지막 에이전트로 열기)</summary>
        [CommandMethod("AGENTTOGGLE")]
        public void ToggleAgent() => AgentPalette.Toggle();
    }
}
