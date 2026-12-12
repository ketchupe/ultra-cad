param([ValidateSet(2025,2026,2027)][int]$Year=2025,[string]$Cad="C:\Program Files\Autodesk\AutoCAD $Year")
$ErrorActionPreference='Stop'
$version=if($Year -eq 2027){10}else{8}
$runtime=Get-ChildItem "$env:ProgramFiles\dotnet\shared\Microsoft.NETCore.App" -Directory -Filter "$version.*" | Sort-Object {[version]$_.Name} -Descending | Select-Object -First 1
if(!$runtime){throw "Missing .NET $version"}
$files=@(Get-ChildItem $runtime.FullName -Filter '*.dll' | Where-Object Name -Match '^(System(?!.*Native).*|mscorlib|netstandard)\.dll$' | ForEach-Object FullName)
$files+=@("acmgd","acdbmgd","accoremgd") | ForEach-Object { (Resolve-Path "$Cad\$_.dll").Path }
$desktop=Get-ChildItem "$env:ProgramFiles\dotnet\shared\Microsoft.WindowsDesktop.App" -Directory -Filter "$version.*" | Sort-Object {[version]$_.Name} -Descending | Select-Object -First 1
$files+=Join-Path $desktop.FullName 'System.Drawing.Common.dll'
$files+=@(Get-ChildItem $desktop.FullName -Filter "System.Private.Windows.*dll" | ForEach-Object FullName)
$refs=[Microsoft.CodeAnalysis.MetadataReference[]]@($files | ForEach-Object {[Microsoft.CodeAnalysis.MetadataReference]::CreateFromFile($_)})
$tree=foreach($name in "Bridge.cs","Drafting.cs"){[Microsoft.CodeAnalysis.CSharp.CSharpSyntaxTree]::ParseText([IO.File]::ReadAllText("$PSScriptRoot\$name"))}
$options=[Microsoft.CodeAnalysis.CSharp.CSharpCompilationOptions]::new([Microsoft.CodeAnalysis.OutputKind]::DynamicallyLinkedLibrary).WithOptimizationLevel([Microsoft.CodeAnalysis.OptimizationLevel]::Release)
$c=[Microsoft.CodeAnalysis.CSharp.CSharpCompilation]::Create("UltraCad$Year",[Microsoft.CodeAnalysis.SyntaxTree[]]@($tree),$refs,$options)
$stream=[IO.MemoryStream]::new()
$result=$c.Emit($stream)
$result.Diagnostics | ForEach-Object { $_.ToString() }
if(!$result.Success){throw 'Build failed'}
[IO.File]::WriteAllBytes("$PSScriptRoot\UltraCad$Year.dll",$stream.ToArray())
"Built UltraCad$Year.dll"


