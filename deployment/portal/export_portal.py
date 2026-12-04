#!/usr/bin/env python3
"""Export the Self-Driving Car project from projects.betabox.com into a static,
offline portal that the car serves at /project/.

projects.betabox.com is a WordPress site (theme "beatbox"). Step text comes from
the public REST API (/wp-json/wp/v2/posts); section order comes from each
section page, because the theme lists child steps there. Images, theme CSS,
logos and fonts are downloaded so the portal makes no network calls.

Usage (run on any machine with internet access, from the repo root):

    python3 deployment/portal/export_portal.py                    # refresh site/ (no videos)
    python3 deployment/portal/export_portal.py --videos download  # also fetch original mp4s
    python3 deployment/portal/export_portal.py --videos transcode # fetch and re-encode to 720p

Videos are written to site/media/video/, which git ignores. install.sh copies
site/ to /opt/betabox/portal.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

PORTAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = PORTAL_DIR.parents[1]
SITE = "https://projects.betabox.com"
USER_AGENT = "betabox-portal-export/1.0"
MAX_IMAGE_WIDTH = 1024

FONT_FILES = {
    # Inter and Montserrat are SIL Open Font License fonts (Google Fonts, latin subset).
    "inter-latin.woff2": "https://fonts.gstatic.com/s/inter/v20/UcC73FwrK3iLTeHuS_nVMrMxCp50SjIa1ZL7.woff2",
    "montserrat-latin.woff2": "https://fonts.gstatic.com/s/montserrat/v31/JTUSjIg1_i6t8kCHKm459Wlhyw.woff2",
}
BOOTSTRAP_CSS = "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css"
THEME = f"{SITE}/wp-content/themes/beatbox/assets"
THEME_IMAGES = (
    "logo-Icon.svg",
    "arrow-left.svg",
    "arrow-right.svg",
    "logo-footer.svg",
    "expend.svg",
    "user-robot.svg",
)
SITE_LOGO = f"{SITE}/wp-content/uploads/2025/06/logo.svg"


# ---------------------------------------------------------------- fetching


class Fetcher:
    def __init__(self, store: Path | None) -> None:
        self.store = store

    def _path(self, url: str) -> Path | None:
        if self.store is None:
            return None
        return self.store / hashlib.sha256(url.encode()).hexdigest()[:32]

    def get(self, url: str) -> bytes:
        cached = self._path(url)
        if cached is not None and cached.exists():
            return cached.read_bytes()
        quoted = urllib.parse.quote(url, safe=":/?&=%#,+@~")
        request = urllib.request.Request(quoted, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=120) as response:
            data = response.read()
        if cached is not None:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(data)
        return data

    def json(self, url: str) -> object:
        return json.loads(self.get(url))

    def download(self, url: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        quoted = urllib.parse.quote(url, safe=":/?&=%#,+@~")
        tmp = dest.with_suffix(dest.suffix + ".part")
        request = urllib.request.Request(quoted, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=600) as response, tmp.open("wb") as out:
            shutil.copyfileobj(response, out, 1 << 20)
        tmp.rename(dest)


# ---------------------------------------------------------------- model


@dataclass
class Step:
    slug: str
    title: str
    html: str
    modified: str
    number: int


@dataclass
class Section:
    slug: str
    title: str
    tagline: str
    image: str | None
    steps: list[Step] = field(default_factory=list)


def text(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", value)).strip()


def safe_name(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9.]+", "-", name).strip("-").lower()
    return re.sub(r"-+", "-", stem)


# ---------------------------------------------------------------- export


class Exporter:
    def __init__(self, out: Path, fetcher: Fetcher, links: dict) -> None:
        self.out = out
        self.fetch = fetcher
        self.links = links
        self.images: dict[str, str] = {}
        self.videos: dict[str, dict[str, str]] = {}
        self.step_slugs: set[str] = set()
        self.block_styles: dict[str, str] = {}

    def collect_block_styles(self, page: str) -> None:
        """Keep the WordPress block styles each live page prints inline in <head>."""
        head = page[: page.find("<body")]
        for style_id, css in re.findall(r'<style id="([^"]+)"[^>]*>(.*?)</style>', head, re.S):
            if "emoji" not in style_id and style_id not in self.block_styles:
                self.block_styles[style_id] = css.strip()

    # -- source

    def load_sections(self) -> list[Section]:
        posts = self.fetch.json(f"{SITE}/wp-json/wp/v2/posts?per_page=100")
        assert isinstance(posts, list)
        by_slug = {post["slug"]: post for post in posts}
        sections: list[Section] = []
        for section_slug in self.links["project"]["sections"]:
            page = self.fetch.get(f"{SITE}/{section_slug}/").decode("utf-8")
            hub = by_slug[section_slug]
            image_match = re.search(
                r'<div class="mb-4">\s*<img src="([^"]+)"', page
            )
            section = Section(
                slug=section_slug,
                title=text(hub["title"]["rendered"]),
                tagline=text(hub["content"]["rendered"]),
                image=image_match.group(1) if image_match else None,
            )
            child_slugs = re.findall(
                r'<li>\s*<a href="' + re.escape(SITE) + r'/([^/"]+)/"', page
            )
            for number, slug in enumerate(child_slugs, start=1):
                post = by_slug[slug]
                self.collect_block_styles(self.fetch.get(f"{SITE}/{slug}/").decode("utf-8"))
                section.steps.append(
                    Step(
                        slug=slug,
                        title=text(post["title"]["rendered"]),
                        html=post["content"]["rendered"],
                        modified=post["modified"],
                        number=number,
                    )
                )
                self.step_slugs.add(slug)
            self.step_slugs.add(section_slug)
            sections.append(section)
        return sections

    # -- media

    def local_image(self, url: str) -> str:
        if url in self.images:
            return self.images[url]
        parsed = urllib.parse.urlparse(url)
        parts = parsed.path.split("/uploads/")[-1].split("/")
        name = safe_name("-".join(parts))
        rel = f"media/img/{name}"
        dest = self.out / rel
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(self.fetch.get(url))
        self.images[url] = rel
        return rel

    @staticmethod
    def best_source(tag: str) -> str:
        src = re.search(r'\ssrc="([^"]+)"', tag)
        best = src.group(1) if src else ""
        srcset = re.search(r'\ssrcset="([^"]+)"', tag)
        if srcset:
            choices = []
            for item in srcset.group(1).split(","):
                bits = item.strip().split()
                if len(bits) == 2 and bits[1].endswith("w"):
                    choices.append((int(bits[1][:-1]), bits[0]))
            fitting = [c for c in choices if c[0] <= MAX_IMAGE_WIDTH]
            if fitting:
                best = max(fitting)[1]
            elif choices:
                best = min(choices)[1]
        return best

    def rewrite_img(self, match: re.Match[str]) -> str:
        tag = match.group(0)
        url = self.best_source(tag)
        if not url.startswith(SITE):
            return ""
        local = self.local_image(url)
        tag = re.sub(r'\s(srcset|sizes)="[^"]*"', "", tag)
        tag = re.sub(r'\ssrc="[^"]*"', f' src="{local}"', tag)
        if "loading=" not in tag:
            tag = tag.replace("<img", '<img loading="lazy"', 1)
        return tag

    def rewrite_video(self, match: re.Match[str]) -> str:
        block = match.group(0)
        src = re.search(r'<presto-player[^>]*?\ssrc="([^"]+)"', block, re.S)
        title = re.search(r'media-title="([^"]*)"', block)
        if not src:
            return ""
        url = html.unescape(src.group(1))
        name = safe_name(Path(urllib.parse.urlparse(url).path).name)
        rel = f"media/video/{name}"
        label = html.unescape(title.group(1)) if title else name
        self.videos[url] = {"file": rel, "title": label}
        return (
            '<figure class="wp-block-video portal-video">'
            f'<video controls preload="metadata" playsinline src="{rel}"></video>'
            f"<figcaption>{html.escape(label)}</figcaption></figure>"
        )

    def rewrite_link(self, match: re.Match[str]) -> str:
        quote, url = match.group(1), html.unescape(match.group(2))
        url = re.sub(r"^http://projects\.betabox\.com", SITE, url)
        step = re.fullmatch(re.escape(SITE) + r"/([^/?#]+)/?(#.*)?", url)
        if step and step.group(1) in self.step_slugs:
            return f"href={quote}{step.group(1)}.html{step.group(2) or ''}{quote}"
        if re.match(r"https?://10\.42\.0\.1:8000", url):
            return f'href={quote}/hub/{quote} target="_blank"'
        if url.startswith(f"{SITE}/wp-content/uploads/") and re.search(
            r"\.(png|jpe?g|gif|webp|svg)$", url, re.I
        ):
            return f"href={quote}{self.local_image(url)}{quote}"
        if url.startswith("http"):
            return (
                f"href={quote}{html.escape(url)}{quote} target=\"_blank\" rel=\"noopener\" "
                'class="needs-internet" title="Needs an internet connection"'
            )
        return match.group(0)

    def transform(self, content: str) -> str:
        content = re.sub(
            r"(?:<!--presto-player:[^>]*-->)?<figure class=\"wp-block-video presto-block-video.*?</figure>",
            self.rewrite_video,
            content,
            flags=re.S,
        )
        content = re.sub(r"<img\b[^>]*>", self.rewrite_img, content)
        content = re.sub(r'href=(["\'])(.*?)\1', self.rewrite_link, content)
        content = re.sub(r"<script\b.*?</script>", "", content, flags=re.S)
        return content

    # -- car panel

    def car_panel(self, slug: str) -> str:
        entry = self.links["steps"].get(slug)
        if not entry:
            return ""
        buttons = []
        for notebook in entry.get("notebooks", []):
            label = notebook_title(notebook)
            href = "/hub/user-redirect/lab/tree/curriculum/" + urllib.parse.quote(notebook)
            buttons.append(
                f'<a class="btn btn-primary car-btn" target="_blank" rel="noopener" '
                f'data-car-tool="notebook" href="{href}">Open notebook: {html.escape(label)}</a>'
            )
        for tool in entry.get("tools", []):
            spec = self.links["tools"][tool]
            buttons.append(
                f'<a class="btn btn-outline-primary car-btn" target="_blank" rel="noopener" '
                f'data-car-tool="{tool}" href="{spec["href"]}">{html.escape(spec["label"])}</a>'
            )
        note = entry.get("note", "")
        check = entry.get("check")
        check_html = (
            f'<section class="car-check" data-check="{check}" data-step-slug="{slug}">'
            "<p>Loading the live check from your car…</p></section>"
            if check
            else ""
        )
        return (
            '<aside class="car-panel" aria-label="On your car">'
            '<h2 class="car-panel-title">On your car</h2>'
            + (f"<p>{html.escape(note)}</p>" if note else "")
            + (f'<div class="car-buttons">{"".join(buttons)}</div>' if buttons else "")
            + "</aside>"
            + check_html
        )

    # -- pages

    def write(self, rel: str, body: str) -> None:
        dest = self.out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(body, encoding="utf-8")

    def export(self, sections: list[Section]) -> None:
        self.copy_assets()
        flat = [(section, step) for section in sections for step in section.steps]
        for section in sections:
            if section.image:
                section.image = self.local_image(section.image)
            self.write(f"{section.slug}.html", section_page(section))
            for step in section.steps:
                step.html = self.transform(step.html)
        for index, (section, step) in enumerate(flat):
            siblings = section.steps
            position = siblings.index(step)
            previous = siblings[position - 1] if position > 0 else None
            following = siblings[position + 1] if position + 1 < len(siblings) else None
            self.write(
                f"{step.slug}.html",
                step_page(section, step, previous, following, self.car_panel(step.slug)),
            )
        hero = self.local_image(
            f"{SITE}/wp-content/uploads/2025/12/ad9c53b2-4841-41b5-a9e9-941038d46b63-1024x725.png"
        )
        self.write("index.html", home_page(sections, hero))
        self.write("notebooks.html", notebooks_page())
        manifest = {
            "source": self.links["project"]["source"],
            "exported_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "sections": [
                {
                    "slug": s.slug,
                    "title": s.title,
                    "steps": [{"slug": t.slug, "title": t.title, "modified": t.modified} for t in s.steps],
                }
                for s in sections
            ],
            "videos": [{"source": url, **info} for url, info in self.videos.items()],
        }
        self.write("manifest.json", json.dumps(manifest, indent=2) + "\n")

    def copy_assets(self) -> None:
        assets = self.out / "assets"
        (assets / "img").mkdir(parents=True, exist_ok=True)
        (assets / "fonts").mkdir(parents=True, exist_ok=True)
        (assets / "bootstrap.min.css").write_bytes(self.fetch.get(BOOTSTRAP_CSS))
        theme_css = self.fetch.get(f"{THEME}/css/style.css").decode("utf-8")
        (assets / "theme.css").write_text(
            "/* projects.betabox.com theme stylesheet (beatbox), copied by export_portal.py */\n"
            + theme_css.replace("../img/", "img/"),
            encoding="utf-8",
        )
        for name in THEME_IMAGES:
            (assets / "img" / name).write_bytes(self.fetch.get(f"{THEME}/img/{name}"))
        (assets / "img" / "logo.svg").write_bytes(self.fetch.get(SITE_LOGO))
        for name, url in FONT_FILES.items():
            (assets / "fonts" / name).write_bytes(self.fetch.get(url))
        (assets / "wp-blocks.css").write_text(
            "".join(f"/* {key} */\n{css}\n" for key, css in self.block_styles.items()),
            encoding="utf-8",
        )
        for name in ("portal.css", "portal.js", "portal-checks.js", "fonts.css"):
            shutil.copy2(PORTAL_DIR / "static" / name, assets / name)


# ---------------------------------------------------------------- videos


def fetch_videos(out: Path, fetcher: Fetcher, mode: str, source_dir: Path | None) -> None:
    manifest = json.loads((out / "manifest.json").read_text())
    for video in manifest["videos"]:
        dest = out / video["file"]
        if dest.exists():
            continue
        name = Path(urllib.parse.urlparse(video["source"]).path).name
        if source_dir is not None and (source_dir / name).exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_dir / name, dest)
            print(f"copied {name}")
            continue
        if mode == "skip":
            continue
        raw = dest.with_name(dest.stem + ".source.mp4")
        print(f"downloading {name}")
        fetcher.download(video["source"], raw)
        if mode == "transcode":
            subprocess.run(
                [
                    "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(raw),
                    "-vf", "scale=-2:'min(720,ih)'", "-c:v", "libx264", "-preset", "faster",
                    "-crf", "27", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
                    "-movflags", "+faststart", str(dest),
                ],
                check=True,
            )
            raw.unlink()
        else:
            raw.rename(dest)


# ---------------------------------------------------------------- templates


def notebook_title(path: str) -> str:
    notebook = REPO_ROOT / "curriculum" / path
    try:
        cells = json.loads(notebook.read_text())["cells"]
        first = "".join(cells[0]["source"]).splitlines()[0]
    except (OSError, KeyError, IndexError, ValueError):
        return Path(path).stem
    title = first.lstrip("# ").strip()
    title = re.sub(r"^Unit \d+: Lesson (\d+) \| ", r"Lesson \1: ", title)
    unit = "Unit 1" if path.startswith("unit01") else "Unit 2"
    return f"{unit}, {title}"


CAR_BANNER = """
<div class="car-banner" role="status">
    <span class="car-dot" aria-hidden="true"></span>
    <strong>You're connected to your car.</strong>
    <span class="car-banner-text">This project runs from your car, so you can keep working without school Wi-Fi.</span>
    <nav class="car-banner-links" aria-label="Car tools">
        <a href="/" target="_blank" rel="noopener">Launchpad</a>
        <a href="/drive" target="_blank" rel="noopener">Manual Drive</a>
        <a href="/hub/" target="_blank" rel="noopener">JupyterLab</a>
    </nav>
