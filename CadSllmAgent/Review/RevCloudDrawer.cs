using System;
using System.Collections.Generic;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.Colors;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using CadSllmAgent.Models;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.Review
{
    /// <summary>
    /// RES-03: 위반 entity 주변에 RevCloud 폴리라인 생성 (AI_REVIEW 레이어)
    /// RES-04: RevCloud 옆에 MText 주석 자동 삽입
    /// 배관: `PipingToolNames.CallReviewAgent` 결과(위반+handle)의 시각화 단계. (PipingToolBridge.cs)
    /// </summary>
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public static class RevCloudDrawer
    {
        public const string ReviewLayer = "AI_REVIEW";
        private const string XDataApp   = "CADSLLM";

        // RES-03: 심각도별 ACI 색상
        private static readonly Dictionary<string, short> SeverityColor = new()
        {
            ["Critical"] = 1,   // 빨강
            ["Major"]    = 30,  // 주황
            ["Minor"]    = 50,  // 노랑
        };

        /// <summary>위반이 있는 entity 목록 전체에 RevCloud를 그린다.</summary>
        public static void DrawAll(List<AnnotatedEntity> entities)
        {
            Document? doc = AcApp.DocumentManager.MdiActiveDocument;
            if (doc == null)
            {
                System.Windows.Forms.MessageBox.Show(
                    "열린 도면이 없습니다. AutoCAD에서 도면을 먼저 열어주세요.",
                    "CAD-Agent", System.Windows.Forms.MessageBoxButtons.OK,
                    System.Windows.Forms.MessageBoxIcon.Warning);
                return;
            }

            try
            {
                using var lockDoc = doc.LockDocument();
                using var tr = doc.Database.TransactionManager.StartTransaction();

                EnsureLayer(doc.Database, tr);
                RegisterXDataApp(doc.Database, tr);

                int drawn = 0;
                foreach (var entity in entities)
                {
                    if (entity.Violation == null || entity.BBox == null) continue;
                    DrawCloud(tr, doc.Database, entity);
                    drawn++;
                }

                tr.Commit();
                doc.Editor.WriteMessage($"\n[RevCloud] {drawn}개 생성 완료 (AI_REVIEW 레이어)\n");
            }
            catch (System.Exception ex)
            {
                doc.Editor.WriteMessage($"\n[RevCloud 오류] {ex.Message}\n{ex.StackTrace}\n");
                System.Windows.Forms.MessageBox.Show(
                    $"RevCloud 오류:\n{ex.Message}\n\n{ex.StackTrace}",
                    "CAD-Agent Error", System.Windows.Forms.MessageBoxButtons.OK,
                    System.Windows.Forms.MessageBoxIcon.Error);
            }
        }

        /// <summary>violation_id에 해당하는 RevCloud + MText를 도면에서 제거한다 (거절 시).</summary>
        public static void RemoveCloud(string violationId)
        {
            Document doc = AcApp.DocumentManager.MdiActiveDocument;
            using var lockDoc = doc.LockDocument();
            using var tr = doc.Database.TransactionManager.StartTransaction();

            var bt  = (BlockTable)tr.GetObject(doc.Database.BlockTableId, OpenMode.ForRead);
            var btr = (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForWrite);

            var toErase = new List<ObjectId>();
            foreach (ObjectId id in btr)
            {
                var ent = tr.GetObject(id, OpenMode.ForRead) as Entity;
                if (ent == null || ent.Layer != ReviewLayer) continue;

                var xd = ent.GetXDataForApplication(XDataApp);
                if (xd == null) continue;

                foreach (TypedValue tv in xd)
                {
                    if (tv.TypeCode == (int)DxfCode.ExtendedDataAsciiString &&
                        tv.Value?.ToString() == violationId)
                    {
                        toErase.Add(id);
                        break;
                    }
                }
            }

            foreach (var id in toErase)
            {
                var ent = tr.GetObject(id, OpenMode.ForWrite) as Entity;
                ent?.Erase();
            }

            tr.Commit();
        }

        // ── 내부 헬퍼 ───────────────────────────────────────────────

        private static void DrawCloud(Transaction tr, Database db, AnnotatedEntity entity)
        {
            var bbox = entity.BBox!;
            var viol = entity.Violation!;
            short colorIdx = SeverityColor.TryGetValue(viol.Severity, out short c) ? c : (short)1;

            // 여백: bbox 크기의 5%
            double margin = Math.Max((bbox.X2 - bbox.X1 + bbox.Y2 - bbox.Y1) * 0.05, 1.0);
            double x1 = bbox.X1 - margin, y1 = bbox.Y1 - margin;
            double x2 = bbox.X2 + margin, y2 = bbox.Y2 + margin;

            var bt  = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
            var btr = (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForWrite);

            // RevCloud 폴리라인 — XData는 반드시 DB 등록 후에 설정
            var cloud = BuildCloudPolyline(x1, y1, x2, y2);
            cloud.Layer = ReviewLayer;
            cloud.Color = Autodesk.AutoCAD.Colors.Color.FromColorIndex(ColorMethod.ByAci, colorIdx);
            btr.AppendEntity(cloud);
            tr.AddNewlyCreatedDBObject(cloud, true);
            cloud.XData = MakeXData(viol.Id);   // ← DB 등록 후

            // RES-04: MText 주석 — DB 등록 후 Width를 명시적으로 재설정
            // (일부 AutoCAD 버전에서 초기화자의 Width가 등록 전에 무시되는 경우 방어)
            double cloudWidth = x2 - x1;
            double textWidth  = Math.Max(cloudWidth, 500.0);
            var mtext = BuildAnnotation(db, x1, y2 + margin, viol, colorIdx, cloudWidth);
            btr.AppendEntity(mtext);
            tr.AddNewlyCreatedDBObject(mtext, true);
            mtext.Width = textWidth;            // ← DB 등록 후 Width 재설정
            mtext.XData = MakeXData(viol.Id);  // ← DB 등록 후
        }

        /// <summary>
        /// 직사각형 bbox를 RevCloud 형태의 폴리라인으로 변환.
        /// 각 변을 arcStep 간격으로 나눠 bulge=0.5 의 볼록 호(arc) 생성.
        /// </summary>
        private static Polyline BuildCloudPolyline(double x1, double y1, double x2, double y2)
        {
            double w = x2 - x1, h = y2 - y1;
            double arcStep = Math.Max(Math.Min(w, h) / 4.0, 1.0);
            const double bulge = 0.5;

            var pts = new List<Point2d>();

            void AddSegment(double ax, double ay, double bx, double by)
            {
                double dx = bx - ax, dy = by - ay;
                double len = Math.Sqrt(dx * dx + dy * dy);
                int n = Math.Max(1, (int)(len / arcStep));
                for (int i = 0; i < n; i++)
                    pts.Add(new Point2d(ax + dx * i / n, ay + dy * i / n));
            }

            AddSegment(x1, y1, x2, y1); // bottom
            AddSegment(x2, y1, x2, y2); // right
            AddSegment(x2, y2, x1, y2); // top
            AddSegment(x1, y2, x1, y1); // left

            var pline = new Polyline();
            for (int i = 0; i < pts.Count; i++)
                pline.AddVertexAt(i, pts[i], bulge, 0, 0);
            pline.Closed = true;
            return pline;
        }

        private static MText BuildAnnotation(Database db, double x, double y,
            ViolationInfo viol, short colorIdx, double cloudWidth)
        {
            // 텍스트 높이: bbox 너비의 6% (최소 50, 최대 300)
            double textHeight = Math.Clamp(cloudWidth * 0.06, 50.0, 300.0);
            // 텍스트 박스 너비: 구름 너비에 맞춤 (최소 500)
            double textWidth  = Math.Max(cloudWidth, 500.0);
            string contents   = $"[{viol.Rule}]\\P{viol.Description}\\P→ {viol.Suggestion}";

            return new MText
            {
                Location   = new Point3d(x, y, 0),
                TextHeight = textHeight,
                Width      = textWidth,   // 이 너비 안에서 자동 줄바꿈
                Contents   = contents,
                Layer      = ReviewLayer,
                Color      = Autodesk.AutoCAD.Colors.Color.FromColorIndex(ColorMethod.ByAci, colorIdx),
            };
        }

        private static ResultBuffer MakeXData(string violationId) =>
            new(
                new TypedValue((int)DxfCode.ExtendedDataRegAppName,   XDataApp),
                new TypedValue((int)DxfCode.ExtendedDataAsciiString,  violationId)
            );

        private static void EnsureLayer(Database db, Transaction tr)
        {
            var lt = (LayerTable)tr.GetObject(db.LayerTableId, OpenMode.ForRead);
            if (lt.Has(ReviewLayer)) return;
            lt.UpgradeOpen();
            var layer = new LayerTableRecord { Name = ReviewLayer };
            lt.Add(layer);
            tr.AddNewlyCreatedDBObject(layer, true);
        }

        private static void RegisterXDataApp(Database db, Transaction tr)
        {
            var rat = (RegAppTable)tr.GetObject(db.RegAppTableId, OpenMode.ForRead);
            if (rat.Has(XDataApp)) return;
            rat.UpgradeOpen();
            var app = new RegAppTableRecord { Name = XDataApp };
            rat.Add(app);
            tr.AddNewlyCreatedDBObject(app, true);
        }
    }
}
