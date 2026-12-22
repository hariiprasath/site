# My Website

Static replica of [www.hariprasath.site](https://www.hariprasath.site), exported from Webflow.
There is no build step: serve this folder with any static host.

## Preview

```sh
python3 -m http.server 8000   # then open http://localhost:8000
```

Opening the HTML files directly from disk will not work fully, because browsers
block the Lottie animations from loading over `file://`.

## Layout

- `index.html`, `work/`, `play/`, `study/`: one folder per page
- `404.html`: not-found page (picked up automatically by most static hosts)
- `assets/`: images, CSS, Webflow runtime JS, Lottie files and PDFs
- `tools/mirror.py`: the script that generated all of this from the live site

## Hosting

- Pages use relative links, so page URLs need their trailing slash (`/work/`).
  Most static hosts redirect to it; on Vercel, set `"trailingSlash": true`.
- `404.html` uses root-absolute paths, so it needs the site at a domain root.

## Loaded from other services

Vimeo and Spotify embeds, Vimeo thumbnails, Google Fonts, Tiny Analytics, and
these libraries from public CDNs: GSAP, Typed.js, D3, lottie-player and
Finsweet CMS Filter.

## Re-syncing

`python3 tools/mirror.py` overwrites the pages and assets with whatever is on
the live domain. Use it only while that domain still points at Webflow.