</div>"""

HEAD = """<!DOCTYPE html>
<html lang="en-US">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{title} | Betabox Self-Driving Car</title>
    <link rel="stylesheet" href="assets/wp-blocks.css">
    <link rel="stylesheet" href="assets/bootstrap.min.css">
    <link rel="stylesheet" href="assets/fonts.css">
    <link rel="stylesheet" href="assets/theme.css">
    <link rel="stylesheet" href="assets/portal.css">
</head>
<body class="{body_class}">
"""

FOOT = """
<footer class="footer py-4 rounded">
    <div class="container">
        <div class="row">
            <div class="col"><img src="assets/img/logo-footer.svg" class="img-fluid" alt="Betabox"></div>
            <div class="col text-end text-light copy-text">BETABOX, INC | {year}</div>
        </div>
    </div>
</footer>
<script src="assets/portal.js"></script>
<script src="assets/portal-checks.js"></script>
</body>
</html>
"""


def site_header() -> str:
    return """
<header class="primary_bg rounded-top site-header">
    <div class="container"><div class="row"><div class="col text-center py-4">
        <a href="index.html" class="custom-logo-link" rel="home"><img src="assets/img/logo.svg" class="custom-logo" alt="Betabox"></a>
    </div></div></div>
</header>"""


def foot() -> str:
    return FOOT.format(year=dt.date.today().year)


def section_list(section: Section) -> str:
    items = "".join(
        f'<li data-step="{s.slug}"><a href="{s.slug}.html" class="text-decoration-none d-flex '
        f'justify-content-between align-items-center text-dark"><span>{html.escape(s.title)}</span>'
        '<span class="step-check" aria-hidden="true"></span></a></li>'
        for s in section.steps
    )
    return (
        '<h4 class="mb-3">Project Content &amp; Instructions</h4>'
        f'<ul><li class="first-child">introduction</li>{items}</ul>'
    )


def section_page(section: Section) -> str:
    image = (
        f'<div class="mb-4"><img src="{section.image}" alt="{html.escape(section.title)}" class="img-fluid"></div>'
        if section.image
        else ""
    )
    return (
        HEAD.format(title=html.escape(section.title), body_class="portal-section")
        + "<main>"
        + site_header()
        + CAR_BANNER
        + f"""
