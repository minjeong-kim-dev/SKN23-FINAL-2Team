using System;
using System.Collections.Generic;
using System.Text;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.Colors;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using CadSllmAgent.Models;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.Review
{
    /// <summary>
    /// RES-03: 위반 entity 주변에 RevCloud 폴리라인 + 번호 마커 생성 (AI_REVIEW 레이어)
    /// RES-04: 도면 하단에 통합 요약 테이블(MText) 1개로 모든 위반 내용 정리
    ///
    /// 변경 내역:
    ///   - 기존: 각 구름마크마다 [규칙]\n설명\n→제안 텍스트 삽입 → 도면에 텍스트 산재
    ///   - 변경: 구름마크에는 "#N" 번호만 표시, 하단 한 곳에 전체 리스트 요약 MText 생성
    /// </summary>
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public static class RevCloudDrawer
    {
        public const string ReviewLayer = "AI_REVIEW";
        private const string XDataApp = "CADSLLM";
        private const string SummaryId = "__SUMMARY__";

        private static readonly Dictionary<string, short> SeverityColor = new()
        {
            ["Critical"] = 1,   // 빨강
            ["Major"] = 30,  // 주황
            ["Minor"] = 50,  // 노랑
        };

        /// <summary>위반 entity 목록 전체에 RevCloud + 번호 마커를 그리고, 하단에 통합 요약 테이블을 생성한다.</summary>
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

                // 핸들로 실시간 bbox 갱신
                var valid = new List<AnnotatedEntity>();
                foreach (var entity in entities)
                {
                    if (entity.Violation == null) continue;

                    if (!string.IsNullOrEmpty(entity.Handle))
                    {
                        try
                        {
                            long handleVal = Convert.ToInt64(entity.Handle, 16);
                            var objId = doc.Database.GetObjectId(false, new Handle(handleVal), 0);
                            if (objId != ObjectId.Null)
                            {
                                var ent = tr.GetObject(objId, OpenMode.ForRead) as Entity;
                                if (ent != null)
                                {
                                    var ext = ent.GeometricExtents;
                                    entity.BBox = new BoundingBox
                                    {
                                        X1 = ext.MinPoint.X,
                                        Y1 = ext.MinPoint.Y,
                                        X2 = ext.MaxPoint.X,
                                        Y2 = ext.MaxPoint.Y,
                                    };
                                    // Layer가 비어 있으면 실제 레이어로 보완
                                    if (string.IsNullOrEmpty(entity.Layer))
                                        entity.Layer = ent.Layer;
                                }
                            }
                        }
                        catch { }
                    }

                    if (entity.BBox == null) continue;
                    valid.Add(entity);
                }

                // 겹침 클러스터링 (대각 stagger)
                int n = valid.Count;
                var stackIndex = new int[n];
                if (n > 0)
                {
                    var uf = new IntUnionFind(n);
                    for (int i = 0; i < n; i++)
                        for (int j = i + 1; j < n; j++)
                            if (BboxesOverlap(valid[i].BBox!, valid[j].BBox!))
                                uf.Union(i, j);

                    var buckets = new Dictionary<int, List<int>>();
                    for (int i = 0; i < n; i++)
                    {
                        int r = uf.Find(i);
                        if (!buckets.TryGetValue(r, out var list)) { list = new List<int>(); buckets[r] = list; }
                        list.Add(i);
                    }
                    foreach (var kv in buckets)
                    {
                        kv.Value.Sort();
                        for (int k = 0; k < kv.Value.Count; k++)
                            stackIndex[kv.Value[k]] = k;
                    }
                }

                // 각 위반에 구름마크 + 번호 마커
                for (int i = 0; i < n; i++)
                    DrawCloud(tr, doc.Database, valid[i], stackIndex[i], i + 1);

                // 하단 통합 요약 테이블
                DrawSummaryTable(tr, doc.Database, valid);

                tr.Commit();
                doc.Editor.WriteMessage($"\n[RevCloud] {n}개 구름마크 + 요약 테이블 생성 완료 (AI_REVIEW 레이어)\n");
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

        /// <summary>violation_id에 해당하는 RevCloud + 번호 MText를 도면에서 제거한다 (거절 시).</summary>
        public static void RemoveCloud(string violationId)
        {
            Document doc = AcApp.DocumentManager.MdiActiveDocument;
            using var lockDoc = doc.LockDocument();
            using var tr = doc.Database.TransactionManager.StartTransaction();

            var bt = (BlockTable)tr.GetObject(doc.Database.BlockTableId, OpenMode.ForRead);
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
                (tr.GetObject(id, OpenMode.ForWrite) as Entity)?.Erase();

            tr.Commit();
        }

        /// <summary>AI_REVIEW 레이어의 CADSLLM XData가 있는 모든 객체(구름마크·번호·요약 포함)를 제거.</summary>
        public static void RemoveAllCadSllmReviewMarks()
        {
            Document? doc = AcApp.DocumentManager.MdiActiveDocument;
            if (doc == null) return;
            try
            {
                using var lockDoc = doc.LockDocument();
                using var tr = doc.Database.TransactionManager.StartTransaction();
                var bt = (BlockTable)tr.GetObject(doc.Database.BlockTableId, OpenMode.ForRead);
                var btr = (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForWrite);

                var toErase = new List<ObjectId>();
                foreach (ObjectId id in btr)
                {
                    var ent = tr.GetObject(id, OpenMode.ForRead) as Entity;
                    if (ent == null || ent.Layer != ReviewLayer) continue;
                    if (ent.GetXDataForApplication(XDataApp) == null) continue;
                    toErase.Add(id);
                }
                foreach (var oid in toErase)
                    (tr.GetObject(oid, OpenMode.ForWrite) as Entity)?.Erase();

                tr.Commit();
                doc.Editor.WriteMessage($"\n[RevCloud] 검토 마크 {toErase.Count}개 제거 (UI 리셋)\n");
            }
            catch (System.Exception ex)
            {
                doc.Editor.WriteMessage($"\n[RevCloud] RemoveAll: {ex.Message}\n");
            }
        }

        // ── 내부 헬퍼 ────────────────────────────────────────────────────

        private static bool BboxesOverlap(BoundingBox a, BoundingBox b) =>
            a.X1 < b.X2 && a.X2 > b.X1 && a.Y1 < b.Y2 && a.Y2 > b.Y1;

        /// <summary>개별 구름마크 + 번호 마커(#N) 그리기.</summary>
        private static void DrawCloud(Transaction tr, Database db, AnnotatedEntity entity, int stackIndex, int number)
        {
            var bbox = entity.BBox!;
            var viol = entity.Violation!;
            short colorIdx = SeverityColor.TryGetValue(viol.Severity, out short c) ? c : (short)1;

            double margin = Math.Max((bbox.X2 - bbox.X1 + bbox.Y2 - bbox.Y1) * 0.05, 1.0);
            const double step = 52.0;
            double ox = stackIndex * step * 0.72, oy = stackIndex * step * 0.72;
            double x1 = bbox.X1 - margin + ox, y1 = bbox.Y1 - margin + oy;
            double x2 = bbox.X2 + margin + ox, y2 = bbox.Y2 + margin + oy;

            var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
            var btr = (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForWrite);

            // RevCloud 폴리라인
            var cloud = BuildCloudPolyline(x1, y1, x2, y2);
            cloud.Layer = ReviewLayer;
            cloud.Color = Autodesk.AutoCAD.Colors.Color.FromColorIndex(ColorMethod.ByAci, colorIdx);
            btr.AppendEntity(cloud);
            tr.AddNewlyCreatedDBObject(cloud, true);
            cloud.XData = MakeXData(viol.Id);

            double w = x2 - x1, h = y2 - y1;

            // 번호 마커: 구름 상단 좌측에 "#N" 만 표시
            var marker = BuildNumberMarker(db, x1, y2, number, colorIdx, w, h);
            btr.AppendEntity(marker);
            tr.AddNewlyCreatedDBObject(marker, true);
            marker.XData = MakeXData(viol.Id);
        }

        /// <summary>
        /// 모든 위반 항목을 도면 하단 한 곳에 정리해서 표시하는 통합 요약 MText.
        /// 구름마크마다 텍스트가 산재하는 문제를 해결한다.
        /// </summary>
        private static void DrawSummaryTable(Transaction tr, Database db, List<AnnotatedEntity> entities)
        {
            if (entities.Count == 0) return;

            // 전체 위반 영역의 바운딩 박스 계산
            double minX = double.MaxValue, minY = double.MaxValue;
            double maxX = double.MinValue, maxY = double.MinValue;
            foreach (var e in entities)
            {
                if (e.BBox == null) continue;
                minX = Math.Min(minX, e.BBox.X1);
                minY = Math.Min(minY, e.BBox.Y1);
                maxX = Math.Max(maxX, e.BBox.X2);
                maxY = Math.Max(maxY, e.BBox.Y2);
            }
            if (minX == double.MaxValue) return;

            double drawingW = maxX - minX;
            double drawingH = maxY - minY;
            double baseSize = Math.Max(drawingW, drawingH);

            // 텍스트 높이·폭을 도면 크기에 비례하여 결정
            double textH = Math.Clamp(baseSize * 0.018, 4.0, 80.0);
            double tableW = Math.Clamp(drawingW * 0.9, 200.0, 3000.0);

            // 요약 테이블 위치: 도면 전체 bbox 하단 + 여백
            double tableX = minX;
            double tableY = minY - textH * 4.0;

            // ── MText 내용 구성 (AutoCAD MText 서식) ──────────────────
            var sb = new StringBuilder();

            // 헤더
            sb.Append($"{{\\H1.5x;\\W1.0;KEC-SLM  AI 검토 결과  —  {entities.Count}건}}\\P\\P");

            for (int i = 0; i < entities.Count; i++)
            {
                var e = entities[i];
                var v = e.Violation!;

                string sev = v.Severity switch
                {
                    "Critical" => "◆ Critical",
                    "Major" => "▲ Major",
                    _ => "● Minor",
                };
                string handle = string.IsNullOrEmpty(e.Handle) ? "?" : e.Handle;
                string layer = string.IsNullOrEmpty(e.Layer) ? "?" : e.Layer;

                // #N 행
                sb.Append($"{{\\H1.15x;#{i + 1}  {sev}}}  ");
                sb.Append($"{{\\H0.9x;H:{handle}  /  L:{layer}}}\\P");

                // 규칙명
                string rule = TruncateForCloud(v.Rule, 70);
                if (!string.IsNullOrEmpty(rule))
                    sb.Append($"  {{\\H0.9x;[{rule}]}}\\P");

                // 설명
                string desc = TruncateForCloud(v.Description, 100);
                if (!string.IsNullOrEmpty(desc))
                    sb.Append($"  {{\\H0.9x;{desc}}}\\P");

                // 권고
                string sugg = TruncateForCloud(v.Suggestion, 100);
                if (!string.IsNullOrEmpty(sugg))
                    sb.Append($"  {{\\H0.9x;→ {sugg}}}\\P");

                sb.Append("\\P");  // 항목 간 빈 줄
            }

            var bt = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
            var btr = (BlockTableRecord)tr.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForWrite);

            var mtext = new MText
            {
                Location = new Point3d(tableX, tableY, 0),
                TextHeight = textH,
                Width = tableW,
                Contents = sb.ToString(),
                Layer = ReviewLayer,
                Color = Autodesk.AutoCAD.Colors.Color.FromColorIndex(ColorMethod.ByAci, 7),  // 흰색
                Attachment = AttachmentPoint.TopLeft,
            };
            btr.AppendEntity(mtext);
            tr.AddNewlyCreatedDBObject(mtext, true);
            mtext.XData = MakeXData(SummaryId);  // RemoveAll 시 함께 삭제됨
        }

        // ── 구름 폴리라인 ──────────────────────────────────────────────

        private static Polyline BuildCloudPolyline(double x1, double y1, double x2, double y2)
        {
            double w = x2 - x1, h = y2 - y1;
            double arcStep = Math.Max(Math.Min(w, h) / 4.0, 1.0);
            const double bulge = 0.5;

            var pts = new List<Point2d>();
            void AddSeg(double ax, double ay, double bx, double by)
            {
                double dx = bx - ax, dy = by - ay;
                double len = Math.Sqrt(dx * dx + dy * dy);
                int n = Math.Max(1, (int)(len / arcStep));
                for (int i = 0; i < n; i++)
                    pts.Add(new Point2d(ax + dx * i / n, ay + dy * i / n));
            }
            AddSeg(x1, y1, x2, y1);
            AddSeg(x2, y1, x2, y2);
            AddSeg(x2, y2, x1, y2);
            AddSeg(x1, y2, x1, y1);

            var pline = new Polyline();
            for (int i = 0; i < pts.Count; i++)
                pline.AddVertexAt(i, pts[i], bulge, 0, 0);
            pline.Closed = true;
            pline.ConstantWidth = Math.Clamp(Math.Min(w, h) * 0.005, 2.0, 15.0);
            return pline;
        }

        /// <summary>구름 상단 좌측에 "#N" 번호만 표시하는 간단한 MText.</summary>
        private static MText BuildNumberMarker(Database db, double x, double y,
            int number, short colorIdx, double cloudW, double cloudH)
        {
            double textH = Math.Clamp(Math.Min(cloudW, cloudH) * 0.18, 3.0, 60.0);
            return new MText
            {
                Location = new Point3d(x, y + textH * 0.3, 0),
                TextHeight = textH,
                Width = cloudW,
                Contents = $"#{number}",
                Layer = ReviewLayer,
                Color = Autodesk.AutoCAD.Colors.Color.FromColorIndex(ColorMethod.ByAci, colorIdx),
                Attachment = AttachmentPoint.BottomLeft,
            };
        }

        private static string TruncateForCloud(string? s, int maxLen)
        {
            if (string.IsNullOrEmpty(s)) return "";
            var t = s.Replace("\r", " ").Replace("\n", " ").Trim();
            return t.Length <= maxLen ? t : t.Substring(0, maxLen) + "…";
        }

        private static ResultBuffer MakeXData(string id) =>
            new(
                new TypedValue((int)DxfCode.ExtendedDataRegAppName, XDataApp),
                new TypedValue((int)DxfCode.ExtendedDataAsciiString, id)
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

        private sealed class IntUnionFind
        {
            private readonly int[] _p;
            public IntUnionFind(int n) { _p = new int[n]; for (int i = 0; i < n; i++) _p[i] = i; }
            public int Find(int i) { if (_p[i] != i) _p[i] = Find(_p[i]); return _p[i]; }
            public void Union(int a, int b)
            {
                a = Find(a); b = Find(b);
                if (a != b) { if (a < b) _p[b] = a; else _p[a] = b; }
            }
        }
    }
}