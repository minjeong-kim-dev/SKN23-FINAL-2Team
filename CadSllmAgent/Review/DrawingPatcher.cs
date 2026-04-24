/*
 * File    : CadSllmAgent/Review/DrawingPatcher.cs
 * Author  : 김다빈
 * WBS     : RES-04 (도면 직접 수정)
 * Create  : 2026-04-06
 *
 * Description :
 *   사용자가 위반 항목을 승인(Approve)하면 auto_fix 정보를 바탕으로
 *   AutoCAD 도면 entity를 직접 수정한다.
 *
 *   진입점: ApplyFix(AnnotatedEntity)
 *     1. entity.Handle → ObjectId 변환
 *     2. auto_fix.type에 따라 수정 메서드 분기
 *     3. 성공 시 RevCloudDrawer.RemoveCloud()로 구름 마크 제거
 *
 *   지원 fix type:
 *     ATTRIBUTE    — 블록 속성값 변경
 *     LAYER        — 레이어 변경
 *     TEXT_CONTENT — MText / DBText 내용 변경
 *     TEXT_HEIGHT  — 글자 크기 변경
 *     COLOR        — ACI 색상 변경
 *     LINETYPE     — 선종류 변경
 *     LINEWEIGHT   — 선두께 변경 (mm → AutoCAD LineWeight enum 근사)
 *     DELETE       — entity 삭제
 *     MOVE         — 상대 이동 (delta_x, delta_y)
 *     ROTATE       — 회전 (angle°, base_x, base_y)
 *     SCALE        — 배율 조정 (scale_x, scale_y, base_x, base_y)
 *     GEOMETRY     — 좌표 직접 수정
 *       LINE    : new_start, new_end
 *       CIRCLE  : new_center, new_radius
 *       ARC     : new_center, new_radius, new_start_angle, new_end_angle
 *       POLYLINE: new_vertices[]
 */