<div class="banner"><div class="container-fluid"><div class="row">
    <div class="col banner-text text-center py-5">
        <h1>{html.escape(section.title)}</h1>
        <p class="post-header-tagline">{html.escape(section.tagline)}</p>
        <div class="section-progress" data-section="{section.slug}"></div>
    </div>
</div></div></div>
<div class="container-fluid parent-post content-container">
    <article><div class="content-container">{image}
        <div class="inner-container">{section_list(section)}</div>
    </div></article>
</div>
</main>"""
        + foot()
    )


def step_page(
    section: Section,
    step: Step,
    previous: Step | None,
    following: Step | None,
    panel: str,
) -> str:
    sidebar = "".join(
        f'<li class="list-item" data-step="{s.slug}"><a class="{"active" if s.slug == step.slug else ""}" '
        f'href="{s.slug}.html"><span class="int">{s.number}.</span> '
        f'<span class="string">{html.escape(s.title)}</span></a></li>'
        for s in section.steps
    )
    prev_link = (
        f'<a href="{previous.slug}.html" class="btn btn-primary">← Previous Step</a>'
        if previous
        else f'<a href="{section.slug}.html" class="btn btn-primary">← Section Overview</a>'
    )
    next_link = (
        f'<a href="{following.slug}.html" class="btn btn-primary" data-next>Next Step →</a>'
        if following
        else '<a href="index.html" class="btn btn-primary" data-next>Finish Section →</a>'
    )
    return (
        HEAD.format(title=html.escape(step.title), body_class="portal-step")
        + f"""<main>{CAR_BANNER}
