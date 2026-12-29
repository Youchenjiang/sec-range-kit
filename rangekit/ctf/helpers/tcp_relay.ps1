# One-shot TCP relay with a log: WSL client -> this Windows PC -> challenge host.
# Use it when Windows reaches the challenge host (for example over a VPN) and WSL does not, or when a remote
# hangs and you need to see which side stopped sending.
#
# It accepts ONE connection, opens ONE upstream connection, copies bytes both ways and exits, so it cannot
# use up more attempts than you started. In -LogDir it writes:
#   relay_<time>.log       time, direction, size and running total of every chunk
#   relay_<time>.up.bin    raw bytes client -> server (may hold your answers or tokens: do not share)
#   relay_<time>.down.bin  raw bytes server -> client
#
# usage: powershell -ExecutionPolicy Bypass -File tcp_relay.ps1 -UpHost <host> -UpPort <port>
#        then in WSL: nc <address it prints> <port it prints>
param(
    [Parameter(Mandatory = $true)][string]$UpHost,
    [Parameter(Mandatory = $true)][ValidateRange(1, 65535)][int]$UpPort,
    [ValidateRange(-1, 65535)][int]$ListenPort = -1,  # -1: same as UpPort; 0: any free port
    [string]$ListenAddr = '',                         # default: this PC's address on the WSL network only
    [string]$LogDir = (Get-Location).Path,
    [ValidateRange(0, 65536)][int]$Chunk = 0,         # split client data into pieces of this size; 0: off
    [ValidateRange(0, 3600)][int]$MaxRt = 120         # Windows: seconds to keep resending over a lossy path; 0: system default
)
$ErrorActionPreference = 'Stop'
if ($ListenPort -lt 0) { $ListenPort = $UpPort }
if (-not $ListenAddr) {
    $ListenAddr = Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -like 'vEthernet (WSL*' } |
        Select-Object -First 1 -ExpandProperty IPAddress
}
if (-not $ListenAddr) { throw 'No WSL network address found (is WSL running, in NAT mode?). Pass -ListenAddr.' }
$LogDir = (Resolve-Path -LiteralPath $LogDir).Path

Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Net.Sockets;
using System.Threading;

public static class CtfTcpRelay {
    static readonly object Gate = new object();
    static StreamWriter log;

    static void Log(string text) {
        lock (Gate) {
            string line = DateTime.Now.ToString("HH:mm:ss.fff") + " " + text;
            log.WriteLine(line); log.Flush(); Console.WriteLine(line);
        }
    }

    static void Pump(Socket from, Socket to, string name, string rawPath, int chunk) {
        byte[] buf = new byte[65536];
        long total = 0;
        using (FileStream raw = new FileStream(rawPath, FileMode.Create)) {
            try {
                while (true) {
                    int n = from.Receive(buf);
                    if (n == 0) { Log(name + " EOF after " + total + " bytes"); break; }
                    total += n;
                    raw.Write(buf, 0, n); raw.Flush();
                    int step = chunk > 0 ? chunk : n;
                    for (int off = 0; off < n; off += step) {
                        if (off > 0) Thread.Sleep(15);
                        int end = Math.Min(off + step, n), pos = off;
                        while (pos < end) pos += to.Send(buf, pos, end - pos, SocketFlags.None);
                    }
                    Log(name + " " + n + " bytes (total " + total + ")" + (buf[n - 1] == 10 ? " ends-with-LF" : ""));
                }
            } catch (SocketException e) {
                Log(name + " stopped after " + total + " bytes: " + e.SocketErrorCode);
            } catch (ObjectDisposedException) {
                Log(name + " closed after " + total + " bytes");
            }
        }
        try { to.Shutdown(SocketShutdown.Send); } catch (Exception) { }
    }

    public static void Run(Socket client, Socket server, string basePath, int chunk) {
        using (log = new StreamWriter(basePath + ".log")) {
            client.NoDelay = true; server.NoDelay = true;
            Log("start");
            Thread up = new Thread(() => Pump(client, server, "UP", basePath + ".up.bin", chunk));
            Thread down = new Thread(() => Pump(server, client, "DOWN", basePath + ".down.bin", 0));
            up.Start(); down.Start();
            down.Join();
            // The server is done. Give the client a moment, then close both so that the UP thread always ends.
            if (!up.Join(2000)) { client.Close(); server.Close(); up.Join(); }
            Log("end");
        }
    }
}
'@

$base = Join-Path $LogDir ('relay_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
$client = $null
$server = $null
$listener = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Parse($ListenAddr), $ListenPort)
try {
    $listener.Start(1)
    Write-Host "listening on $($listener.LocalEndpoint) -> ${UpHost}:$UpPort (one connection); log: $base.log"
    # Poll, so that Ctrl+C works while waiting.
    while (-not $listener.Pending()) { Start-Sleep -Milliseconds 100 }
    $client = $listener.AcceptTcpClient()
    $listener.Stop()
    Write-Host 'client connected; connecting upstream'
    $server = New-Object Net.Sockets.TcpClient
    if ($MaxRt -gt 0 -and [Environment]::OSVersion.Platform -eq 'Win32NT') {
        # TCP_MAXRT = 5: without it Windows gives up after a short run of unanswered resends.
        $server.Client.SetSocketOption([Net.Sockets.SocketOptionLevel]::Tcp, [Net.Sockets.SocketOptionName]5, $MaxRt)
    }
    $server.Connect($UpHost, $UpPort)
    Write-Host 'upstream connected'
    [CtfTcpRelay]::Run($client.Client, $server.Client, $base, $Chunk)
} finally {
    $listener.Stop()
    if ($server) { $server.Close() }
    if ($client) { $client.Close() }
}
