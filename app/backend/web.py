"""Web search and page reading without opening a browser (fast and light on memory).

Only public web pages are fetched: addresses on this PC or the home network are refused, so
a web page can't make TUF poke at local services. Pages that need JavaScript or a sign-in
still need TUF's browser (browser_open / browser_read).
"""

import base64
import html
import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
         "Chrome/131.0.0.0 Safari/537.36")
MAX_BYTES = 2_000_000
TAG = re.compile(r"<[^>]+>")


class WebError(Exception):
    pass


def _clean(fragment: str) -> str:
    return " ".join(html.unescape(TAG.sub(" ", fragment or "")).split())


NAT64 = ipaddress.ip_network("64:ff9b::/96")
LOCAL_V4 = [ipaddress.ip_network(n) for n in ("0.0.0.0/8", "10.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16",
                                              "172.16.0.0/12", "192.168.0.0/16", "224.0.0.0/3")]
LOCAL_V6 = [ipaddress.ip_network(n) for n in ("::/128", "::1/128", "fc00::/7", "fe80::/10", "ff00::/8")]


def is_local(address: str) -> bool:
    """True for this PC and the home network. NAT64 addresses (64:ff9b::a.b.c.d, used by many
    Indian mobile and fibre networks) are judged by the IPv4 address inside them."""
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip in NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    networks = LOCAL_V4 if ip.version == 4 else LOCAL_V6
    return any(ip in network for network in networks)


def check_public(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise WebError("Only http and https web addresses can be read.")
    host = parts.hostname
    if "." not in host and ":" not in host:
        raise WebError("Only public web sites can be read.")
    try:
        infos = socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise WebError(f"Couldn't find the site {host}. Check the address or the internet connection.") from exc
    for info in infos:
        if is_local(info[4][0]):
            raise WebError("Addresses on this PC or the home network can't be read.")
    return url


class _NoPrivateRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_NoPrivateRedirects())


def fetch(url: str, data: bytes | None = None, timeout: float = 20) -> tuple:
    """Returns (final_url, content_type, text)."""
    check_public(url)
    request = urllib.request.Request(url, data=data, headers={
        "User-Agent": AGENT, "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
        "Accept-Language": "en-IN,en;q=0.9"})
    try:
        with _opener.open(request, timeout=timeout) as response:
            kind = response.headers.get_content_type() or ""
            charset = response.headers.get_content_charset() or ""
            raw = response.read(MAX_BYTES + 1)
            final = response.geturl()
    except urllib.error.HTTPError as exc:
        raise WebError(f"The site answered with error {exc.code}.") from exc
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise WebError(f"Couldn't open the page ({reason}).") from exc
    if not charset:
        match = re.search(rb"charset=[\"']?([\w-]+)", raw[:4000], re.I)
        charset = match.group(1).decode("ascii", "ignore") if match else "utf-8"
    try:
        text = raw[:MAX_BYTES].decode(charset, "replace")
    except LookupError:
        text = raw[:MAX_BYTES].decode("utf-8", "replace")
    return final, kind, text


# ----- search -----
def _ddg_link(href: str) -> str:
    href = html.unescape(href)
    if href.startswith("//"):
        href = "https:" + href
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(href).query)
    return query.get("uddg", [href])[0]


def parse_duckduckgo(page: str) -> list:
    results = []
    for block in re.split(r'<div class="result[ "]', page)[1:]:
        if "result--ad" in block[:200]:
            continue
        link = re.search(r'<a[^>]*class="result__a"[^>]*>', block)
        if not link:
            continue
        href = re.search(r'href="([^"]+)"', link.group(0))
        title = re.search(r'class="result__a"[^>]*>(.*?)</a>', block, re.S)
        snippet = re.search(r'class="result__snippet"[^>]*>(.*?)</(?:a|div|td)>', block, re.S)
        if href and title:
            url = _ddg_link(href.group(1))
            if url.startswith("http") and "duckduckgo.com/y.js" not in url:
                results.append({"title": _clean(title.group(1)), "url": url,
                                "snippet": _clean(snippet.group(1)) if snippet else ""})
    return results


