"""Per-user AutoCAD bundle and Codex registration. Run using the server's Python."""
import os,sys,shutil,subprocess,tomllib,uuid,re
from pathlib import Path

def install(root,bundles,config):
    import ezdxf,PIL,numpy,mcp,win32file
    src=Path(__file__).resolve().parent/"server"
    native=src.parent/"native"
    bundle=bundles/"UltraCad.bundle"
    if root.exists() or bundle.exists():raise FileExistsError("Existing UltraCad installation. Nothing replaced.")
    old=config.read_bytes() if config.exists() else b""
    entry=f"""
[mcp_servers.ultra-cad]
command = '{sys.executable}'
args = ['-B', '{root / "draft.py"}']
startup_timeout_sec = 90
tool_timeout_sec = 75
[mcp_servers.ultra-cad.env]
ULTRACAD_HISTORY = '{root / "history.sqlite3"}'
"""
    legacy=bundles/"DraftBridge.bundle"
    parked=bundles/("DraftBridge.disabled-"+uuid.uuid4().hex)
    text=old.decode("utf-8-sig")
    before=tomllib.loads(text)
    previous=before.get("mcp_servers",{}).get("draftbridge")
    if previous is not None:
        if not any("draft.py" in a for a in previous.get("args",[])):raise ValueError("Unknown draftbridge entry")
        text=re.sub(r"(?ms)^\[mcp_servers\.draftbridge(?:\.env)?\][^\n]*\n.*?(?=^\[|\Z)","",text)
        del before["mcp_servers"]["draftbridge"]
        if not before["mcp_servers"]:del before["mcp_servers"]
        if tomllib.loads(text)!=before:raise ValueError("Unsupported custom config. No changes made.")
    if legacy.exists() and not (legacy/"Contents"/"DraftBridge2027.dll").is_file():
        raise ValueError("Unknown legacy bundle")
    new=text.encode()+b"\n"+entry.encode()
    tomllib.loads(new.decode("utf-8-sig"))
    if "ultra-cad" in tomllib.loads(old.decode("utf-8-sig")).get("mcp_servers",{}):
        raise ValueError("Already configured")
    subprocess.run([sys.executable,"-B",str(src/"probe.py"),"--offline"],check=True)
    files=["draft.py","plans.py","tools_live.py","geometry.py","sheet.py","offline.py","probe.py","architecture.py","repair.py","history.py"]
    dlls=["UltraCad2025.dll","UltraCad2027.dll"]
    for f in files+dlls:
        if not ((native if f in dlls else src)/f).is_file():raise FileNotFoundError(f)
    root.mkdir(parents=True)
    for f in files:shutil.copy2(src/f,root/f)
    (bundle/"Contents").mkdir(parents=True)
    for f in dlls:shutil.copy2(native/f,bundle/"Contents"/f)
    xml="""<?xml version="1.0" encoding="utf-8"?>
<ApplicationPackage SchemaVersion="1.0" AutodeskProduct="AutoCAD" ProductType="Application" Name="UltraCad" AppVersion="0.3.0" Description="Local CAD diagnostics and transactional drafting" ProductCode="{D89336A9-BE17-4E30-8C78-CA94E7E8C549}" UpgradeCode="{5E1D3F33-5E11-46E4-AD37-16765FCF7BF6}">
<CompanyDetails Name="UltraCad"/>
"""
    for version,series in [(2025,"R25.0"),(2027,"R26.0")]:
        xml+=f"""<Components>
<RuntimeRequirements OS="Win64" Platform="AutoCAD*" SeriesMin="{series}" SeriesMax="{series}"/>
<ComponentEntry AppName="UltraCad{version}" ModuleName="./Contents/UltraCad{version}.dll" AppType=".Net" LoadOnAutoCADStartup="True"/>
</Components>
"""
    manifest=bundle/"PackageContents.xml"
    config.parent.mkdir(parents=True,exist_ok=True)
    temp=config.with_suffix("."+uuid.uuid4().hex+".tmp")
    temp.write_bytes(new)
    if config.exists():
        if config.read_bytes()!=old:raise RuntimeError("Config changed. Original retained.")
        backup=config.with_suffix(".ultra-cad-"+uuid.uuid4().hex+".bak")
        shutil.copy2(config,backup)
        print("Config backup",backup)
    try:
        if legacy.exists():
            legacy.rename(parked)
            print("Previous bundle retained at",parked)
        manifest.write_text(xml.replace("0.3.0","0.4.0")+"</ApplicationPackage>",encoding="utf8")
        if config.exists():os.replace(temp,config)
        else:temp.rename(config)
    except Exception:
        manifest.unlink(missing_ok=True)
        if parked.exists():parked.rename(legacy)
        raise
    print("Installed",root,bundle)
    print("Restart AutoCAD and Codex. Test DBSMOKE in a disposable drawing.")

if __name__=="__main__":
    install(Path(os.environ["LOCALAPPDATA"])/"UltraCad"/"0.4",
        Path(os.environ["APPDATA"])/"Autodesk"/"ApplicationPlugins",Path.home()/".codex"/"config.toml")