<div class="container-fluid child-post-wrapper"><div class="row">
<aside class="col-md-auto col-2 mb-4 mb-md-0">
    <div class="sidenav-header p-3 rounded-top">
        <h5 class="mb-0"><a href="index.html" class="sidenav-home" title="Project home"><img src="assets/img/logo-Icon.svg" alt=""></a><span class="string">Instruction Set</span>
        <span class="toggler" role="button" tabindex="0" aria-label="Collapse steps"><img src="assets/img/arrow-left.svg" alt=""></span></h5>
    </div>
    <ul>
        <li class="first-child list-item"><span class="int">&dash;</span> <span class="string">introduction</span></li>
        {sidebar}
    </ul>
</aside>
<main class="col py-0">
    <div class="banner child"><div class="inner-container"><div class="banner-text">
        <h5 class="parent-title">{html.escape(section.title)}</h5>
        <h1>{html.escape(step.title)}</h1>
    </div></div></div>
    <article data-step="{step.slug}">
        <div class="content inner-container">
            {panel}
            {step.html}
            <div class="step-complete">
                <button type="button" class="btn btn-outline-primary" data-complete="{step.slug}">Mark this step complete</button>
            </div>
        </div>
        <div class="custom-sticky-wrapper">
            <div class="sticky-nav-siblings shadow-sm py-3 px-4 d-flex justify-content-between align-items-center rounded-top">
                {prev_link}
                <a href="{section.steps[0].slug}.html" class="btn btn-outline-primary">Back to Start</a>
                {next_link}
            </div>
        </div>
    </article>
