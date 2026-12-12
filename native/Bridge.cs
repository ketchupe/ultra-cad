using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using System.Security.Principal;
using System.Runtime.CompilerServices;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Runtime;
using App = Autodesk.AutoCAD.ApplicationServices.Core.Application;

public sealed partial class UltraCad : IExtensionApplication
{
    sealed class Identity {
        public readonly string Id=Guid.NewGuid().ToString("N");
        public long Revision;
        public bool Enabled=true;
        public readonly Dictionary<string,byte[]> Receipts=new();
        public readonly Dictionary<string,(long tick,string hash,long revision)> Previews=new();
        public readonly HashSet<ObjectId> Dirty=new();
        public string LastTarget;
        public byte[] LastBytes;
        public Dictionary<ObjectId,(int start,int length,bool partial)> Ranges;
        public void Invalidate(){
            Revision++;Ranges=null;LastTarget=null;LastBytes=null;Dirty.Clear();
        }
        void Change(DBObject obj){
            if(Ranges==null){Revision++;return;}
            if(obj is not Entity || Dirty.Count>=16384){Invalidate();return;}
            Revision++;Dirty.Add(obj.ObjectId);
        }
        public Identity(Document doc){
            doc.Database.ObjectModified += (_,e)=>Change(e.DBObject);
            doc.Database.ObjectAppended += (_,e)=>Change(e.DBObject);
            doc.Database.ObjectErased += (_,e)=>Change(e.DBObject);
            doc.Database.ObjectReappended += (_,__)=>Invalidate();
            doc.Database.ObjectUnappended += (_,__)=>Invalidate();
        }
    }
    static readonly ConditionalWeakTable<Document,Identity> ids = new();
    static Identity State(Document doc)=>ids.GetValue(doc,d=>new Identity(d));
    readonly CancellationTokenSource stop = new();
    readonly ConcurrentQueue<(string request,TaskCompletionSource<byte[]> reply)> queue = new();
    public void Initialize()
    {
        App.Idle += OnIdle;
        _ = Task.Run(Serve);
    }
    public void Terminate() { App.Idle -= OnIdle; stop.Cancel(); }
    static byte[] Header(object data) => Encoding.UTF8.GetBytes(JsonSerializer.Serialize(data)+"\n");
    async Task Serve()
    {
        while(!stop.IsCancellationRequested)
        {
            try
            {
                using var pipe = new NamedPipeServerStream("UltraCad-"+Environment.ProcessId,
                    PipeDirection.InOut,1,PipeTransmissionMode.Byte,PipeOptions.Asynchronous);
                await pipe.WaitForConnectionAsync(stop.Token);
                using var timer = CancellationTokenSource.CreateLinkedTokenSource(stop.Token);
                timer.CancelAfter(45000);
                var buf = new byte[4096];
                int n=0;
                while(n<buf.Length)
                {
                    int k=await pipe.ReadAsync(buf.AsMemory(n),timer.Token);
                    if(k==0) break;
                    n+=k;
                    if(buf[n-1]==10) break;
                    if(n==buf.Length && n<4194304) Array.Resize(ref buf,n*2);
                }
                if(n==0 || buf[n-1]!=10) continue;
                using var owner = WindowsIdentity.GetCurrent();
                bool sameUser=false;
                pipe.RunAsClient(()=>{
                    using var client=WindowsIdentity.GetCurrent(true);
                    sameUser=owner.User!=null && owner.User.Equals(client?.User);
                });
                if(!sameUser) continue;
                var reply=new TaskCompletionSource<byte[]>(TaskCreationOptions.RunContinuationsAsynchronously);
                using var reg=timer.Token.Register(()=>reply.TrySetCanceled());
                queue.Enqueue((Encoding.UTF8.GetString(buf,0,n-1),reply));
                var data=await reply.Task;
                await pipe.WriteAsync(data.AsMemory(),timer.Token);
                await pipe.FlushAsync(timer.Token);
                // Client acknowledges receipt before server closes its handle.
                await pipe.ReadAsync(buf.AsMemory(0,1),timer.Token);
            }
            catch(System.Exception) { await Task.Delay(150); }
        }
    }
    void OnIdle(object sender, EventArgs e)
    {
        if(!queue.TryDequeue(out var job) || job.reply.Task.IsCompleted) return;
        try { job.reply.TrySetResult(Snapshot(job.request)); }
        catch(System.Exception ex) { job.reply.TrySetResult(Header(new {error=ex.Message})); }
    }
    byte[] Snapshot(string request)
    {
        var doc=App.DocumentManager.MdiActiveDocument;
        if(doc==null) return Header(new {error="No active drawing"});
        if(!smokeAttempted && doc.Editor.IsQuiescent) Smoke();
        var state=State(doc);
        var id=state.Id;
        var db=doc.Database;
        var space=db.CurrentSpaceId.Handle.ToString();
        var target=id+"-"+space;
        var units=db.Insunits.ToString();
        if(request=="session") return Header(new { protocol=2,build="0.4.0",smoke=smokePassed,undo=db.UndoRecording,target, name=Path.GetFileName(doc.Name), units, space, busy=!doc.Editor.IsQuiescent, revision=state.Revision, enabled=!doc.IsReadOnly && state.Enabled && smokePassed && db.UndoRecording });
        if(request.StartsWith("{")) return Dispatch(doc,state,target,request);
        if(request!="all "+target && request!="selection "+target && request!="fresh "+target)
            return Header(new {error="Drawing or space changed. Refresh session."});
        if(!doc.Editor.IsQuiescent) return Header(new {error="AutoCAD busy"});
        using var tr=db.TransactionManager.StartOpenCloseTransaction();
        var revision=state.Revision;
        bool track=!request.StartsWith("selection ");
        bool reuse=track && request.StartsWith("all ") && state.LastTarget==target && state.Ranges!=null;
        var ranges=track?new Dictionary<ObjectId,(int,int,bool)>():null;
        int reused=0;
        var owner=(BlockTableRecord)tr.GetObject(db.CurrentSpaceId,OpenMode.ForRead);
        System.Collections.IEnumerable items=owner;
        if(request.StartsWith("selection "))
            items=doc.Editor.SelectImplied().Value?.GetObjectIds() ?? Array.Empty<ObjectId>();
        var counts=new Dictionary<string,int>();
        using var stream=new MemoryStream();
        using var writer=new BinaryWriter(stream);
        int total=0, skipped=0;
        void Segment(Autodesk.AutoCAD.Geometry.Point3d a, Autodesk.AutoCAD.Geometry.Point3d b)
        {
            if(stream.Length>=32000000) throw new InvalidOperationException("Over 1M segments. Select a smaller area.");
            writer.Write(a.X);writer.Write(a.Y);writer.Write(b.X);writer.Write(b.Y);
        }
        foreach(ObjectId oid in items)
        {
            if(oid.IsErased) continue;
            string kind=oid.ObjectClass.DxfName;
            counts[kind]=counts.GetValueOrDefault(kind)+1;
            total++;
            if(kind!="LINE" && kind!="LWPOLYLINE" && kind!="CIRCLE" && kind!="ARC" && kind!="ELLIPSE" && kind!="SPLINE") { skipped++; continue; }
            int start=(int)stream.Length, before=skipped;
            if(reuse && state.Ranges!=null && !state.Dirty.Contains(oid) && state.Ranges.TryGetValue(oid,out var prevRange)){
                Check(stream.Length+prevRange.length<=32000000,"Over 1M segments");
                stream.Write(state.LastBytes,prevRange.start,prevRange.length);
                ranges[oid]=(start,prevRange.length,prevRange.partial);
                if(prevRange.partial)skipped++;
                reused++;continue;
            }
            var ent=tr.GetObject(oid,OpenMode.ForRead);
            if(ent is Line l) Segment(l.StartPoint,l.EndPoint);
            else if(ent is Polyline p)
            {
                int n=p.NumberOfVertices;
                bool partial=false;
                for(int i=0;i<(p.Closed?n:n-1);i++)
                    if(p.GetBulgeAt(i)==0) Segment(p.GetPoint3dAt(i),p.GetPoint3dAt((i+1)%n));
                    else {
                        var prev=p.GetPoint3dAt(i);
                        for(int j=1;j<=32;j++){
                            var next=p.GetPointAtParameter(i+j/32.0);
                            Segment(prev,next);prev=next;
                        }
                    }
                if(partial || n<2) skipped++;
            }
            else if(ent is Curve c){
                var prev=c.StartPoint;
                for(int j=1;j<=96;j++){
                    var next=c.GetPointAtParameter(c.StartParam+(c.EndParam-c.StartParam)*(j/96.0));
                    Segment(prev,next);prev=next;
                }
            } else skipped++;
            if(track)ranges[oid]=(start,(int)stream.Length-start,skipped!=before);
        }
        Check(revision==state.Revision,"Drawing changed during scan");
        if(track){
            if(ranges.Count<=200000){
                state.Ranges=ranges;state.LastTarget=target;state.LastBytes=stream.GetBuffer();state.Dirty.Clear();
            }else{
                state.Ranges=null;state.LastBytes=null;state.LastTarget=null;state.Dirty.Clear();
            }
        }
        var header=Header(new {target,units,total,counts,skipped,segments=stream.Length/32,revision,reused});
        var output=new byte[header.Length+stream.Length];
        header.CopyTo(output,0);
        Buffer.BlockCopy(stream.GetBuffer(),0,output,header.Length,(int)stream.Length);
        return output;
    }
}
