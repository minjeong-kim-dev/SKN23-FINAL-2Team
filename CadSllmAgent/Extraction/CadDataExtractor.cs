/*
 * File    : CadSllmAgent/Extraction/CadDataExtractor.cs
 * Author  : 김다빈
 * WBS     : EXT-01 (도면 데이터 추출), EXE-02 (검토 범위 선택)
 * Create  : 2026-04-06
 *
 * Description :
 *   AutoCAD Model Space에서 entity를 읽어 CadDrawingData(JSON)로 변환한다.
 *
 *   [EXT-01] 추출 항목:
 *     공통     — handle, type, layer, bbox, color, linetype, lineweight
 *     LINE     — start, end, length, angle
 *     CIRCLE   — center, radius, diameter
 *     ARC      — center, radius, start_angle, end_angle, arc_length
 *     POLYLINE — vertices[], is_closed, perimeter, area, constant_width
 *     SPLINE   — fit_points[], is_closed
 *     ELLIPSE  — center, major_axis, minor_ratio, start_angle, end_angle
 *     BLOCK    — block_name, attributes, insert_point, rotation, scale_x, scale_y, scale_z
 *     MTEXT    — text, insert_point, text_height, text_width, rotation, attachment_point
 *     TEXT     — text, insert_point, text_height, rotation
 *     DIMENSION— measurement, dim_type, dim_text, dim_style,
 *                xline1_point, xline2_point, dim_line_point, text_position
 *     HATCH    — pattern_name, pattern_scale, pattern_angle, hatch_area, boundary_count
 *     SOLID    — corner1~4
 *     MLEADER  — text, text_height, start(화살표끝), end(텍스트연결점)
 *
 *   [EXE-02] 검토 범위 — OFF/FREEZE 레이어 제외:
 *     레이어명 표준이 없어 이름 기반 분류 불가.
 *     사용자가 AutoCAD에서 불필요한 레이어를 끄면 자동으로 제외됨.
 *     도메인 관련성 판단(전기/배관/건축 등)은 LLM이 내용을 보고 결정한다.
 *
 *   [C# 필터링 3단계] LLM 토큰 절감:
 *     1 — OFF/FREEZE 레이어 제거       (EXE-02)
 *     2 — bbox 면적 < MinBBoxArea 제거 (점·마킹 노이즈)
 *     3 — MaxEntityCount 초과 시       bbox 면적 큰 순으로 자름
 *
 *   handle: DWG 내 고유 16진수 ID. Python이 돌려주면 C#이 객체를 찾아 수정.
 *   bbox  : 도면 좌표 기준 최소/최대 x,y. RevCloud 위치 계산에 사용.
 *
 * Modification History :
 *   - 2026-04-15 (김다빈) : elapsed_ms 제거 (LLM 노이즈), drawing_unit 추출 추가 (SFT 거리 판단용)
 */

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Text.Json;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using CadSllmAgent.Models;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.Extraction
{
    /// <summary>
    /// EXT-01 + EXE-02: 현재 열린 도면에서 entity를 추출하여 CadDrawingData 를 반환한다.
    /// OFF/FREEZE 레이어 제외, 최소 면적 필터, 최대 수량 캡 적용.
    /// </summary>
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public static class CadDataExtractor
    {
        // ── 필터 상수 ──────────────────────────────────────────────────────
        /// <summary>bbox 면적이 이 값 미만이면 노이즈로 간주해 제거. (도면 좌표 단위²)</summary>
        private const double MinBBoxArea = 0.01;

        /// <summary>필터 후 entity 수가 이를 넘으면 bbox 면적 큰 순으로 자른다.</summary>
        private const int MaxEntityCount = 1500;

        // ── 지원 타입 ──────────────────────────────────────────────────────
        private static readonly HashSet<string> SupportedTypes = new(StringComparer.OrdinalIgnoreCase)
        {
            "LINE", "ARC", "CIRCLE", "POLYLINE", "LWPOLYLINE",
            "INSERT", "MTEXT", "TEXT", "DIMENSION",
            "SPLINE", "ELLIPSE", "SOLID", "HATCH", "MLEADER"
        };

        // ──────────────────────────────────────────────────────────────────

        /// <summary>현재 활성 도면에서 entity를 추출해 CadDrawingData를 반환한다.</summary>
        public static CadDrawingData Extract()
        {
            var sw  = Stopwatch.StartNew();
            var doc = AcApp.DocumentManager.MdiActiveDocument;
            var db  = doc.Database;
            var ed  = doc.Editor;

            var result = new CadDrawingData
            {
                DrawingUnit = GetDrawingUnit(db)
            };

            using var tr = db.TransactionManager.StartTransaction();

            // ── 레이어 상태 수집 (EXE-02) ────────────────────────────────
            var layerTable = (LayerTable)tr.GetObject(db.LayerTableId, OpenMode.ForRead);
            var layerState = new Dictionary<string, bool[]>(); // [0]=isOff, [1]=isFrozen

            foreach (ObjectId layerId in layerTable)
            {
                var lr = (LayerTableRecord)tr.GetObject(layerId, OpenMode.ForRead);
                layerState[lr.Name] = new[] { lr.IsOff, lr.IsFrozen };
            }

            // ── Model Space entity 순회 ───────────────────────────────────
            var bt  = (BlockTable)tr.GetObject(db.BlockTableId, OpenMode.ForRead);
            var btr = (BlockTableRecord)tr.GetObject(
                          bt[BlockTableRecord.ModelSpace], OpenMode.ForRead);

            var layerCountMap = new Dictionary<string, int>();
            var rawEntities   = new List<(CadEntity ent, double area)>();

            int skippedLayer = 0, skippedArea = 0;

            foreach (ObjectId id in btr)
            {
                var ent = tr.GetObject(id, OpenMode.ForRead) as Entity;
                if (ent == null) continue;

                // [필터 1] EXE-02: OFF / FREEZE 레이어
                if (layerState.TryGetValue(ent.Layer, out var ls) && (ls[0] || ls[1]))
                { skippedLayer++; continue; }

                var cadEnt = BuildCadEntity(tr, ent);
                if (cadEnt == null) continue;

                // [필터 2] 최소 bbox 면적
                double area = 0;
                if (cadEnt.BBox != null)
                {
                    area = (cadEnt.BBox.X2 - cadEnt.BBox.X1) * (cadEnt.BBox.Y2 - cadEnt.BBox.Y1);
                    if (area < MinBBoxArea) { skippedArea++; continue; }
                }

                rawEntities.Add((cadEnt, area));
                layerCountMap.TryGetValue(ent.Layer, out int cnt);
                layerCountMap[ent.Layer] = cnt + 1;
            }

            // [필터 3] 최대 수량 캡 — bbox 면적 큰 순
            IEnumerable<CadEntity> finalEntities = rawEntities.Count <= MaxEntityCount
                ? rawEntities.Select(t => t.ent)
                : rawEntities.OrderByDescending(t => t.area).Take(MaxEntityCount).Select(t => t.ent);

            foreach (var e in finalEntities) result.Entities.Add(e);
            int skippedCap = Math.Max(0, rawEntities.Count - result.Entities.Count);

            // ── 레이어 요약 (EXT-01 + EXT-02) ───────────────────────────
            foreach (ObjectId layerId in layerTable)
            {
                var lr = (LayerTableRecord)tr.GetObject(layerId, OpenMode.ForRead);
                if (!layerCountMap.TryGetValue(lr.Name, out int count)) count = 0;

                // EXT-02: 색상 문자열 변환
                string colorStr = lr.Color.ColorMethod switch
                {
                    Autodesk.AutoCAD.Colors.ColorMethod.ByLayer => "BYLAYER",
                    Autodesk.AutoCAD.Colors.ColorMethod.ByBlock => "BYBLOCK",
                    _                                           => lr.Color.ColorIndex.ToString()
                };

                // EXT-02: 선가중치 문자열 변환
                string lwStr = lr.LineWeight switch
                {
                    LineWeight.ByLayer => "BYLAYER",
                    LineWeight.ByBlock => "BYBLOCK",
                    _                  => (int)lr.LineWeight < 0 ? "DEFAULT" : $"{(int)lr.LineWeight / 100.0:F2}mm"
                };

                // EXT-02: 선종류 이름 조회
                string? linetypeName = null;
                try
                {
                    if (lr.LinetypeObjectId != ObjectId.Null)
                    {
                        var ltRec = tr.GetObject(lr.LinetypeObjectId, OpenMode.ForRead) as LinetypeTableRecord;
                        linetypeName = ltRec?.Name;
                    }
                }
                catch { }

                result.Layers.Add(new CadLayer
                {
                    Name        = lr.Name,
                    EntityCount = count,
                    IsOn        = !lr.IsOff && !lr.IsFrozen,
                    IsLocked    = lr.IsLocked,
                    Color       = colorStr,
                    Linetype    = linetypeName,
                    Lineweight  = lwStr,
                    IsPlottable = lr.IsPlottable,
                });
            }

            tr.Commit();
            sw.Stop();

            result.EntityCount = result.Entities.Count;
            result.LayerCount  = result.Layers.Count;

            ed.WriteMessage(
                $"\n[EXT-01] 추출 완료: {result.EntityCount}개 entity, " +
                $"{result.LayerCount}개 레이어, {result.DrawingUnit}, {sw.ElapsedMilliseconds}ms\n" +
                $"  제거: 레이어OFF={skippedLayer}, 면적미달={skippedArea}, 수량캡={skippedCap}\n");

            return result;
        }

        /// <summary>CadDrawingData를 JSON 문자열로 직렬화한다.</summary>
        public static string ToJson(CadDrawingData data) =>
            JsonSerializer.Serialize(data, new JsonSerializerOptions
            {
                WriteIndented          = false,
                DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull
            });

        // ── entity 변환 (EXT-01 핵심) ────────────────────────────────────

        /// <summary>AutoCAD Entity → CadEntity 변환. 지원하지 않는 타입이면 null 반환.</summary>
        private static CadEntity? BuildCadEntity(Transaction tr, Entity ent)
        {
            string typeName = GetTypeName(ent);
            if (!SupportedTypes.Contains(typeName)) return null;

            var bbox = GetBBox(ent);
            if (bbox == null) return null;

            var cadEnt = new CadEntity
            {
                Handle     = ent.Handle.ToString(),
                Type       = typeName,
                Layer      = ent.Layer,
                BBox       = bbox,
                Color      = GetColorString(ent),
                Linetype   = ent.Linetype,
                Lineweight = GetLineweightString(ent),
            };

            // 타입별 기하 정보 추가
            switch (ent)
            {
                case Line line:
                    FillLine(cadEnt, line);
                    break;

                case Circle circle:
                    FillCircle(cadEnt, circle);
                    break;

                case Arc arc:
                    FillArc(cadEnt, arc);
                    break;

                case Polyline pl:
                    FillPolyline(cadEnt, pl);
                    break;

                case Spline spline:
                    FillSpline(cadEnt, spline);
                    break;

                case Ellipse ellipse:
                    FillEllipse(cadEnt, ellipse);
                    break;

                case BlockReference bref:
                    cadEnt.Type = "BLOCK";
                    FillBlock(tr, cadEnt, bref);
                    break;

                case MText mt:
                    cadEnt.Type = "MTEXT";
                    FillMText(cadEnt, mt);
                    break;

                case DBText dt:
                    cadEnt.Type = "TEXT";
                    FillText(cadEnt, dt);
                    break;

                case Dimension dim:
                    cadEnt.Type = "DIMENSION";
                    FillDimension(cadEnt, dim);
                    break;

                case Hatch hatch:
                    cadEnt.Type = "HATCH";
                    FillHatch(cadEnt, hatch);
                    break;

                case Solid solid:
                    cadEnt.Type = "SOLID";
                    FillSolid(cadEnt, solid);
                    break;

                case MLeader mleader:
                    cadEnt.Type = "MLEADER";
                    FillMLeader(cadEnt, mleader);
                    break;
            }

            return cadEnt;
        }

        // ── 타입별 기하 추출 메서드 ─────────────────────────────────────────

        /// <summary>[LINE] 시작점, 끝점, 길이, 각도 추출.</summary>
        private static void FillLine(CadEntity c, Line l)
        {
            c.Start  = Pt(l.StartPoint);
            c.End    = Pt(l.EndPoint);
            c.Length = Math.Round(l.Length, 4);
            c.Angle  = Math.Round(l.Angle * 180.0 / Math.PI, 4); // radian → degree
        }

        /// <summary>[CIRCLE] 중심, 반지름, 지름 추출.</summary>
        private static void FillCircle(CadEntity c, Circle ci)
        {
            c.Center   = Pt(ci.Center);
            c.Radius   = Math.Round(ci.Radius, 4);
            c.Diameter = Math.Round(ci.Radius * 2, 4);
        }

        /// <summary>[ARC] 중심, 반지름, 시작/끝 각도, 호 길이 추출.</summary>
        private static void FillArc(CadEntity c, Arc a)
        {
            c.Center     = Pt(a.Center);
            c.Radius     = Math.Round(a.Radius, 4);
            c.StartAngle = Math.Round(a.StartAngle * 180.0 / Math.PI, 4);
            c.EndAngle   = Math.Round(a.EndAngle   * 180.0 / Math.PI, 4);
            // 호 길이 = 반지름 × 중심각(radian)
            double centralAngle = a.EndAngle > a.StartAngle
                ? a.EndAngle - a.StartAngle
                : (Math.PI * 2 - a.StartAngle + a.EndAngle);
            c.ArcLength = Math.Round(a.Radius * centralAngle, 4);
        }

        /// <summary>[POLYLINE] 꼭짓점 목록, 닫힘 여부, 둘레, 면적, 균일 두께 추출.</summary>
        private static void FillPolyline(CadEntity c, Polyline pl)
        {
            var verts = new List<CadVertex>();
            for (int i = 0; i < pl.NumberOfVertices; i++)
            {
                var p = pl.GetPoint2dAt(i);
                verts.Add(new CadVertex
                {
                    X     = Math.Round(p.X, 4),
                    Y     = Math.Round(p.Y, 4),
                    Bulge = Math.Round(pl.GetBulgeAt(i), 6)
                });
            }
            c.Vertices  = verts;
            c.IsClosed  = pl.Closed;
            try { c.Perimeter = Math.Round(pl.Length, 4); } catch { }
            try { if (pl.Closed) c.Area = Math.Round(pl.Area, 4); } catch { }
            // 벽체를 두꺼운 폴리라인으로 표현할 때 두께 정보 추출
            if (pl.ConstantWidth > 0)
                c.ConstantWidth = Math.Round(pl.ConstantWidth, 4);
        }

        /// <summary>[SPLINE] 피팅점 목록, 닫힘 여부 추출.</summary>
        private static void FillSpline(CadEntity c, Spline sp)
        {
            c.IsClosed = sp.Closed;
            if (sp.NumFitPoints > 0)
            {
                var pts = new List<CadPoint>();
                for (int i = 0; i < sp.NumFitPoints; i++)
                    pts.Add(Pt(sp.GetFitPointAt(i)));
                c.FitPoints = pts;
            }
        }

        /// <summary>[ELLIPSE] 중심, 장축 벡터, 단/장축 비율, 시작/끝 각도 추출.</summary>
        private static void FillEllipse(CadEntity c, Ellipse el)
        {
            c.Center     = Pt(el.Center);
            c.MajorAxis  = new CadPoint
            {
                X = Math.Round(el.MajorAxis.X, 4),
                Y = Math.Round(el.MajorAxis.Y, 4)
            };
            c.MinorRatio  = Math.Round(el.RadiusRatio, 6);
            c.StartAngle  = Math.Round(el.StartAngle * 180.0 / Math.PI, 4);
            c.EndAngle    = Math.Round(el.EndAngle   * 180.0 / Math.PI, 4);
        }

        /// <summary>[BLOCK] 블록명, 속성, 삽입점, 회전, 스케일(XYZ) 추출.</summary>
        private static void FillBlock(Transaction tr, CadEntity c, BlockReference bref)
        {
            c.BlockName  = bref.Name;
            c.InsertPoint = new CadPoint
            {
                X = Math.Round(bref.Position.X, 4),
                Y = Math.Round(bref.Position.Y, 4)
            };
            c.Rotation = Math.Round(bref.Rotation * 180.0 / Math.PI, 4);
            c.ScaleX   = Math.Round(bref.ScaleFactors.X, 6);
            c.ScaleY   = Math.Round(bref.ScaleFactors.Y, 6);
            c.ScaleZ   = Math.Round(bref.ScaleFactors.Z, 6);
            c.Attributes = ExtractAttributes(tr, bref);
        }

        /// <summary>[MTEXT] 텍스트 내용, 삽입점, 글자 높이, 너비, 회전, 정렬 기준점 추출.</summary>
        private static void FillMText(CadEntity c, MText mt)
        {
            c.Text       = mt.Contents;
            c.InsertPoint = new CadPoint
            {
                X = Math.Round(mt.Location.X, 4),
                Y = Math.Round(mt.Location.Y, 4)
            };
            c.TextHeight      = Math.Round(mt.TextHeight, 4);
            c.TextWidth       = Math.Round(mt.Width, 4);
            c.Rotation        = Math.Round(mt.Rotation * 180.0 / Math.PI, 4);
            c.AttachmentPoint = mt.Attachment.ToString(); // TOP_LEFT / MIDDLE_CENTER 등
        }

        /// <summary>[TEXT] 텍스트 내용, 삽입점, 글자 높이, 회전 추출.</summary>
        private static void FillText(CadEntity c, DBText dt)
        {
            c.Text       = dt.TextString;
            c.InsertPoint = new CadPoint
            {
                X = Math.Round(dt.Position.X, 4),
                Y = Math.Round(dt.Position.Y, 4)
            };
            c.TextHeight = Math.Round(dt.Height, 4);
            c.Rotation   = Math.Round(dt.Rotation * 180.0 / Math.PI, 4);
        }

        /// <summary>[DIMENSION] 치수값, 타입, 텍스트, 스타일, 보조선 기준점 추출.
        /// xline1_point / xline2_point 는 '어느 두 점 사이를 재는지'를 알려줘
        /// 위반 엔티티 특정에 필수적인 필드다.</summary>
        private static void FillDimension(CadEntity c, Dimension dim)
        {
            c.Measurement = Math.Round(dim.Measurement, 4);
            c.DimText     = string.IsNullOrEmpty(dim.DimensionText) ? null : dim.DimensionText;
            c.DimStyle    = dim.DimensionStyleName;

            // 치수 텍스트 위치
            try { c.TextPosition = Pt(dim.TextPosition); } catch { }

            switch (dim)
            {
                case RotatedDimension rd:
                    c.DimType      = "LINEAR";
                    c.Xline1Point  = Pt(rd.XLine1Point);
                    c.Xline2Point  = Pt(rd.XLine2Point);
                    c.DimLinePoint = Pt(rd.DimLinePoint);
                    break;

                case AlignedDimension ad:
                    c.DimType      = "ALIGNED";
                    c.Xline1Point  = Pt(ad.XLine1Point);
                    c.Xline2Point  = Pt(ad.XLine2Point);
                    c.DimLinePoint = Pt(ad.DimLinePoint);
                    break;

                case RadialDimension rad:
                    c.DimType      = "RADIAL";
                    c.Xline1Point  = Pt(rad.Center);       // 원 중심
                    c.Xline2Point  = Pt(rad.ChordPoint);   // 원주 위의 점
                    break;

                case RadialDimensionLarge radl:
                    c.DimType      = "RADIAL_LARGE";
                    c.Xline1Point  = Pt(radl.Center);
                    c.Xline2Point  = Pt(radl.ChordPoint);
                    break;

                case LineAngularDimension2 ang:
                    c.DimType      = "ANGULAR";
                    c.Xline1Point  = Pt(ang.XLine1Start);
                    c.Xline2Point  = Pt(ang.XLine2Start);
                    break;

                case OrdinateDimension ord:
                    c.DimType      = "ORDINATE";
                    c.Xline1Point  = Pt(ord.Origin);
                    c.Xline2Point  = Pt(ord.DefiningPoint);
                    break;

                default:
                    c.DimType = "UNKNOWN";
                    break;
            }
        }

        /// <summary>[HATCH] 패턴명, 스케일, 각도, 면적, 경계 루프 수 추출.
        /// SOLID 패턴이면 채워진 영역(실내 면적, 방화구획 등) 식별에 사용.</summary>
        private static void FillHatch(CadEntity c, Hatch h)
        {
            c.PatternName   = h.PatternName;
            c.PatternScale  = Math.Round(h.PatternScale, 4);
            c.PatternAngle  = Math.Round(h.PatternAngle * 180.0 / Math.PI, 4);
            c.BoundaryCount = h.NumberOfLoops;
            try { c.HatchArea = Math.Round(h.Area, 4); } catch { }
        }

        /// <summary>[SOLID] 2D Solid 네 꼭짓점 추출. 채워진 삼각형/사각형.</summary>
        private static void FillSolid(CadEntity c, Solid s)
        {
            try { c.Corner1 = Pt(s.GetPointAt(0)); } catch { }
            try { c.Corner2 = Pt(s.GetPointAt(1)); } catch { }
            try { c.Corner3 = Pt(s.GetPointAt(2)); } catch { }
            try { c.Corner4 = Pt(s.GetPointAt(3)); } catch { }
        }

        /// <summary>[MLEADER] 화살표 위치, 텍스트 내용 추출.
        /// 도면 주석(방 이름, 마감재, 면적 표기 등)에 자주 사용됨.</summary>
        private static void FillMLeader(CadEntity c, MLeader ml)
        {
            // 텍스트 내용
            if (ml.ContentType == ContentType.MTextContent && ml.MText != null)
            {
                c.Text = ml.MText.Contents;
                c.TextHeight = Math.Round(ml.MText.TextHeight, 4);
            }
            // 첫 번째 리더의 화살표 시작점 (주석이 가리키는 위치)
            try
            {
                if (ml.LeaderCount > 0)
                {
                    // 리더 인덱스 가져오기 시도 (가장 호환성이 높은 방법)
                    int leaderIndex = 0; // 보통 첫 번째 리더를 타겟으로 함

                    // 해당 리더의 첫 번째 정점 (화살표 끝부분)
                    Point3d startPoint = ml.GetFirstVertex(leaderIndex);
                    c.Start = Pt(startPoint);

                    // 해당 리더의 마지막 정점 (텍스트 쪽 연결 부분)
                    Point3d endPoint = ml.GetLastVertex(leaderIndex);
                    c.End = Pt(endPoint);
                }
            }
            catch
            {
                // 예외 발생 시 무시 (도면 파싱이 중단되지 않도록)
            }
        }

        // ── 공통 헬퍼 ────────────────────────────────────────────────────

        /// <summary>
        /// AutoCAD db.Insunits → "mm"|"cm"|"m"|"inch"|"feet"|"unknown" 문자열 변환.
        /// LLM·SFT가 치수를 건축법 기준(m 단위)과 비교할 때 단위 변환의 기준이 된다.
        /// </summary>
        private static string GetDrawingUnit(Database db)
        {
            return db.Insunits switch
            {
                UnitsValue.Millimeters => "mm",
                UnitsValue.Centimeters => "cm",
                UnitsValue.Meters      => "m",
                UnitsValue.Inches      => "inch",
                UnitsValue.Feet        => "feet",
                _                      => "unknown"
            };
        }

        private static CadBBox? GetBBox(Entity ent)
        {
            try
            {
                var ext = ent.GeometricExtents;
                return new CadBBox
                {
                    X1 = Math.Round(ext.MinPoint.X, 4),
                    Y1 = Math.Round(ext.MinPoint.Y, 4),
                    X2 = Math.Round(ext.MaxPoint.X, 4),
                    Y2 = Math.Round(ext.MaxPoint.Y, 4),
                };
            }
            catch { return null; }
        }

        private static Dictionary<string, string>? ExtractAttributes(Transaction tr, BlockReference bref)
        {
            if (bref.AttributeCollection.Count == 0) return null;
            var attrs = new Dictionary<string, string>();
            foreach (ObjectId attId in bref.AttributeCollection)
            {
                var att = tr.GetObject(attId, OpenMode.ForRead) as AttributeReference;
                if (att != null) attrs[att.Tag] = att.TextString;
            }
            return attrs.Count > 0 ? attrs : null;
        }

        private static string GetColorString(Entity ent)
        {
            return ent.Color.ColorMethod switch
            {
                Autodesk.AutoCAD.Colors.ColorMethod.ByLayer => "BYLAYER",
                Autodesk.AutoCAD.Colors.ColorMethod.ByBlock => "BYBLOCK",
                _                                           => ent.Color.ColorIndex.ToString()
            };
        }

        private static string GetLineweightString(Entity ent)
        {
            return ent.LineWeight switch
            {
                LineWeight.ByLayer => "BYLAYER",
                LineWeight.ByBlock => "BYBLOCK",
                _                  => (int)ent.LineWeight < 0
                                        ? "DEFAULT"
                                        : $"{(int)ent.LineWeight / 100.0:F2}mm"
            };
        }

        /// <summary>Point3d → CadPoint (x, y만 사용, z 무시).</summary>
        private static CadPoint Pt(Point3d p) =>
            new() { X = Math.Round(p.X, 4), Y = Math.Round(p.Y, 4) };

        private static string GetTypeName(Entity ent) => ent switch
        {
            Line           => "LINE",
            Arc            => "ARC",
            Circle         => "CIRCLE",
            Polyline       => "POLYLINE",
            Polyline2d     => "POLYLINE",
            Polyline3d     => "POLYLINE",
            BlockReference => "INSERT",
            MText          => "MTEXT",
            DBText         => "TEXT",
            Dimension      => "DIMENSION",
            Spline         => "SPLINE",
            Ellipse        => "ELLIPSE",
            _              => ent.GetType().Name.ToUpper()
        };
    }
}
