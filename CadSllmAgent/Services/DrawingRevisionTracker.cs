using System;
using System.Collections.Generic;
using System.Linq;
using System.Net.Http;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.DatabaseServices;
using CadSllmAgent.Extraction;
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;

namespace CadSllmAgent.Services
{
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public static class DrawingRevisionTracker
    {
        private static readonly string[] IgnoredLayers =
        {
            "AI_REVIEW",
            "AI_REVIEW_LOW",
            "AI_ZOOM_HIGHLIGHT",
        };

        private static Document? _hookedDoc;
        private static volatile string _currentCadSessionId = "";
        private static volatile string _drawingId = "";
        private static int _revision = 0;
        private static int _suppressDepth = 0;
        private static readonly object _gate = new object();

        // 배치 버퍼 (lock(_gate)로 보호)
        private static readonly HashSet<string> _modifiedHandles  = new(StringComparer.OrdinalIgnoreCase);
        private static readonly HashSet<string> _appendedHandles  = new(StringComparer.OrdinalIgnoreCase);
        private static readonly HashSet<string> _erasedHandles    = new(StringComparer.OrdinalIgnoreCase);
        private static readonly HashSet<string> _addedLayerNames  = new(StringComparer.OrdinalIgnoreCase);
        private static readonly HashSet<string> _deletedLayerNames = new(StringComparer.OrdinalIgnoreCase);

        // 재시도 큐 (batch 유실 방지)
        private static readonly System.Collections.Concurrent.ConcurrentQueue<DirtyBatch>
            _retryQueue = new();

        public static string CurrentCadSessionId => _currentCadSessionId;

        public static void SetDrawingContext(string sessionId, string drawingId)
        {
            _currentCadSessionId = sessionId ?? "";
            _drawingId           = drawingId ?? "";
            _revision            = 0;
            lock (_gate) { ClearAllSets(); }
            CadDebugLog.Info(
                $"[DrawingRevisionTracker] context set session={_currentCadSessionId} drawingId={_drawingId}");
        }

        // 기존 호환성 유지
        [Obsolete("Use SetDrawingContext(sessionId, drawingId) instead. MarkSnapshotCached does not set _drawingId and dirty events will be silently dropped.")]
        public static void MarkSnapshotCached(string sessionId)
        {
            _currentCadSessionId = sessionId ?? "";
            _revision = 0;
            CadDebugLog.Info($"[DrawingRevisionTracker] snapshot cached session={_currentCadSessionId}");
        }

        public static void HookDocumentEvents(bool forceRehook = false)
        {
            var doc = AcApp.DocumentManager.MdiActiveDocument;
            if (doc == null) return;
            if (!forceRehook && ReferenceEquals(_hookedDoc, doc)) return;

            UnhookDocumentEvents();
            _hookedDoc = doc;
            doc.Database.ObjectModified += OnObjectModified;
            doc.Database.ObjectAppended += OnObjectAppended;
            doc.Database.ObjectErased   += OnObjectErased;
            doc.CommandEnded            += OnCommandEnded;
            CadDebugLog.Info($"[DrawingRevisionTracker] DB events hooked: {doc.Name}");
        }

        public static void UnhookDocumentEvents()
        {
            if (_hookedDoc == null) return;
            try
            {
                _hookedDoc.Database.ObjectModified -= OnObjectModified;
                _hookedDoc.Database.ObjectAppended -= OnObjectAppended;
                _hookedDoc.Database.ObjectErased   -= OnObjectErased;
                _hookedDoc.CommandEnded            -= OnCommandEnded;
            }
            catch { }
            _hookedDoc = null;
        }

        public static void ResetForDocumentSwitch()
        {
            _currentCadSessionId = "";
            _drawingId = "";
            _revision = 0;
            lock (_gate) { ClearAllSets(); }
        }

        public static IDisposable SuppressDirtyEvents()
        {
            Interlocked.Increment(ref _suppressDepth);
            return new SuppressionScope();
        }

        private sealed class SuppressionScope : IDisposable
        {
            private int _disposed;
            public void Dispose()
            {
                if (Interlocked.Exchange(ref _disposed, 1) == 0)
                    Interlocked.Decrement(ref _suppressDepth);
            }
        }

        private static void OnObjectModified(object sender, ObjectEventArgs e) => SafeMarkDirty(e.DBObject, "modified");
        private static void OnObjectAppended(object sender, ObjectEventArgs e) => SafeMarkDirty(e.DBObject, "appended");

        private static void OnObjectErased(object sender, ObjectErasedEventArgs e)
        {
            if (e.Erased) SafeMarkDirty(e.DBObject, "erased");
        }

        private static void SafeMarkDirty(DBObject? obj, string reason)
        {
            try { MarkDirty(obj, reason); }
            catch (Exception ex) { CadDebugLog.Exception("DrawingRevisionTracker.SafeMarkDirty", ex); }
        }

        private static void MarkDirty(DBObject? obj, string reason)
        {
            if (Volatile.Read(ref _suppressDepth) > 0) return;
            if (string.IsNullOrWhiteSpace(_drawingId)) return;

            lock (_gate)
            {
                switch (obj)
                {
                    case LayerTableRecord ltr when reason == "appended":
                        _addedLayerNames.Add(ltr.Name);
                        return;
                    case LayerTableRecord ltr when reason == "erased":
                        _deletedLayerNames.Add(ltr.Name);
                        return;
                    case Entity ent:
                        if (IgnoredLayers.Any(x =>
                                string.Equals(x, ent.Layer, StringComparison.OrdinalIgnoreCase)))
                            return;
                        var handle = ent.Handle.ToString();
                        switch (reason)
                        {
                            case "modified": _modifiedHandles.Add(handle); break;
                            case "appended": _appendedHandles.Add(handle); break;
                            case "erased":   _erasedHandles.Add(handle);   break;
                        }
                        break;
                }
            }
        }

        private static DirtyBatch FlushBatch()
        {
            lock (_gate)
            {
                var erased   = new List<string>(_erasedHandles);
                var appended = _appendedHandles.Except(_erasedHandles,
                    StringComparer.OrdinalIgnoreCase).ToList();
                var modified = _modifiedHandles
                    .Except(_appendedHandles, StringComparer.OrdinalIgnoreCase)
                    .Except(_erasedHandles,   StringComparer.OrdinalIgnoreCase)
                    .ToList();

                var batch = new DirtyBatch
                {
                    Modified      = modified,
                    Appended      = appended,
                    Erased        = erased,
                    LayerAdded    = new List<string>(_addedLayerNames),
                    LayerDeleted  = new List<string>(_deletedLayerNames),
                };
                ClearAllSets();
                return batch;
            }
        }

        private static void ClearAllSets()
        {
            _modifiedHandles.Clear();
            _appendedHandles.Clear();
            _erasedHandles.Clear();
            _addedLayerNames.Clear();
            _deletedLayerNames.Clear();
        }

        private static bool HasPendingChanges()
        {
            lock (_gate)
            {
                return _modifiedHandles.Count > 0 || _appendedHandles.Count > 0
                    || _erasedHandles.Count > 0   || _addedLayerNames.Count > 0
                    || _deletedLayerNames.Count > 0;
            }
        }

        private static async void OnCommandEnded(object sender, CommandEventArgs e)
        {
            DirtyBatch? batch = null;
            try
            {
                if (Volatile.Read(ref _suppressDepth) > 0) return;
                if (!HasPendingChanges()) return;
                if (string.IsNullOrWhiteSpace(_drawingId)) return;

                batch = FlushBatch();

                // 재시도 큐에 남은 batch 먼저 전송
                while (_retryQueue.TryDequeue(out var retryBatch))
                {
                    try
                    {
                        var retryResp = await ApiClient.SendDirtyBatchAsync(_drawingId, retryBatch);
                        await HandleNextModeAsync(retryBatch, retryResp);
                    }
                    catch
                    {
                        _retryQueue.Enqueue(retryBatch);
                        break;
                    }
                }

                var response = await ApiClient.SendDirtyBatchAsync(_drawingId, batch);
                await HandleNextModeAsync(batch, response);
            }
            catch (Exception ex)
            {
                CadDebugLog.Exception("DrawingRevisionTracker.OnCommandEnded", ex);
                if (batch != null) _retryQueue.Enqueue(batch);
            }
        }

        private static async Task HandleNextModeAsync(DirtyBatch batch, DirtyBatchResponse response)
        {
            switch (response.NextMode)
            {
                case "INCREMENTAL":
                    await HandleIncrementalAsync(batch, response);
                    break;
                case "FULL_RESYNC":
                    await HandleFullResyncAsync(response);
                    break;
                case "WAIT":
                    CadDebugLog.Info(
                        $"[DrawingRevisionTracker] WAIT reason={response.Reason}");
                    break;
            }
        }

        private static async Task HandleIncrementalAsync(
            DirtyBatch batch, DirtyBatchResponse response)
        {
            if (string.IsNullOrEmpty(response.CurrentSnapshotId)) return;

            var allHandles = batch.Modified.Concat(batch.Appended).ToHashSet(
                StringComparer.OrdinalIgnoreCase);
            var doc = AcApp.DocumentManager.MdiActiveDocument;
            if (doc == null) return;
            var changedEntities = CadDataExtractor.ExtractByHandles(doc, allHandles);

            var presign = await ApiClient.RequestDeltaPresignAsync(_drawingId);
            if (presign == null) return;

            var delta = new
            {
                drawing_id        = _drawingId,
                delta_id          = presign.DeltaId,
                base_snapshot_id  = response.CurrentSnapshotId,
                created_at        = DateTime.UtcNow.ToString("o"),
                modified          = changedEntities.Where(e => batch.Modified.Contains(
                    e.Handle, StringComparer.OrdinalIgnoreCase)),
                appended          = changedEntities.Where(e => batch.Appended.Contains(
                    e.Handle, StringComparer.OrdinalIgnoreCase)),
                erased            = batch.Erased,
                layer_added       = batch.LayerAdded.Select(n => new { name = n }),
                layer_deleted     = batch.LayerDeleted,
                changed_counts    = new {
                    modified     = batch.Modified.Count,
                    appended     = batch.Appended.Count,
                    erased       = batch.Erased.Count,
                    layer_added  = batch.LayerAdded.Count,
                    layer_deleted = batch.LayerDeleted.Count,
                },
            };

            var deltaJson = System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(delta);
            await ApiClient.PutToS3Async(presign.UploadUrl, deltaJson);

            bool ok = await ApiClient.CommitDeltaAsync(_drawingId, new DeltaCommitRequest
            {
                DeltaId        = presign.DeltaId,
                S3Key          = presign.S3Key,
                S3Uri          = presign.S3Uri,
                DeltaSize      = deltaJson.Length,
                BaseSnapshotId = response.CurrentSnapshotId,
                ChangedHandles = new()
                {
                    ["modified"]      = batch.Modified,
                    ["appended"]      = batch.Appended,
                    ["erased"]        = batch.Erased,
                    ["layer_added"]   = batch.LayerAdded,
                    ["layer_deleted"] = batch.LayerDeleted,
                },
                SessionId = _currentCadSessionId,
                OrgId     = string.IsNullOrEmpty(PluginEntry.OrgId) ? "unknown" : PluginEntry.OrgId,
            });
            if (!ok)
            {
                CadDebugLog.Error("[DrawingRevisionTracker] CommitDeltaAsync failed — requeueing batch");
                _retryQueue.Enqueue(batch);
            }
        }

        private static async Task HandleFullResyncAsync(DirtyBatchResponse response)
        {
            using var startContent = new StringContent("{}", Encoding.UTF8, "application/json");
            using var startResp = await ApiClient._httpClient.PostAsync(
                $"/api/v1/cad/drawings/{_drawingId}/resync/start", startContent);
            if (!startResp.IsSuccessStatusCode) return;
            var startJson = await startResp.Content.ReadAsStringAsync();
            var startResult = System.Text.Json.JsonSerializer.Deserialize<ResyncStartResponse>(
                startJson, ApiClient._jsonOptions);
            if (startResult == null || !startResult.Acquired) return;

            try
            {
                var doc = AcApp.DocumentManager.MdiActiveDocument;
                if (doc == null)
                {
                    await CallResyncFailAsync(startResult.ResyncToken, "doc is null");
                    return;
                }
                var fullDrawing = CadDataExtractor.ExtractFull(doc);

                var presign = await ApiClient.RequestSnapshotPresignAsync(_drawingId);
                if (presign == null) throw new Exception("presign 실패");

                var snapshotBytes = System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(fullDrawing);
                await ApiClient.PutToS3Async(presign.UploadUrl, snapshotBytes);

                var revHash = Convert.ToHexString(
                    System.Security.Cryptography.SHA256.HashData(snapshotBytes))[..16];
                bool committed = await ApiClient.CommitSnapshotAsync(_drawingId, new SnapshotCommitRequest
                {
                    SnapshotId   = presign.SnapshotId,
                    S3Key        = presign.S3Key,
                    S3Uri        = presign.S3Uri,
                    EntityCount  = fullDrawing.Entities?.Count ?? 0,
                    RevisionHash = revHash,
                    ResyncToken  = startResult.ResyncToken,
                    SessionId    = _currentCadSessionId,
                    OrgId        = string.IsNullOrEmpty(PluginEntry.OrgId) ? "unknown" : PluginEntry.OrgId,
                });
                if (!committed)
                    throw new Exception("CommitSnapshotAsync returned false");
            }
            catch (Exception ex)
            {
                CadDebugLog.Exception("DrawingRevisionTracker.HandleFullResyncAsync", ex);
                await CallResyncFailAsync(startResult!.ResyncToken, ex.Message);
            }
        }

        private static async Task CallResyncFailAsync(string? token, string error)
        {
            try
            {
                var body = System.Text.Json.JsonSerializer.Serialize(
                    new { resync_token = token, error }, ApiClient._jsonOptions);
                using var content = new StringContent(body, Encoding.UTF8, "application/json");
                await ApiClient._httpClient.PostAsync(
                    $"/api/v1/cad/drawings/{_drawingId}/resync/fail", content);
            }
            catch (Exception ex)
            {
                CadDebugLog.Exception("DrawingRevisionTracker.CallResyncFailAsync", ex);
            }
        }

        public static async Task CommitAutoFixDeltaAsync(List<string> fixedHandles)
        {
            var batch = new DirtyBatch { Modified = fixedHandles };
            var response = await ApiClient.SendDirtyBatchAsync(_drawingId, batch);
            await HandleNextModeAsync(batch, response);
        }
    }
}
