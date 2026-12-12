# ultra-cad

A Windows MCP server for architectural drafting in AutoCAD 2025 and 2027. The native plugin connects over a local named pipe. Python handles drawing analysis, review images, DXF cleanup and scaled sheets.

**0.4.0 preview · Editing is enabled by default.** The first idle request triggers a rollback and readback test in a scratch database. A failed check, disabled undo recording or read-only document blocks edits. DBDISABLE pauses edits for the current drawing. DBENABLE resumes them. Reopening a drawing resets that choice.

## Install the Windows release

1. Save work and close AutoCAD. Extract the complete release to a stable folder.
2. Setup.cmd recognizes an existing autocad-mcp-pro-env in your Windows home directory. For a fresh installation run these commands in the extracted folder.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
~~~

3. Run Setup.cmd as your normal user. Setup tests offline mode, installs the per-user plugin bundle and registers ultra-cad in Codex. It migrates the old DraftBridge registration, backs up the configuration and parks the old bundle. Keep the Python environment in place.
4. Restart AutoCAD and Codex. Open an empty drawing and ask for cad_session. Verify build 0.4.0, units, smoke, undo and enabled. Use DBSMOKE for diagnosis. DBBENCH measures native scratch database throughput.

Unsigned development binaries. Review the source and keep AutoCAD security controls enabled. Same-user processes with pipe access can request edits. Use DBDISABLE on sensitive drawings. The plugin never saves live edits automatically.

## First drawing

> Check the active document and units. Preview a 1200 × 600 mm rectangle and one aligned dimension on separate layers. Report the drawing-unit sizes before applying.

Use cad_plan for previews and cad_commit for the matching one-time operation. Verify with cad_query. After a timeout, inspect cad_receipt, cad_history and actual geometry before retrying.

## Build from source

The repository excludes binaries and Autodesk assemblies. The two-version installer needs PowerShell 7 with Roslyn, AutoCAD 2025 with .NET 8 and AutoCAD 2027 with .NET 10. Create the Python environment above, then run:

~~~powershell
.\native\build.ps1 2025
.\native\build.ps1 2027
$env:PYTHONPATH = (Resolve-Path server).Path
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe server\probe.py --offline
$env:ULTRA_PYTHON = (Resolve-Path .venv\Scripts\python.exe).Path
.\tests\test_pipe.ps1
~~~

See [operations](docs/operations.md) and [changes](CHANGELOG.md). CI covers offline checks. Desktop qualification requires AutoCAD.