using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using CadSllmAgent.Models;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.Review
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public static class DrawingPatcher
    {
        /// <summary>
        /// entity의 auto_fix를 도면에 적용한다.
        /// 성공 시 true + RevCloud 제거. 핸들 미발견·fix 없으면 false.
        /// </summary>
        public static bool ApplyFix(AnnotatedEntity entity)
        {
            if (entity.Violation?.AutoFix == null) return false;

            var doc = AcApp.DocumentManager.MdiActiveDocument;
            using var lockDoc = doc.LockDocument();
            using var tr      = doc.Database.TransactionManager.StartTransaction();

            try
            {
                if (!TryGetObjectId(doc.Database, entity.Handle, out ObjectId objId))
                {
                    doc.Editor.WriteMessage($"\n[DrawingPatcher] handle {entity.Handle} 미발견\n");
                    return false;
                }

                var fix = entity.Violation.AutoFix;

                // DELETE는 ForWrite로 열어서 Erase
                if (fix.Type == "DELETE")
                {
                    var target = tr.GetObject(objId, OpenMode.ForWrite) as Entity;
                    target?.Erase();
                    tr.Commit();
                    RevCloudDrawer.RemoveCloud(entity.Violation.Id);
                    return true;
                }

                var dbObj = tr.GetObject(objId, OpenMode.ForWrite);
                bool ok   = ApplyByType(doc, tr, dbObj, fix);

                if (ok)
                {
                    tr.Commit();
                    RevCloudDrawer.RemoveCloud(entity.Violation.Id);
                }
                else
                {
                    tr.Abort();
                }

                return ok;
            }
            catch (Exception ex)
            {
                doc.Editor.WriteMessage($"\n[DrawingPatcher] 수정 오류: {ex.Message}\n");
                tr.Abort();
                return false;
            }
        }

        // ── fix type 분기 ─────────────────────────────────────────────────

        private static bool ApplyByType(Document doc, Transaction tr, DBObject dbObj, AutoFix fix)
        {
            var ft = (fix.Type ?? "").Trim().ToUpperInvariant();
            switch (ft)
            {
                case "ATTRIBUTE":
                    return ApplyAttribute(tr, dbObj, fix);

                case "LAYER":
                    if (dbObj is Entity le && fix.NewLayer != null)
                    {
                        EnsureLayerExists(doc.Database, tr, fix.NewLayer);
                        le.Layer = fix.NewLayer;
                        return true;
                    }
                    return false;

                case "TEXT_CONTENT":
                    return ApplyTextContent(dbObj, fix);

                case "TEXT_HEIGHT":
                    return ApplyTextHeight(dbObj, fix);

                case "COLOR":
                    return ApplyColor(dbObj, fix);

                case "LINETYPE":
                    return ApplyLinetype(dbObj, fix);

                case "LINEWEIGHT":
                    return ApplyLineweight(dbObj, fix);

                case "MOVE":
                    return ApplyMove(dbObj, fix);

                case "ROTATE":
                    return ApplyRotate(dbObj, fix);

                case "SCALE":
                    return ApplyScale(dbObj, fix);

                case "GEOMETRY":
                    return ApplyGeometry(dbObj, fix);

                default:
                    doc.Editor.WriteMessage($"\n[DrawingPatcher] 알 수 없는 fix type: {ft}\n");
                    return false;
            }
        }

        // ── 각 fix type 구현 ───────────────────────────────────────────────

        /// <summary>ATTRIBUTE: BlockReference 속성값 변경.</summary>
        private static bool ApplyAttribute(Transaction tr, DBObject obj, AutoFix fix)
        {
            if (obj is not BlockReference bref || fix.AttributeTag == null) return false;
            foreach (ObjectId attId in bref.AttributeCollection)
            {
                var att = (AttributeReference)tr.GetObject(attId, OpenMode.ForWrite);
                if (att.Tag.Equals(fix.AttributeTag, StringComparison.OrdinalIgnoreCase))
                {
                    att.TextString = fix.NewValue ?? "";
                    return true;
                }
            }
            return false;
        }

        /// <summary>TEXT_CONTENT: MText 내용 또는 DBText TextString 변경.</summary>
        private static bool ApplyTextContent(DBObject obj, AutoFix fix)
        {
            if (fix.NewText == null) return false;
            if      (obj is MText  mt) { mt.Contents   = fix.NewText; return true; }
            else if (obj is DBText dt) { dt.TextString  = fix.NewText; return true; }
            return false;
        }

        /// <summary>TEXT_HEIGHT: 글자 높이 변경.</summary>
        private static bool ApplyTextHeight(DBObject obj, AutoFix fix)
        {
            if (fix.NewHeight == null) return false;
            if      (obj is MText  mt) { mt.TextHeight = fix.NewHeight.Value; return true; }
            else if (obj is DBText dt) { dt.Height     = fix.NewHeight.Value; return true; }
            return false;
        }

        /// <summary>COLOR: ACI 색상 인덱스로 변경.</summary>
        private static bool ApplyColor(DBObject obj, AutoFix fix)
        {
            if (obj is not Entity ent || fix.NewColor == null) return false;
            int aci = fix.NewColor.Value;
            if (aci < 0 || aci > 257) return false;
            ent.Color = Autodesk.AutoCAD.Colors.Color.FromColorIndex(
                Autodesk.AutoCAD.Colors.ColorMethod.ByAci, (short)aci);
            return true;
        }

        /// <summary>LINETYPE: 선종류 변경. 도면에 로드되지 않은 선종류면 실패.</summary>
        private static bool ApplyLinetype(DBObject obj, AutoFix fix)
        {
            if (obj is not Entity ent || fix.NewLinetype == null) return false;
            try { ent.Linetype = fix.NewLinetype; return true; }
            catch { return false; }
        }

        /// <summary>
        /// LINEWEIGHT: mm 값을 AutoCAD LineWeight enum 근사값으로 변환 후 적용.
        /// 유효값: 0.00, 0.05, 0.09, 0.13, 0.15, 0.18, 0.20, 0.25,
        ///         0.30, 0.35, 0.40, 0.50, 0.53, 0.60, 0.70, 0.80,
        ///         0.90, 1.00, 1.06, 1.20, 1.40, 1.58, 2.00, 2.11 mm
        /// </summary>
        private static bool ApplyLineweight(DBObject obj, AutoFix fix)
        {
            if (obj is not Entity ent || fix.NewLineweight == null) return false;

            // AutoCAD LineWeight enum 값 = mm × 100 (정수)
            int[] validLW = { 0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40,
                              50, 53, 60, 70, 80, 90, 100, 106, 120, 140, 158, 200, 211 };
            int target  = (int)Math.Round(fix.NewLineweight.Value * 100);
            int nearest = validLW.OrderBy(v => Math.Abs(v - target)).First();

            ent.LineWeight = (LineWeight)nearest;
            return true;
        }

        /// <summary>MOVE: delta_x / delta_y 만큼 상대 이동. 모든 entity에 적용 가능.</summary>
        private static bool ApplyMove(DBObject obj, AutoFix fix)
        {
            if (obj is not Entity ent) return false;
            double dx = fix.DeltaX ?? 0;
            double dy = fix.DeltaY ?? 0;
            ent.TransformBy(Matrix3d.Displacement(new Vector3d(dx, dy, 0)));
            return true;
        }

        /// <summary>ROTATE: 기준점(base_x, base_y) 중심으로 angle° 회전.</summary>
        private static bool ApplyRotate(DBObject obj, AutoFix fix)
        {
            if (obj is not Entity ent || fix.Angle == null) return false;
            double rad  = fix.Angle.Value * Math.PI / 180.0;
            var    base_= new Point3d(fix.BaseX ?? 0, fix.BaseY ?? 0, 0);
            ent.TransformBy(Matrix3d.Rotation(rad, Vector3d.ZAxis, base_));
            return true;
        }

        /// <summary>
        /// SCALE: 기준점 중심으로 배율 적용.
        /// - BlockReference: ScaleFactors로 비균등 배율 지원.
        /// - 그 외 entity: Matrix3d.Scaling으로 균등 배율(scale_x 사용).
        /// </summary>
        private static bool ApplyScale(DBObject obj, AutoFix fix)
        {
            if (fix.ScaleX == null) return false;

            if (obj is BlockReference bref)
            {
                double sx = fix.ScaleX.Value;
                double sy = fix.ScaleY ?? sx;
                bref.ScaleFactors = new Scale3d(sx, sy, 1.0);
                return true;
            }

            if (obj is Entity ent)
            {
                var base_ = new Point3d(fix.BaseX ?? 0, fix.BaseY ?? 0, 0);
                ent.TransformBy(Matrix3d.Scaling(fix.ScaleX.Value, base_));
                return true;
            }

            return false;
        }

        /// <summary>
        /// GEOMETRY: entity 좌표를 직접 수정.
        ///   LINE    — StartPoint / EndPoint
        ///   CIRCLE  — Center / Radius
        ///   ARC     — Center / Radius / StartAngle / EndAngle
        ///   POLYLINE— 꼭짓점 좌표 + bulge (같은 수의 꼭짓점만 지원)
        /// </summary>
        private static bool ApplyGeometry(DBObject obj, AutoFix fix)
        {
            switch (obj)
            {
                case Line line:
                    if (fix.NewStart != null)
                        line.StartPoint = new Point3d(fix.NewStart.X, fix.NewStart.Y, 0);
                    if (fix.NewEnd != null)
                        line.EndPoint   = new Point3d(fix.NewEnd.X,   fix.NewEnd.Y,   0);
                    return fix.NewStart != null || fix.NewEnd != null;

                case Circle circle:
                    if (fix.NewCenter != null)
                        circle.Center = new Point3d(fix.NewCenter.X, fix.NewCenter.Y, 0);
                    if (fix.NewRadius != null)
                        circle.Radius = fix.NewRadius.Value;
                    return fix.NewCenter != null || fix.NewRadius != null;

                case Arc arc:
                    if (fix.NewCenter != null)
                        arc.Center = new Point3d(fix.NewCenter.X, fix.NewCenter.Y, 0);
                    if (fix.NewRadius != null)
                        arc.Radius = fix.NewRadius.Value;
                    if (fix.NewStartAngle != null)
                        arc.StartAngle = fix.NewStartAngle.Value * Math.PI / 180.0;
                    if (fix.NewEndAngle != null)
                        arc.EndAngle   = fix.NewEndAngle.Value   * Math.PI / 180.0;
                    return true;

                case Polyline pl:
                    if (fix.NewVertices == null) return false;
                    int count = Math.Min(pl.NumberOfVertices, fix.NewVertices.Count);
                    for (int i = 0; i < count; i++)
                    {
                        var v = fix.NewVertices[i];
                        pl.SetPointAt(i, new Point2d(v.X, v.Y));
                        pl.SetBulgeAt(i, v.Bulge);
                    }
                    return count > 0;

                default:
                    return false;
            }
        }

        // ── 공통 헬퍼 ─────────────────────────────────────────────────────

        /// <summary>handle 문자열(16진, 추출기와 동일) → ObjectId. 실패 시 10진 값 폴백.</summary>
        private static bool TryGetObjectId(Database db, string handleStr, out ObjectId objId)
        {
            objId = ObjectId.Null;
            if (string.IsNullOrWhiteSpace(handleStr)) return false;
            var s = handleStr.Trim();
            if (s.StartsWith("0x", StringComparison.OrdinalIgnoreCase))
                s = s[2..];
            try
            {
                long h16 = Convert.ToInt64(s, 16);
                var  h   = new Handle(h16);
                if (db.TryGetObjectId(h, out objId) && !objId.IsNull)
                    return true;
            }
            catch { /* hex 실패 */ }
            try
            {
                if (long.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out long d))
                {
                    var h2 = new Handle(d);
                    return db.TryGetObjectId(h2, out objId) && !objId.IsNull;
                }
            }
            catch { /* ignore */ }
            return false;
        }

        /// <summary>도면에 레이어가 없으면 자동 생성. LAYER fix 적용 전 반드시 호출.</summary>
        private static void EnsureLayerExists(Database db, Transaction tr, string layerName)
        {
            if (string.IsNullOrWhiteSpace(layerName)) return;
            var lt = (LayerTable)tr.GetObject(db.LayerTableId, OpenMode.ForRead);
            if (lt.Has(layerName)) return;
            lt.UpgradeOpen();
            var layer = new LayerTableRecord { Name = layerName };
            lt.Add(layer);
            tr.AddNewlyCreatedDBObject(layer, true);
        }
    }
}
