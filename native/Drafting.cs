using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.Runtime;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
using J=System.Text.Json.JsonElement;

public sealed partial class UltraCad {
    static bool smokePassed,smokeAttempted;
    [CommandMethod("DBENABLE")]
    public static void Enable()=>SetEnabled(true);
    [CommandMethod("DBDISABLE")]
    public static void Disable()=>SetEnabled(false);
    static void SetEnabled(bool on){
        var doc=App.DocumentManager.MdiActiveDocument;
        if(on && (!smokePassed || !doc.Database.UndoRecording)){
            doc.Editor.WriteMessage(smokePassed?"\nUltraCad requires active UNDO recording.":"\nRun DBSMOKE successfully before DBENABLE.");
            return;
        }
        var s=State(doc);s.Enabled=on;s.Previews.Clear();s.Invalidate();
        doc.Editor.WriteMessage("\nUltraCad writes for this drawing "+(on?"enabled. DBDISABLE to stop.":"disabled."));
    }
    static string Str(J j,string k)=>j.GetProperty(k).GetString();
    static double Val(J j,string k)=>j.GetProperty(k).GetDouble();
    static void Check(bool ok,string why){if(!ok)throw new InvalidOperationException(why);}
    static ObjectId Resolve(Database db,Transaction t,string handle){
        var id=db.GetObjectId(false,new Handle(Convert.ToInt64(handle,16)),0);
        Check(!id.IsErased && t.GetObject(id,OpenMode.ForRead) is Entity e && e.OwnerId==db.CurrentSpaceId,"Wrong space or erased handle");
        return id;
    }
    static void Writable(LayerTableRecord l){
        Check(!l.IsLocked && !l.IsDependent && !l.IsFrozen && !l.IsOff &&
              !new[]{"Section1","Section2"}.Contains(l.Name,StringComparer.OrdinalIgnoreCase),"Protected or unavailable layer "+l.Name);
    }
    static byte[] Dispatch(Document d,Identity s,string target,string request){
        using var json=JsonDocument.Parse(request);
        var q=json.RootElement;
        Check(Str(q,"target")==target,"Drawing or space changed");
        var mode=Str(q,"mode");
        var db=d.Database;
        if(mode=="receipt")return s.Receipts.TryGetValue(Str(q,"id"),out var receipt)?receipt:Header(new{status="unknown"});
        Check(d.Editor.IsQuiescent,"AutoCAD busy");
        if(mode=="selection_ids"){
            var picked=d.Editor.SelectImplied().Value?.GetObjectIds()??Array.Empty<ObjectId>();
            Check(picked.Length is >0 and <=10000,"Select between 1 and 10000 entities");
            return Header(new{revision=s.Revision,handles=picked.Select(x=>x.Handle.ToString()).ToArray()});
        }
        if(mode=="view"){
            int width=q.GetProperty("pixels").GetInt32();
            Check(width>=128 && width<=1536,"Invalid preview size");
            using var view=d.Editor.GetCurrentView();
            int height=(int)Math.Clamp(width*view.Height/view.Width,128,1536);
            using var image=d.CapturePreviewImage((uint)width,(uint)height);
            using var stream=new System.IO.MemoryStream();
            image.Save(stream,System.Drawing.Imaging.ImageFormat.Png);
            return Header(new{bytes=stream.Length,revision=s.Revision}).Concat(stream.ToArray()).ToArray();
        }
        if(mode=="query")return Query(d,s,q);
        Check(mode=="apply"||mode=="preview","Unknown mode");
        var job=Str(q,"id");
        Check(Guid.TryParseExact(job,"N",out _),"Invalid operation ID");
        Check(!s.Receipts.ContainsKey(job),"Already attempted. Check receipt.");
        bool apply=mode=="apply";
        Check(s.Enabled,"Run DBENABLE in the target drawing first");
        Check(smokePassed && db.UndoRecording,"Rollback test or UNDO recording unavailable. No edits made.");
        var hash=Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
            System.Text.Encoding.UTF8.GetBytes(q.GetProperty("ops").GetRawText()+"|"+target+"|"+Str(q,"units"))));
        var now=Environment.TickCount64;
        foreach(var k in s.Previews.Where(kv=>kv.Value.tick<now).Select(kv=>kv.Key).ToArray())s.Previews.Remove(k);
        if(apply){
            Check(s.Previews.Remove(job,out var prior) && prior.hash==hash && prior.revision==s.Revision,"Preview missing, expired or mismatched");
        }else Check(s.Previews.Count<256,"Too many previews");
        Check(!d.IsReadOnly,"Read-only document");
        using var guard=d.LockDocument();
        Check(d==App.DocumentManager.MdiActiveDocument && target==s.Id+"-"+db.CurrentSpaceId.Handle.ToString()
           && q.GetProperty("revision").GetInt64()==s.Revision && Str(q,"units")==db.Insunits.ToString(),"Stale plan. Refresh and preview again.");
        if(apply){
            Check(s.Receipts.Count<4096,"Session receipt limit");
            s.Receipts[job]=Header(new{status="uncertain",id=job});
        }
        object result;
        try {
            using var tr=db.TransactionManager.StartTransaction();
            result=Execute(db,tr,q.GetProperty("ops"));
            if(apply)tr.Commit();else tr.Abort();
        } catch(System.Exception ex){
            if(apply)s.Receipts[job]=Header(new{status="verify",id=job,error=ex.Message});
            throw;
        }
        var data=Header(new{status=apply?"committed":"preview",id=job,revision=s.Revision,result});
        if(apply){
            s.Receipts[job]=data;
            try{d.Editor.UpdateScreen();}catch(System.Exception){}
        }else s.Previews[job]=(Environment.TickCount64+180000,hash,s.Revision);
        return data;
    }
    static byte[] Query(Document d,Identity s,J q){
        var db=d.Database;
        using var tr=db.TransactionManager.StartOpenCloseTransaction();
        var what=Str(q,"what");
        int offset=q.GetProperty("offset").GetInt32(), limit=q.GetProperty("limit").GetInt32();
        Check(offset>=0 && limit>=1 && limit<=100,"Bad page");
        var rows=new List<object>();
        int n=0;
        if(what=="layers"){
            foreach(ObjectId id in (LayerTable)tr.GetObject(db.LayerTableId,OpenMode.ForRead)){
                if(n++<offset)continue;
                if(rows.Count==limit)break;
                var l=(LayerTableRecord)tr.GetObject(id,OpenMode.ForRead);
                rows.Add(new{layer=l.Name,weight=(int)l.LineWeight,locked=l.IsLocked,off=l.IsOff,frozen=l.IsFrozen,plot=l.IsPlottable});
            }
        }else{
            System.Collections.IEnumerable items=what=="selection"?
                d.Editor.SelectImplied().Value?.GetObjectIds()??Array.Empty<ObjectId>():
                (BlockTableRecord)tr.GetObject(db.CurrentSpaceId,OpenMode.ForRead);
            if(what=="handles")items=q.GetProperty("handles").EnumerateArray().Select(h=>Resolve(db,tr,h.GetString())).ToArray();
            var layer=Str(q,"layer");
            foreach(ObjectId id in items){
                if(id.IsErased)continue;
                var e=(Entity)tr.GetObject(id,OpenMode.ForRead);
                if(layer!=""&&!layer.Equals(e.Layer,StringComparison.OrdinalIgnoreCase))continue;
                if(n++<offset)continue;
                if(rows.Count==limit)break;
                object shape=e switch {
                    Line l=>new{a=l.StartPoint.ToArray(),b=l.EndPoint.ToArray()},
                    Circle c=>new{center=c.Center.ToArray(),r=c.Radius},
                    Dimension dm=>new{measurement=dm.Measurement,text=dm.DimensionText},
                    DBText dt=>new{text=dt.TextString.Substring(0,Math.Min(100,dt.TextString.Length))},
                    Polyline p=>new{vertices=p.NumberOfVertices,closed=p.Closed,length=p.Length},
                    _=>null};
                rows.Add(new{h=id.Handle.ToString(),type=id.ObjectClass.DxfName,layer=e.Layer,weight=(int)e.LineWeight,shape});
            }
        }
        return Header(new{revision=s.Revision,more=n>offset+limit,rows});
    }
    static object Execute(Database db,Transaction t,J ops){
        Check(ops.GetArrayLength() is >0 and <=10000,"Use 1-10000 operations");
        var table=(LayerTable)t.GetObject(db.LayerTableId,OpenMode.ForRead);
        var owner=(BlockTableRecord)t.GetObject(db.CurrentSpaceId,OpenMode.ForRead);
        int created=0,edited=0,styles=0;
        var handles=new List<string>();
        LayerTableRecord Layer(string name,bool create){
            if(!table.Has(name)){
                Check(create && !name.Equals("Section1",StringComparison.OrdinalIgnoreCase) && !name.Equals("Section2",StringComparison.OrdinalIgnoreCase),"Unknown or protected layer "+name);
                if(!table.IsWriteEnabled)t.GetObject(db.LayerTableId,OpenMode.ForWrite);
                var add=new LayerTableRecord{Name=name};table.Add(add);t.AddNewlyCreatedDBObject(add,true);
            }
            var l=(LayerTableRecord)t.GetObject(table[name],OpenMode.ForRead);
            Writable(l);return l;
        }
        foreach(var op in ops.EnumerateArray()){
            var kind=Str(op,"op");
            if(kind=="weight"||kind=="layer"){
                var layer=Layer(Str(op,"layer"),kind=="layer");
                var w=(LineWeight)op.GetProperty("weight").GetInt32();
                Check(Enum.IsDefined(typeof(LineWeight),w)&&(int)w>=0,"Invalid pen");
                ((LayerTableRecord)t.GetObject(layer.ObjectId,OpenMode.ForWrite)).LineWeight=w;
                styles++;continue;
            }
            if(kind is "move" or "copy" or "assign" or "rotate" or "trimline" or "extendline" or "offset"){
                var id=Resolve(db,t,Str(op,"h"));
                var ent=(Entity)t.GetObject(id,OpenMode.ForRead);
                Layer(ent.Layer,false);
                if(kind=="offset"){
                    var delta=Val(op,"distance");
                    if(ent is Line src){
                        var v=src.EndPoint-src.StartPoint;
                        Check(v.Z==0 && v.Length>0,"Expected planar LINE");
                        var other=(Line)src.Clone();
                        other.TransformBy(Matrix3d.Displacement(new Vector3d(-v.Y,v.X,0).GetNormal()*delta));
                        Append(other);
                    } else if(ent is Circle circle){
                        Check(circle.Radius+delta>0,"Offset collapses circle");
                        var other=(Circle)circle.Clone();other.Radius+=delta;Append(other);
                    }else throw new InvalidOperationException("Offset supports LINE and CIRCLE");
                    continue;
                }
                if(kind=="copy"){
                    var copy=(Entity)ent.Clone();
                    copy.TransformBy(Matrix3d.Displacement(new Vector3d(Val(op,"dx"),Val(op,"dy"),0)));
                    Append(copy);continue;
                }
                ent=(Entity)t.GetObject(id,OpenMode.ForWrite);
                if(kind=="assign")ent.LayerId=Layer(Str(op,"layer"),false).ObjectId;
                else if(kind=="rotate")ent.TransformBy(Matrix3d.Rotation(Val(op,"degrees")*Math.PI/180,Vector3d.ZAxis,new Point3d(Val(op,"x"),Val(op,"y"),0)));
                else if(kind=="move")ent.TransformBy(Matrix3d.Displacement(new Vector3d(Val(op,"dx"),Val(op,"dy"),0)));
                else {
                    Check(ent is Line,"Requires LINE");var l=(Line)ent;
                    var len=l.Length+(kind=="trimline"?-1:1)*Val(op,"distance");
                    Check(len>0,"Trim exceeds length");l.EndPoint=l.StartPoint+(l.EndPoint-l.StartPoint).GetNormal()*len;
                }
                edited++;continue;
            }
            var dest=Layer(Str(op,"layer"),false);
            var p=op.GetProperty("p").EnumerateArray().Select(v=>v.GetDouble()).ToArray();
            Point3d P(int i)=>new Point3d(p[i],p[i+1],0);
            Entity entity;
            switch(kind){
                case "line":entity=new Line(P(0),P(2));break;
                case "circle":entity=new Circle(P(0),Vector3d.ZAxis,p[2]);break;
                case "arc":entity=new Arc(P(0),p[2],p[3]*Math.PI/180,p[4]*Math.PI/180);break;
                case "poly":
                    var poly=new Polyline();
                    for(int i=0;i<p.Length;i+=2)poly.AddVertexAt(i/2,new Point2d(p[i],p[i+1]),0,0,0);
                    poly.Closed=op.GetProperty("closed").GetBoolean();entity=poly;break;
                case "text":entity=new DBText{Position=P(0),Height=p[2],TextString=Str(op,"text"),TextStyleId=db.Textstyle};break;
                case "dim":entity=new AlignedDimension(P(0),P(2),P(4),"",db.Dimstyle);break;
                case "insert":
                    var bt=(BlockTable)t.GetObject(db.BlockTableId,OpenMode.ForRead);
                    var block=(BlockTableRecord)t.GetObject(bt[Str(op,"name")],OpenMode.ForRead);
                    Check(!block.IsLayout&&!block.IsFromExternalReference&&!block.HasAttributeDefinitions,"Requires plain local block");
                    entity=new BlockReference(P(0),block.ObjectId){ScaleFactors=new Scale3d(p[2]),Rotation=p[3]*Math.PI/180};break;
                case "hatch":
                    var hatch=new Hatch();hatch.LayerId=dest.ObjectId;Append(hatch);
                    hatch.SetHatchPattern(HatchPatternType.PreDefined,Str(op,"pattern"));
                    hatch.PatternScale=Val(op,"scale");
                    var pts=new Point2dCollection();var bulges=new DoubleCollection();
                    for(int i=0;i<p.Length;i+=2){pts.Add(new Point2d(p[i],p[i+1]));bulges.Add(0);}
                    hatch.AppendLoop(HatchLoopTypes.Polyline,pts,bulges);hatch.EvaluateHatch(true);continue;
                default:throw new InvalidOperationException("Unsupported operation "+kind);
            }
            entity.LayerId=dest.ObjectId;Append(entity);
        }
        void Append(Entity e){
            if(!owner.IsWriteEnabled)t.GetObject(db.CurrentSpaceId,OpenMode.ForWrite);
            owner.AppendEntity(e);t.AddNewlyCreatedDBObject(e,true);
            created++;if(handles.Count<16)handles.Add(e.Handle.ToString());
        }
        return new{created,edited,styles,handles};
    }
    [CommandMethod("DBBENCH")]
    public static void Bench(){
        var editor=App.DocumentManager.MdiActiveDocument.Editor;
        foreach(int n in new[]{10000,30000,100000}){
            using var db=new Database(true,true);
            var watch=System.Diagnostics.Stopwatch.StartNew();
            using(var tr=db.TransactionManager.StartTransaction()){
                var owner=(BlockTableRecord)tr.GetObject(db.CurrentSpaceId,OpenMode.ForWrite);
                for(int i=0;i<n;i++){
                    int x=(i%1000)*20,y=(i/1000)*20;
                    var line=new Line(new Point3d(x,y,0),new Point3d(x+10,y,0));
                    owner.AppendEntity(line);tr.AddNewlyCreatedDBObject(line,true);
                }
                tr.Commit();
            }
            var write=watch.ElapsedMilliseconds;
            watch.Restart();
            int count=0;
            using(var tr=db.TransactionManager.StartOpenCloseTransaction()){
                var owner=(BlockTableRecord)tr.GetObject(db.CurrentSpaceId,OpenMode.ForRead);
                foreach(ObjectId oid in owner)
                    if(tr.GetObject(oid,OpenMode.ForRead) is Line line && line.Length==10)count++;
            }
            var read=watch.ElapsedMilliseconds;
            Check(count==n,"Benchmark readback mismatch");
            editor.WriteMessage($"\nUltraCad scratch DB {count} LINE objects, write {write} ms, read {read} ms");
        }
        editor.WriteMessage("\nDBBENCH_PASS\n");
    }
    [CommandMethod("DBSMOKE")]
    public static void Smoke(){
        var d=App.DocumentManager.MdiActiveDocument;
        smokePassed=false;
        smokeAttempted=true;
        try {
            VerifyScratch();
            smokePassed=true;
            d.Editor.WriteMessage("\nDBSMOKE_PASS 0.4.0 | rollback, commit and readback verified. DBDISABLE pauses writes for this drawing.\n");
        }catch(System.Exception ex){
            d.Editor.WriteMessage("\nDBSMOKE_FAIL 0.4.0 | "+ex.GetType().Name+" | "+ex.Message+"\n");
        }
    }
    static void VerifyScratch(){
        using var db=new Database(true,true);
        db.DisableUndoRecording(false);
        Check(db.UndoRecording,"Scratch undo recording is off");

        using var j=JsonDocument.Parse(@"[{""op"":""layer"",""layer"":""DBTEST"",""weight"":13},{""op"":""line"",""layer"":""DBTEST"",""p"":[0,0,1200,0]}]");
        void Verify(Transaction tr,string stage,bool expected){
            var table=(LayerTable)tr.GetObject(db.LayerTableId,OpenMode.ForRead);
            var owner=(BlockTableRecord)tr.GetObject(db.CurrentSpaceId,OpenMode.ForRead);
            int layers=0,entities=0,valid=0;
            foreach(ObjectId id in table){
                if(id.IsErased)continue;
                var rec=(LayerTableRecord)tr.GetObject(id,OpenMode.ForRead);
                if(rec.Name=="DBTEST"){
                    layers++;
                    if(expected)Check((int)rec.LineWeight==13,stage+" layer weight");
                }
            }
            foreach(ObjectId id in owner){
                if(id.IsErased)continue;
                entities++;
                if(expected && tr.GetObject(id,OpenMode.ForRead) is Line l && l.Length==1200 && l.Layer=="DBTEST")valid++;
            }
            int n=expected?1:0;
            Check(layers==n && entities==n && valid==n,$"{stage}: layers={layers}, entities={entities}, matching lines={valid}, expected={n}");
        }
        using(var tr=db.TransactionManager.StartTransaction()){
            Verify(tr,"baseline",false);
            Execute(db,tr,j.RootElement);
            Verify(tr,"before abort",true);
            tr.Abort();
        }
        using(var tr=db.TransactionManager.StartTransaction()){
            Verify(tr,"rollback",false);
            Execute(db,tr,j.RootElement);tr.Commit();
        }
        using(var tr=db.TransactionManager.StartTransaction()){
            Verify(tr,"commit",true);
            var table=(LayerTable)tr.GetObject(db.LayerTableId,OpenMode.ForRead);
            var record=(LayerTableRecord)tr.GetObject(table["DBTEST"],OpenMode.ForWrite);
            record.LineWeight=(LineWeight)20;
            tr.Abort();
        }
        using(var tr=db.TransactionManager.StartTransaction())Verify(tr,"restore modified layer",true);
    }
}

