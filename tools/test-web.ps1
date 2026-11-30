# Runs TUF's own web search and page reading directly and records what happens.
$log = Join-Path $PSScriptRoot 'web-test-log.txt'
$python = Join-Path $env:LOCALAPPDATA 'TUF\venv\Scripts\python.exe'
$backend = Join-Path $env:ProgramFiles 'TUF\backend'
$env:PYTHONUTF8 = '1'
$code = @'
import sys, time, socket, urllib.parse
sys.path.insert(0, sys.argv[1])
out = sys.argv[2]
import web
for host in ("github.com", "ollama.com", "www.python.org", "duckduckgo.com", "html.duckduckgo.com", "www.bing.com"):
    try:
        print("DNS", host, sorted({i[4][0] for i in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)}))
    except OSError as exc:
        print("DNS", host, "failed", exc)
q = "latest ollama version"
try:
    final, kind, page = web.fetch("https://html.duckduckgo.com/html/", data=urllib.parse.urlencode({"q": q}).encode())
    open(out + "\\ddg.html", "w", encoding="utf-8").write(page)
    print("DDG", final, len(page), [r["url"][:60] for r in web.parse_duckduckgo(page)[:5]])
except Exception as exc:
    print("DDG failed", exc)
try:
    final, kind, page = web.fetch("https://www.bing.com/search?setlang=en&q=" + urllib.parse.quote_plus(q))
    open(out + "\\bing.html", "w", encoding="utf-8").write(page)
    print("BING", final, len(page), [r["url"][:60] for r in web.parse_bing(page)[:5]])
except Exception as exc:
    print("BING failed", exc)
'@
$code | & $python - $backend $PSScriptRoot *> $log
Start-Sleep -Seconds 2
