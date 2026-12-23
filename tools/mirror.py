#!/usr/bin/env python3
"""Mirror the published Webflow site into a self-contained static site.

Usage: python3 tools/mirror.py [output_dir]
Crawls from the sitemap plus every internal link, downloads every Webflow-hosted
asset (HTML, CSS, JS, JSON) and rewrites references to relative local paths.
Third-party embeds (YouTube, Vimeo, ...) are left pointing at their providers.
"""
import hashlib, html, json, os, posixpath, re, sys, time
import urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

ORIGIN = "https://www.hariprasath.site"
HOSTS = {"www.hariprasath.site", "hariprasath.site"}
SEEDS = ["/", "/work", "/play", "/study", "/work/lottiefiles", "/work/wagmeet",
         "/work/infeedo", "/work/naruvi", "/404"]
OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
ASSET_HOSTS = (r"cdn\.prod\.website-files\.com|uploads-ssl\.webflow\.com|"
               r"assets\.website-files\.com|assets-global\.website-files\.com|"
               r"d3e54v103j8qbb\.cloudfront\.net")
ASSET_RE = re.compile(r"(?:https?:)?//(?:" + ASSET_HOSTS + r")/[^\s\"'<>\\,&;`]+")
CSS_URL_RE = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)")

# The published site requests only weights 300-700 without italics, but its CSS
# also uses 200, 800 and italics, so request the full set instead.
FONT_FAMILIES = '["EB Garamond:regular,500,600,700,italic,500italic,600italic,700italic","Epilogue:200,300,regular,500,600,700,800,200italic,300italic,italic,500italic,600italic,700italic,800italic:latin,latin-ext","Big Shoulders Display:200,regular,500,600,700,800","Big Shoulders Text:200,regular,500,600,700,800","Crimson Pro:200,300,regular,500,600,700,800,900,200italic,300italic,italic,500italic,600italic,700italic,800italic,900italic","Crimson Text:regular,italic,600,600italic,700,700italic","IBM Plex Mono:100italic,200,200italic,300,300italic,regular,italic,500,500italic,600,600italic,700,700italic"]'

# Raw downloads are cached here so an interrupted run resumes where it stopped.
CACHE = os.environ.get("MIRROR_CACHE") or os.path.join(OUT, "_cache")

assets, used, failures = {}, set(), []


def fetch_asset(url):
    path = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest())
    if os.path.exists(path):
        with open(path, "rb") as f:
            return 200, url, f.read()
    status, final, body = fetch(url)
    if status == 200:
        os.makedirs(CACHE, exist_ok=True)
        with open(path + ".part", "wb") as f:
            f.write(body)
        os.replace(path + ".part", path)
    return status, final, body


def prefetch(texts):
    urls = {balance(u) for t in texts for u in ASSET_RE.findall(t)}
    urls = {("https:" + u if u.startswith("//") else u).split("#")[0] for u in urls}
    print("prefetching", len(urls))
    with ThreadPoolExecutor(12) as pool:
        for _ in pool.map(lambda u: fetch_asset(u)[0], sorted(urls)):
            pass


def fetch(url):
    parts = urllib.parse.urlsplit(url)
    url = urllib.parse.urlunsplit(parts._replace(
        path=urllib.parse.quote(parts.path, safe="/%()@:+,;=!$&'*~"), fragment=""))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 site-mirror"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.geturl(), r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                return e.code, url, e.read()
        except OSError:
            pass
        time.sleep(2 ** attempt)
    return 0, url, b""


def write(rel, data):
    path = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def balance(url):
    """Drop a trailing ')' that belongs to CSS url(...), keep 'name(1).png'."""
    while url.count(")") > url.count("("):
        i = url.rindex(")")
        url = url[:i]
    return url


