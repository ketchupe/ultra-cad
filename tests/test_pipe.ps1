# Exercise production C# transport with a deterministic fake CAD thread.
$ErrorActionPreference='Stop'
$src=Get-Content "$PSScriptRoot\..\native\Bridge.cs" -Raw
$serve=$src.Substring($src.IndexOf('    async Task Serve()'),$src.IndexOf('    void OnIdle')-$src.IndexOf('    async Task Serve()'))
$pre=$src.Substring(0,$src.IndexOf('using Autodesk.'))+' public class MockUltraCad { '+
    $src.Substring($src.IndexOf('readonly CancellationTokenSource'),$src.IndexOf('public void Initialize()')-$src.IndexOf('readonly CancellationTokenSource'))+
    'public void Start() { _=Task.Run(Serve); }
    public void Stop() {stop.Cancel();}
    public int Read() {
        if(!queue.TryDequeue(out var job)) return 0;
        var h=Encoding.UTF8.GetBytes("{\"segments\":30000}\n");
        var data=new byte[960000+h.Length];
        h.CopyTo(data,0);
        job.reply.SetResult(data);
        return job.request.Length;
    }'
Add-Type -TypeDefinition ($pre+[Environment]::NewLine+$serve+'}')
$mock=[MockUltraCad]::new()
$mock.Start()
try{
    $python=if($env:ULTRA_PYTHON){$env:ULTRA_PYTHON}else{"python.exe"}
    $code="import draft; m,v=draft.exchange($PID,'a'*524288); assert v.shape==(30000,4) and not v.any()"
    $p=Start-Process -FilePath $python -WorkingDirectory "$PSScriptRoot\..\server" -ArgumentList @('-B','-c',('"' + $code + '"')) -WindowStyle Hidden -PassThru
    $timer=[diagnostics.stopwatch]::StartNew()
    $length=0
    while(!$p.HasExited -and $timer.Elapsed.TotalSeconds -lt 60){
        $length+=$mock.Read()
        Start-Sleep -Milliseconds 20
    }
    if(!$p.HasExited -or $p.ExitCode -ne 0 -or $length -ne 524288){throw "Mock transport failed. Request length $length"}
    "Transport PASS. 512 KiB request and 30,000 segments."
}finally{$mock.Stop()}