</main>
</div></div>
</main>"""
        + foot()
    )


def home_page(sections: list[Section], hero: str) -> str:
    cards = "".join(
        f"""
<section class="portal-section-card">
    <div class="d-flex justify-content-between align-items-baseline flex-wrap gap-2">
        <h3><a href="{s.slug}.html">Section {i}: {html.escape(s.title)}</a></h3>
        <div class="section-progress" data-section="{s.slug}"></div>
    </div>
    {"<p>" + html.escape(s.tagline) + "</p>" if s.tagline else ""}
    <div class="inner-container">{section_list(s)}</div>
</section>"""
        for i, s in enumerate(sections, start=1)
    )
    sections_json = html.escape(
        json.dumps({s.slug: [t.slug for t in s.steps] for s in sections})
    )
    return (
        HEAD.format(title="All Lessons", body_class="portal-home")
        + "<main>"
        + site_header()
        + CAR_BANNER
        + f"""
<div class="container my-5" data-sections="{sections_json}"><div class="row justify-content-center"><div class="col-lg-10">
    <h1 class="mb-4">Self-Driving Car &#8211; All Lessons</h1>
    <figure class="portal-hero"><img src="{hero}" alt="Betabox self-driving car" width="300"></figure>
    <div class="portal-continue" hidden><a class="btn btn-primary" href="#">Continue where you left off</a></div>
    {cards}
    <section class="portal-section-card">
        <h3><a href="notebooks.html">Notebooks on Your Car</a></h3>
        <p>Every Jupyter notebook installed on this car, with a button to open each one.</p>
    </section>
    <p class="portal-meta">Progress is saved in this browser. <button type="button" class="btn btn-link p-0 align-baseline" data-reset-progress>Reset my progress</button></p>