def localise(url):
    """Download an asset once; return its site-relative path (None on failure)."""
    if url.startswith("//"):
        url = "https:" + url
    url = url.split("#")[0]
    if url in assets:
        return assets[url]
    path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", posixpath.basename(path)).strip("-")
    if not name or "." not in name:
        return None
    status, _, body = fetch_asset(url)
    if status != 200:
        failures.append((status, url))
        assets[url] = None
        return None
    ext = name.rsplit(".", 1)[1].lower()
    folder = {"css": "css", "js": "js", "json": "data", "lottie": "data",
              "woff": "fonts", "woff2": "fonts", "ttf": "fonts", "otf": "fonts",
              "mp4": "videos", "webm": "videos", "mov": "videos",
              "pdf": "files"}.get(ext, "images")
    if len(name) > 140:
        name = name[:120] + "." + ext
    rel = f"assets/{folder}/{name}"
    if rel.lower() in used:
        rel = f"assets/{folder}/{hashlib.sha1(url.encode()).hexdigest()[:8]}-{name}"
    used.add(rel.lower())
    assets[url] = rel
    if ext == "css":
        body = rewrite_css(body.decode("utf-8"), url, f"assets/{folder}").encode()
    elif ext in ("js", "json"):
        # Page scripts resolve URLs against the page, so use root-absolute here.
        body = rewrite_text(body.decode("utf-8"), None).encode()
    write(rel, body)
    print("  asset", rel, len(body))
    return rel


def ref(rel, base):
    return "/" + rel if base is None else posixpath.relpath(rel, base or ".")


def rewrite_text(text, base):
    def sub(m):
        url = balance(m.group(0))
        rel = localise(url)
        return (ref(rel, base) if rel else url) + m.group(0)[len(url):]
    return ASSET_RE.sub(sub, text)


def rewrite_css(text, css_url, base):
    def sub(m):
        target = m.group(2)
        if not target or target.startswith(("data:", "#")):
            return m.group(0)
        full = urllib.parse.urljoin(css_url, target)
        if not re.match(r"https?://(?:" + ASSET_HOSTS + ")/", full):
            return m.group(0)
        rel = localise(full)
        return f'url("{ref(rel, base)}")' if rel else m.group(0)
    return CSS_URL_RE.sub(sub, text)


def page_path(href, current):
    """Normalise an href to an internal page path, or None."""
    u = urllib.parse.urlsplit(urllib.parse.urljoin(ORIGIN + current, html.unescape(href)))
    if u.scheme not in ("http", "https") or u.netloc not in HOSTS:
        return None
    p = u.path.rstrip("/") or "/"
    return None if re.search(r"\.(xml|txt|pdf|png|jpe?g|svg)$", p, re.I) else p


def main():
    queue, seen, pages, dead = list(SEEDS), set(), {}, []
    status, _, body = fetch(ORIGIN + "/sitemap.xml")
    print("sitemap", status)
    if status == 200:
        queue += [p for p in (page_path(l, "/") for l in
                  re.findall(r"<loc>(.*?)</loc>", body.decode())) if p]
    while queue:
        p = queue.pop(0)
        if p in seen:
            continue
        seen.add(p)
        status, final, body = fetch(ORIGIN + p)
        print("page", status, p, "->", final)
        if status == 200 or p == "/404":
            pages[p] = body.decode("utf-8")
            queue += [q for q in (page_path(h, p) for h in
                      re.findall(r'<a\b[^>]*?\bhref="([^"]*)"', pages[p])) if q]
        else:
            dead.append((status, p))

    prefetch(pages.values())
    for p, text in pages.items():
        if p == "/404":
            out, base = "404.html", None      # served at any depth
        else:
            base = p.strip("/")
            out = posixpath.join(base, "index.html") if base else "index.html"
        # Rewritten files no longer match their hashes; nothing is cross-origin now.
        text = re.sub(r'\s(?:integrity|crossorigin)="[^"]*"', "", text)
        text = re.sub(r'<link href="https://cdn\.prod\.website-files\.com" rel="preconnect"/>', "", text)
        text = re.sub(r'families:\s*\[[^\]]*\]', lambda _: 'families: ' + FONT_FAMILIES, text)
        text = rewrite_text(text, base)

        def link(m):
            q = page_path(m.group(2), p)
            if not m.group(2) or m.group(2).startswith("#") or q not in pages:
                return m.group(0)
            frag = urllib.parse.urlsplit(m.group(2)).fragment
            if base is None:
                target = q if q == "/" else q + "/"
            else:
                target = posixpath.relpath(q.strip("/") or ".", base or ".") + "/"
            return m.group(1) + target + ("#" + frag if frag else "") + '"'
        text = re.sub(r'(<a\b[^>]*?\bhref=")([^"]*)"', link, text)
        write(out, text.encode())
    print(json.dumps({"pages": sorted(pages), "dead_links": dead,
                      "assets": sum(v is not None for v in assets.values()),
                      "failed_assets": failures}, indent=1))


main()
