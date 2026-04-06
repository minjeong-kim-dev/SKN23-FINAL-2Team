/*
 * File    : CadSllmAgent/Extraction/CadEntities.cs
 * Author  : 김다빈
 * WBS     : EXT-01 (도면 데이터 추출 JSON 변환)
 * Create  : 2026-04-06
 *
 * Description :
 *   AutoCAD 도면에서 추출한 데이터를 담는 C# 모델 클래스 모음.
 *   이 구조가 Python ChatRequest.cad_data 로 그대로 전달되므로
 *   Python 에이전트가 이 필드명을 그대로 읽는다.
 *
 *   핵심 구조:
 *     CadDrawingData  — 도면 전체 요약 (레이어 목록 + entity 목록)
 *     CadEntity       — 단일 객체. 공통 필드 + 타입별 기하 필드 포함
 *     CadBBox         — 바운딩 박스 (RevCloud 위치 계산)
 *     CadPoint        — 도면 좌표 (x, y)
 *     CadVertex       — 폴리라인 꼭짓점 (x, y, bulge)
 *
 *   타입별 기하 필드:
 *     LINE       → start, end, length, angle
 *     CIRCLE     → center, radius, diameter
 *     ARC        → center, radius, start_angle, end_angle, arc_length
 *     POLYLINE   → vertices[], is_closed, length, area
 *     SPLINE     → fit_points[], is_closed
 *     ELLIPSE    → center, major_axis, minor_ratio, start_angle, end_angle
 *     BLOCK      → insert_point, rotation, scale_x, scale_y
 *     MTEXT/TEXT → insert_point, text_height, (width: MTEXT만)
 *     DIMENSION  → dim_type, dim_text, dim_style
 *     공통       → color, linetype, lineweight
 *
 *   Python annotated_entities 반환 시 handle + bbox를 그대로 돌려줘야
 *   C# RevCloudDrawer / DrawingPatcher 가 정확히 동작한다.
 */

using System.Collections.Generic;
using System.Text.Json.Serialization;

namespace CadSllmAgent.Extraction
{
    /// <summary>
    /// EXT-01 추출 결과 최상위 객체.
    /// WebView2 메시지 CAD_DATA_EXTRACTED 의 payload로 전송된다.
    /// Python ChatRequest.cad_data 에 그대로 들어간다.
    /// </summary>
    public class CadDrawingData
    {
        [JsonPropertyName("elapsed_ms")]   public long            ElapsedMs   { get; set; }
        [JsonPropertyName("layer_count")]  public int             LayerCount  { get; set; }
        [JsonPropertyName("entity_count")] public int             EntityCount { get; set; }
        [JsonPropertyName("layers")]       public List<CadLayer>  Layers      { get; set; } = new();
        [JsonPropertyName("entities")]     public List<CadEntity> Entities    { get; set; } = new();
    }

    public class CadLayer
    {
        [JsonPropertyName("name")]         public string Name        { get; set; } = "";
        [JsonPropertyName("entity_count")] public int    EntityCount { get; set; }
        [JsonPropertyName("is_on")]        public bool   IsOn        { get; set; }
    }

    /// <summary>
    /// 단일 AutoCAD entity.
    /// 공통 필드 + 타입별 기하 필드로 구성.
    /// Python이 annotated_entities 반환 시 handle과 bbox를 그대로 사용해야 한다.
    /// </summary>
    public class CadEntity
    {
        // ── 공통 필드 (모든 entity) ──────────────────────────────────
        [JsonPropertyName("handle")]     public string  Handle { get; set; } = "";
        [JsonPropertyName("type")]       public string  Type   { get; set; } = "";
        [JsonPropertyName("layer")]      public string  Layer  { get; set; } = "";
        [JsonPropertyName("bbox")]       public CadBBox? BBox  { get; set; }

        // 시각 속성 공통
        [JsonPropertyName("color")]      public string? Color      { get; set; }  // "BYLAYER" | ACI 인덱스 문자열
        [JsonPropertyName("linetype")]   public string? Linetype   { get; set; }  // "BYLAYER" | "CONTINUOUS" 등
        [JsonPropertyName("lineweight")] public string? Lineweight { get; set; }  // "BYLAYER" | "0.25mm" 등

