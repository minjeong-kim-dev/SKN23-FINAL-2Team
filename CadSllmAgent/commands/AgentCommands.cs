/*
 * File    : CadSllmAgent/commands/AgentCommands.cs
 * Author  : 김지우
 * Create  : 2026-04-06
 * Description : 
 *   AutoCAD 커맨드 정의 및 UI 호출 로직.
 *   AGENT_SPEC_MANAGE 커맨드를 통한 시방서 관리 모달 호출 추가.
 *
 * Modification History :
 *   - 2026-04-06 (김지우) : 시방서 관리 커맨드(AGENT_SPEC_MANAGE) 구현
 */

using System;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.ApplicationServices;
using CadSllmAgent.UI;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.commands
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public class AgentCommands
    {
        // ── 에이전트별 AutoCAD 커맨드 ────────────────────────────────
        // 커맨드 라인에서 직접 타이핑하거나, 상단 메뉴바 클릭 시 실행됨

        [CommandMethod("AELEC")]
        public void OpenElec() => AgentPalette.ShowWithAgent("전기");

        [CommandMethod("APIPE")]
        public void OpenPipe() => AgentPalette.ShowWithAgent("배관");

        [CommandMethod("AARCH")]
        public void OpenArch() => AgentPalette.ShowWithAgent("건축");

        [CommandMethod("AFIRE")]
        public void OpenFire() => AgentPalette.ShowWithAgent("소방");

        [CommandMethod("AFREE")]
        public void OpenFree() => AgentPalette.ShowWithAgent("자유질의");

        // ── 유틸리티 ─────────────────────────────────────────────────

        /// <summary>팔레트 토글 (열려있으면 닫고, 닫혀있으면 마지막 에이전트로 열기)</summary>
        [CommandMethod("AGENTTOGGLE")]
        public void ToggleAgent() => AgentPalette.Toggle();



        // ── 시방서 관리 (모달 창) ────────────────────────────────────

        [CommandMethod("AGENT_SPEC_MANAGE")]
        public void ManageSpec()
        {
            SpecReactWindow modalWindow = new SpecReactWindow();
            Autodesk.AutoCAD.ApplicationServices.Application.ShowModalWindow(modalWindow);
        }
    }
}