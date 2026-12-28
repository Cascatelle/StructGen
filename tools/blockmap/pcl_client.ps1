#Requires -Version 5.1
# PCL CE 2.10.5 public single-file download entry. No launcher UI or account is needed.
param([Parameter(Mandatory=$true)][string]$Launcher)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$root = (Get-Location).Path
[Environment]::CurrentDirectory = $root
$asm = [Reflection.Assembly]::LoadFrom($Launcher)
if ($asm.GetName().Version.ToString() -ne '2.10.5.0' -or !$asm.GetType('PCL.ModNet', $true).GetMethod('NetDownloadByClient')) {
    throw 'Expected PCL CE 2.10.5.0 ModNet.NetDownloadByClient'
}
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
[Console]::WriteLine('READY')
while ($null -ne ($line = [Console]::ReadLine())) {
    try {
        $request = ConvertFrom-Json -InputObject $line
        $uri = [uri]$request.url
        if (!$uri.IsAbsoluteUri -or $uri.Scheme -ne 'https' -or $uri.Host -notin @('piston-meta.mojang.com', 'piston-data.mojang.com', 'launcher.mojang.com')) {
            throw 'Not a Mojang download URL'
        }
        if ($request.name -cnotmatch '^[a-f0-9]{32}\.part$') { throw 'Invalid temporary name' }
        $dest = [IO.Path]::Combine($root, $request.name)
        if ([IO.File]::Exists($dest)) { throw 'Temporary download must be new' }
        [PCL.ModNet]::NetDownloadByClient([string]$request.url, $dest, $false)
        [Console]::WriteLine('OK')
    } catch {
        $why = $_.Exception.GetBaseException().Message -replace '[\r\n]', ' '
        [Console]::WriteLine('ERROR ' + $why)
    }
}