        // ── LINE ─────────────────────────────────────────────────────
        [JsonPropertyName("start")]      public CadPoint? Start  { get; set; }
        [JsonPropertyName("end")]        public CadPoint? End    { get; set; }
        [JsonPropertyName("length")]     public double?   Length { get; set; }
        [JsonPropertyName("angle")]      public double?   Angle  { get; set; }  // 도(°), X축 기준

        // ── CIRCLE ───────────────────────────────────────────────────
        [JsonPropertyName("center")]     public CadPoint? Center   { get; set; }
        [JsonPropertyName("radius")]     public double?   Radius   { get; set; }
        [JsonPropertyName("diameter")]   public double?   Diameter { get; set; }

        // ── ARC (center, radius는 CIRCLE과 공유) ─────────────────────
        [JsonPropertyName("start_angle")] public double? StartAngle { get; set; }  // 도(°)
        [JsonPropertyName("end_angle")]   public double? EndAngle   { get; set; }  // 도(°)
        [JsonPropertyName("arc_length")]  public double? ArcLength  { get; set; }

        // ── POLYLINE ─────────────────────────────────────────────────
        [JsonPropertyName("vertices")]   public List<CadVertex>? Vertices  { get; set; }
        [JsonPropertyName("is_closed")]  public bool?            IsClosed  { get; set; }
        [JsonPropertyName("perimeter")]  public double?          Perimeter { get; set; }
        [JsonPropertyName("area")]       public double?          Area      { get; set; }

        // ── SPLINE ───────────────────────────────────────────────────
        [JsonPropertyName("fit_points")] public List<CadPoint>? FitPoints { get; set; }

        // ── ELLIPSE ──────────────────────────────────────────────────
        [JsonPropertyName("major_axis")] public CadPoint? MajorAxis  { get; set; }
        [JsonPropertyName("minor_ratio")] public double?  MinorRatio { get; set; }
        // start_angle, end_angle는 ARC와 공유

        // ── BLOCK (INSERT) ────────────────────────────────────────────
        [JsonPropertyName("block_name")]  public string?                     BlockName  { get; set; }
        [JsonPropertyName("attributes")]  public Dictionary<string, string>?  Attributes { get; set; }
        [JsonPropertyName("insert_point")] public CadPoint? InsertPoint { get; set; }
        [JsonPropertyName("rotation")]    public double?    Rotation    { get; set; }  // 도(°)
        [JsonPropertyName("scale_x")]     public double?    ScaleX      { get; set; }
        [JsonPropertyName("scale_y")]     public double?    ScaleY      { get; set; }

        // ── MTEXT / TEXT ──────────────────────────────────────────────
        [JsonPropertyName("text")]        public string? Text       { get; set; }
        [JsonPropertyName("text_height")] public double? TextHeight { get; set; }
        [JsonPropertyName("text_width")]  public double? TextWidth  { get; set; }  // MTEXT 전용

        // ── DIMENSION ─────────────────────────────────────────────────
        [JsonPropertyName("measurement")] public double? Measurement { get; set; }
        [JsonPropertyName("dim_type")]    public string? DimType     { get; set; }  // LINEAR|ALIGNED|RADIAL|DIAMETRIC|ANGULAR|ORDINATE
        [JsonPropertyName("dim_text")]    public string? DimText     { get; set; }  // 실제 표시 텍스트
        [JsonPropertyName("dim_style")]   public string? DimStyle    { get; set; }
    }

    // ── 보조 타입 ────────────────────────────────────────────────────

    public class CadBBox
    {
        [JsonPropertyName("x1")] public double X1 { get; set; }
        [JsonPropertyName("y1")] public double Y1 { get; set; }
        [JsonPropertyName("x2")] public double X2 { get; set; }
        [JsonPropertyName("y2")] public double Y2 { get; set; }
    }

    /// <summary>도면 좌표 (x, y). 기하 필드에서 공통으로 사용.</summary>
    public class CadPoint
    {
        [JsonPropertyName("x")] public double X { get; set; }
        [JsonPropertyName("y")] public double Y { get; set; }
    }

    /// <summary>폴리라인 꼭짓점. bulge=0이면 직선, 비0이면 호(arc) 세그먼트.</summary>
    public class CadVertex
    {
        [JsonPropertyName("x")]     public double X     { get; set; }
        [JsonPropertyName("y")]     public double Y     { get; set; }
        [JsonPropertyName("bulge")] public double Bulge { get; set; }
    }
}