def _bing_link(href: str) -> str:
    href = html.unescape(href)
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(href).query)
    target = query.get("u", [""])[0]
    if "bing.com/ck/" in href and target.startswith("a1"):
        try:
            encoded = target[2:]
            return base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return href
    return href


def parse_bing(page: str) -> list:
    results = []
    for block in re.split(r'<li class="b_algo', page)[1:]:
        link = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not link:
            continue
        snippet = re.search(r'<p[^>]*>(.*?)</p>', block, re.S)
        url = _bing_link(link.group(1))
        if url.startswith("http"):
            results.append({"title": _clean(link.group(2)), "url": url,
                            "snippet": _clean(snippet.group(1)) if snippet else ""})
    return results


STOP = {"what", "which", "when", "where", "about", "with", "from", "that", "this", "latest", "today", "current",
        "best", "does", "have", "show", "tell", "find", "search", "into", "your", "there", "their", "will", "should"}


def relevant(query: str, results: list) -> bool:
    """Search engines sometimes answer scripts with unrelated pages; check the results mention the query."""
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 3 and w not in STOP]
    if not words:
        return bool(results)
    hits = sum(1 for r in results if any(w in (r["title"] + " " + r["snippet"] + " " + r["url"]).lower() for w in words))
    return hits >= min(2, len(results))


def search(query: str, limit: int = 8) -> list:
    """Top web results as [{"title", "url", "snippet"}] (DuckDuckGo, then Bing)."""
    problem = "no results"
    try:
        _, _, page = fetch("https://html.duckduckgo.com/html/", data=urllib.parse.urlencode({"q": query}).encode())
        results = parse_duckduckgo(page)
        if results and relevant(query, results):
            return results[:limit]
        problem = "unrelated results" if results else problem
    except WebError as exc:
        problem = str(exc)
    try:
        _, _, page = fetch("https://www.bing.com/search?setlang=en&q=" + urllib.parse.quote_plus(query))
        results = parse_bing(page)
        if results and relevant(query, results):
            return results[:limit]
        problem = "unrelated results" if results else problem
    except WebError as exc:
        problem = str(exc)
    raise WebError(f"The web search didn't work ({problem}).")


# ----- reading pages -----
class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "iframe", "head", "nav", "footer", "form"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article",
             "header", "blockquote", "pre", "table", "ul", "ol", "dd", "dt", "hr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.title, self.skip, self.in_title = [], "", 0, False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")
        if tag in ("h1", "h2", "h3") and not self.skip:
            self.parts.append("# ")
        if tag == "li" and not self.skip:
            self.parts.append("- ")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag in ("br", "hr"):
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)


def page_text(page: str) -> tuple:
    parser = _Text()
    try:
        parser.feed(page)
        parser.close()
    except (AssertionError, ValueError):
        pass
    lines = [" ".join(line.split()) for line in "".join(parser.parts).splitlines()]
    text = "\n".join(line for line in lines if line and line != "-" and line != "#")
    return " ".join(parser.title.split()), re.sub(r"\n{3,}", "\n\n", text)


def read(url: str) -> dict:
    """{"title", "url", "text"} of a public web page."""
    final, kind, body = fetch(url)
    if "html" in kind or body.lstrip()[:200].lower().startswith(("<!doctype", "<html")):
        title, text = page_text(body)
    elif kind.startswith("text/") or kind in ("application/json", "application/xml"):
        title, text = "", body
    else:
        raise WebError(f"That address is a file ({kind or 'unknown type'}), not a web page. Use browser_open to download it.")
    if len(text.strip()) < 200:
        text += "\n\n(Very little text: the page may need JavaScript or a sign-in. Try browser_open and browser_read.)"
    return {"title": title, "url": final, "text": text}