</div></div></div>
</main>"""
        + foot()
    )


def notebooks_page() -> str:
    rows = []
    for unit_dir, unit_title in (
        ("unit01_python_foundations", "Unit 1: Python Foundations"),
        ("unit02_programming_your_car", "Unit 2: Programming Your Car"),
    ):
        items = []
        for notebook in sorted((REPO_ROOT / "curriculum" / unit_dir).glob("lesson*.ipynb")):
            rel = f"{unit_dir}/{notebook.name}"
            href = "/hub/user-redirect/lab/tree/curriculum/" + urllib.parse.quote(rel)
            items.append(
                f'<li><a href="{href}" target="_blank" rel="noopener" data-car-tool="notebook">'
                f"{html.escape(notebook_title(rel))}</a></li>"
            )
        rows.append(f"<h2>{unit_title}</h2><ul class=\"notebook-list\">{''.join(items)}</ul>")
    return (
        HEAD.format(title="Notebooks on Your Car", body_class="portal-notebooks")
        + "<main>"
        + site_header()
        + CAR_BANNER
        + f"""
<div class="container my-5"><div class="row justify-content-center"><div class="col-lg-10">
    <p><a href="index.html">← All Lessons</a></p>
    <h1 class="mb-4">Notebooks on Your Car</h1>
    <p>Each button opens the notebook in JupyterLab in a new tab. Sign in with the account your teacher gave you.</p>
    {''.join(rows)}
</div></div></div>
</main>"""
        + foot()
    )


# ---------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=PORTAL_DIR / "site")
    parser.add_argument("--videos", choices=("skip", "download", "transcode"), default="skip")
    parser.add_argument("--video-source", type=Path, help="folder of already-encoded mp4s, matched by original file name")
    parser.add_argument("--videos-only", action="store_true", help="only fill site/media/video from manifest.json")
    parser.add_argument("--store", type=Path, help="optional folder that keeps downloaded responses between runs")
    args = parser.parse_args(argv)

    fetcher = Fetcher(args.store)
    out: Path = args.out
    if not args.videos_only:
        links = json.loads((PORTAL_DIR / "car_links.json").read_text())
        keep = out / "media" / "video"
        for child in out.glob("*"):
            if child.is_dir() and child.name == "media":
                for sub in child.glob("*"):
                    if sub != keep:
                        shutil.rmtree(sub) if sub.is_dir() else sub.unlink()
            elif child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
        exporter = Exporter(out, fetcher, links)
        sections = exporter.load_sections()
        exporter.export(sections)
        print(f"exported {sum(len(s.steps) for s in sections)} steps, {len(exporter.images)} images, {len(exporter.videos)} videos to {out}")
    fetch_videos(out, fetcher, args.videos, args.video_source)
    return 0


if __name__ == "__main__":
    sys.exit(main())
