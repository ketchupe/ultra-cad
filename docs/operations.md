## Low-token workflow

- cad_session returns a source string for each available document. The source binds a process, in-memory document identity and space. It works without depending on a saved path. Confirm name and units.
- cad_scan accepts that source or an absolute local DXF path. Scope selection always rereads. Whole scans reuse the latest snapshot by document revision or file identity, size and modification time. Set refresh=true for forced verification. Auto sends at most one 448 px crop when the local heuristics flag an uncertain cluster. Off suppresses images. Overview forces an image.
- cad_crop uses the last snapshot for a review region, region -1 for the whole model, or a WCS XY box. Request 128â€“1536 px. cad_view requests a fresh native viewport PNG for labels, blocks and hatch context. This can show different bounds from a crop. Neither tool uses mouse input or desktop screenshots.
- cad_query returns small pages of layer records or objects. Query handles for exact readback. Use cad_help for syntax on demand. The default topic is batch.
- cad_plan accepts a source and ops array. It tests the plan with an aborted transaction, then retains it locally for 180 seconds. cad_commit uses the returned id and same source once. Session revisions, active space, units and write permissions must match. Selection operations resolve their handles locally and recheck them before submission. Any subsequent drawing switch, timeout or transport error warrants readback. Check cad_receipt and cad_query before planning further writes. Native receipts live in memory. The local SQLite journal retains summary records. A lost receipt is never proof that a write failed.
- cad_dxf creates a new file only. Use a blank source for mm, or supply an existing DXF and ops. cad_check flags duplicate candidates, possible annotation collisions, dimension text and pen overrides. cad_sheet writes a new monochrome PDF or SVG proof and rejects overflow. Print at actual size. Check against the AutoCAD plot before delivery.

## Example batches

New layer hierarchy and a dimensioned rectangle in WCS XY

    [{"op":"pens"},{"op":"rect","p":[0,0,1200,600],"layer":"A-MAIN"},{"op":"dim","p":[0,0,1200,0,0,-120],"layer":"A-DIMS"}]

Change only two existing layer weights, in hundredths of a millimetre

    [{"op":"weight","layer":"A-MAIN","weight":18},{"op":"weight","layer":"A-HATCH","weight":5}]

Copy the selected entities without listing their handles in chat

    [{"op":"copy","hs":"selection","dx":1500,"dy":0}]

Schematic material bands with thicknesses provided by the drafter

    [{"op":"pens"},{"op":"detail","p":[0,0,1500],"bands":[15,200,15],"patterns":["ANSI31","ANSI37","ANSI31"]}]

The pens recipe creates or updates A-HATCH 0.05, A-DETAIL 0.09, A-SECONDARY 0.13, A-MAIN 0.18, A-CUT 0.30, A-NOTE and A-DIMS 0.13 mm. Section1 and Section2 are protected. A live layer change does not rewrite entity overrides. Dimensions use the drawing's dimension style. Verify annotation size at the intended paper scale.

## Limits and test coverage

- Live reads run on the AutoCAD idle thread. Very large scans can pause the interface. Limit 1 million sampled segments, 10,000 expanded operations and under 4 MiB per live request. The pipe uses the Windows account identity. The 45-second service deadline cannot cancel an executing database transaction.
- Diagnostic strokes are sampled XY projections. They include lines, lightweight polylines, circles, arcs, ellipses and splines. They omit block contents, labels, hatches, display states, width and depth. Counts of repeated chords cannot authorize removal. Narrow bands with uneven spacing are also flagged. Some orthogonal and parallel noise may still be missed. Clusters under 96 strokes may be missed. Review boxes are suggestions, not classifications. The model interprets the crop. No image is submitted to a separate vision service.
- Exact LINE deduplication is opt-in on a new DXF only. It compares XYZ endpoints and stored attributes, skips protected layers and several metadata cases. It does not guarantee preservation of all associative relationships. Never use it blindly on linked geometry. Offline rewrites are subject to ezdxf format support. New drawings are R2018. Existing sources require DXF 2000 or later.
- Fillet creates two tangent segments and an arc from three points. Offset is limited to planar lines and circles. End trim and extension affect LINE only. Existing plain block references are supported. There is no general-purpose arbitrary command, live erase, automatic save, new block-definition editor or persistent undo journal.
- Proof sheets render model space only. No CTB/STB, xrefs, raster images, native layout publishing or guarantee of font substitution. Annotation checks are approximate bounding boxes for up to 2,000 annotations, reporting up to ten pairs. DXF readback compares audit status, handles, entity types, layers and requested weights. Inspect critical geometry separately.


## Local data and removal

The installed server lives under %LOCALAPPDATA%\UltraCad\0.4. Its SQLite cache stores layer and handle summaries and operation status. The plugin is under %APPDATA%\Autodesk\ApplicationPlugins\UltraCad.bundle. Images and text returned through MCP are visible to the client and model.

To revert, close both applications, move UltraCad.bundle out of ApplicationPlugins and restore the parked DraftBridge.disabled-* folder as DraftBridge.bundle. Restore the previous MCP sections from the printed Codex backup, preserving unrelated edits. The previous server files and journal are left intact.
