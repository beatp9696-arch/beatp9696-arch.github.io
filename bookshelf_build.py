"""Static Bookshelf renderer. Edit data/bookshelf.json; never edit generated pages."""
import datetime
import hashlib
import html
import json
import math
import re
from pathlib import Path
from urllib.parse import urlsplit, unquote

ROOT = Path(__file__).resolve().parent
BASE_URL = "https://beatp9696-arch.github.io"
STATUS = {"ready": "พร้อมอ่าน", "draft": "กำลังเรียบเรียง"}
# How the second name on a book is credited: byline, facts label and schema.org property.
CONTRIBUTORS = {"editor": ("Edited by", "ผู้เรียบเรียง", "editor"),
                "commentary": ("Commentary by", "บทวิเคราะห์ประกอบ", "contributor"),
                "translator": ("Thai translation by", "ผู้แปลฉบับภาษาไทย", "translator")}
# Wording a book may override when the page is a summary rather than a full rendering.
LABELS = {"readCta": "อ่านฉบับเต็ม", "readingMeta": "บทความฉบับเต็ม",
          "proseAria": "บทความหนังสือฉบับเต็ม", "editionLabel": "ฉบับเรียบเรียงเต็ม"}
DETAIL_PREFIX = "../"  # book pages live in /books/, sources are recorded from the repository root
E = lambda value: html.escape(str(value), quote=True)


def labels(book):
    return {**LABELS, **book.get("labels", {})}


def contributor(book):
    return CONTRIBUTORS[book.get("editorRole", "editor")]


def byline(book):
    """A book written by one author (no editor, translator or commentary) is credited to the author."""
    return f"{contributor(book)[0]} {book['editor']}" if book["editor"] else f"By {book['author']}"


def scoreboard_width(value, top):
    """Bar length on a log scale from $1 (0%) to the scale's top (100%)."""
    return max(1.5, round(100 * math.log10(value) / math.log10(top), 2))


def scoreboard_money(value):
    """Whole dollars stay as $6,265; dollars and cents read as $12.57 / $6.00."""
    return f"${value:,}" if isinstance(value, int) else f"${value:,.2f}"


def source_href(url, prefix=DETAIL_PREFIX):
    return url if url.startswith("https://") else prefix + url


def load_catalog():
    catalog = json.loads((ROOT / "data/bookshelf.json").read_text())
    slugs = set()
    required = "slug title titleThai author editor year edition categories status cover coverAlt shortDescription contentFile purchaseLinks affiliateDisclosure sourceLinks updatedAt".split()
    for book in catalog["books"]:
        assert all(key in book for key in required), "Missing book field"
        assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", book["slug"])
        assert book["slug"] not in slugs, "Duplicate book slug"
        slugs.add(book["slug"])
        assert book["status"] in STATUS
        assert set(book["categories"]) <= set(catalog["categories"])
        assert re.fullmatch(r"#[a-fA-F0-9]{6}", book["accent"])
        datetime.date.fromisoformat(book["updatedAt"])
        assert (ROOT / book["cover"]).is_file(), "Missing cover"
        content_path = Path(book["contentFile"])
        assert not content_path.is_absolute() and ".." not in content_path.parts
        book["chapters"] = json.loads((ROOT / content_path).read_text())["chapters"]
        chapter_ids = [chapter["id"] for chapter in book["chapters"]]
        assert chapter_ids and len(chapter_ids) == len(set(chapter_ids)), "Missing or duplicate chapters"
        assert not set(chapter_ids) & {"summary", "sources", "purchase", "book-intro"}
        assert all(re.fullmatch(r"[a-z0-9-]+", key) for key in chapter_ids)
        links = list(book["sourceLinks"]) + ([{"href": book["fullArticle"]}] if book.get("fullArticle") else [])
        # Numbered items get book-wide anchors tendency-01, -02, ... in reading order (see render_chapters).
        item_count = sum(len(block["items"]) for chapter in book["chapters"] for block in chapter["blocks"] if block["type"] == "tendencies")
        anchors = set(chapter_ids) | {f"tendency-{n:02d}" for n in range(1, item_count + 1)}
        for chapter in book["chapters"]:
            assert chapter["title"] and chapter["blocks"]
            for block in chapter["blocks"]:
                assert block["type"] in {"paragraph", "heading", "note", "list", "tendencies", "talks", "scoreboard", "timeline", "checklist"}
                if block["type"] == "checklist":
                    assert block["groups"] and block["caption"]
                    for group in block["groups"]:
                        assert group["title"] and group["items"]
                        for item in group["items"]:
                            assert item["label"] and int(item["number"]) > 0
                            assert item["href"].lstrip("#") in anchors, f"Checklist link to a missing anchor: {item['href']}"
                if block["type"] == "talks":
                    links.extend(block["items"])
                if block["type"] == "scoreboard":
                    assert block["items"] and block["caption"] and block["source"]
                    assert all(1 < item["value"] <= block["scaleMax"] for item in block["items"]), "Scoreboard value outside the scale"
                if block["type"] == "timeline":
                    assert block["items"] and block["caption"]
                    for item in block["items"]:
                        assert item["year"] and item["title"] and item["text"]
                        assert not item.get("href") or item["href"].lstrip("#") in chapter_ids, f"Timeline link to a missing chapter: {item.get('href')}"
        for link in links:
            url = link.get("href", link.get("url"))
            if url.startswith("https://"):
                continue
            path = urlsplit(url)
            assert not path.scheme and not path.netloc and not path.path.startswith("/") and ".." not in Path(path.path).parts
            target = ROOT / unquote(path.path)
            assert target.is_file(), f"Missing local link: {url}"
            if path.fragment:
                assert f'id="{path.fragment}"' in target.read_text(), f"Missing anchor: {url}"
        if book.get("recommendedBy"):
            rec = book["recommendedBy"]
            assert rec["name"] and rec["quote"] and urlsplit(rec["url"]).scheme == "https", "Unverifiable recommendation"
        for link in book["purchaseLinks"]:
            if link.get("url"):
                assert urlsplit(link["url"]).scheme == "https" and link.get("verifiedAt"), "Unverified purchase URL"
                datetime.date.fromisoformat(link["verifiedAt"])
        assert not any(link.get("affiliate") for link in book["purchaseLinks"]) or book["affiliateDisclosure"]
        text = json.dumps(book, ensure_ascii=False)
        assert not any(term in text for term in ["ผมคิดว่า", "สำหรับผม", "ในมุมของผม", "ผมเห็นด้วย", "ประสบการณ์ของผม"])
    return catalog


def paragraphs(items):
    return "\n".join(f"<p>{E(text)}</p>" for text in items)


def asset_url(path, source=None):
    """Change the asset URL when its contents change, including in cached previews."""
    version = hashlib.sha256((ROOT / (source or path)).read_bytes()).hexdigest()[:12]
    return f"{path}?v={version}"


def cover_img(book, prefix, attrs):
    """<img> ปก + <source> AVIF เมื่อมีไฟล์ .avif ชื่อเดียวกันวางคู่ไว้
    (ปกลายเส้นถี่อย่าง Poor Charlie's JPEG บีบไม่ลง: 296KB → AVIF 47KB = LCP ของ books.html)"""
    img = f'<img src="{prefix}{E(book["cover"])}" {attrs}>'
    avif = Path(book["cover"]).with_suffix(".avif")
    if (ROOT / avif).is_file():
        return f'<picture><source type="image/avif" srcset="{prefix}{E(avif.as_posix())}">{img}</picture>'
    return img


def cover(book, prefix="", lazy=False):
    attrs = (f'alt="{E(book["coverAlt"])}" width="{int(book.get("coverWidth", 348))}" '
             f'height="{int(book.get("coverHeight", 360))}" '
             + ('loading="lazy"' if lazy else 'fetchpriority="high"') + ' decoding="async"')
    return f'''<div class="bs-volume" style="--book-accent:{E(book['accent'])};--cover-ratio:{int(book.get('coverWidth', 3))}/{int(book.get('coverHeight', 4))}">
      <div class="bs-cover-face">
        <span class="bs-cover-fallback" aria-hidden="true"><small>MOATRICES · BOOKSHELF</small><strong lang="en">{E(book['title'])}</strong><span>{E(book['author'])}</span></span>
        {cover_img(book, prefix, attrs)}
      </div>
      <span class="bs-volume-spine" aria-hidden="true">{E(book['title'])}</span>
      <span class="bs-volume-pages" aria-hidden="true"></span>
    </div>'''


def book_schema(book):
    return {"@type": "Book", "@id": BASE_URL + "/books/" + book["slug"] + ".html#book", "name": book["title"], "author": {"@type": "Person", "name": book["author"]}, **({contributor(book)[2]: {"@type": "Person", "name": book["editor"]}} if book["editor"] else {}), "datePublished": str(book["year"]), "bookEdition": book["edition"], **({"isbn": book["isbn"]} if book.get("isbn") else {}), "inLanguage": book.get("language", "en"), "image": BASE_URL + "/" + book["cover"], "publisher": {"@type": "Organization", "name": book["publisher"]}}


def reading_sections(book):
    return [(chapter['id'], chapter.get('navTitle', chapter['title'])) for chapter in book['chapters']] + [
        ('sources', 'Sources & Bibliography')]


def render_block(block, first_tendency=1):
    """first_tendency keeps tendency anchors unique when a book has more than one numbered list."""
    kind = block['type']
    if kind == 'paragraph':
        return f'<p>{E(block["text"])}</p>'
    if kind == 'heading':
        english = f'<span lang="en">{E(block["english"])}</span>' if block.get('english') else ''
        return f'<h3>{E(block["text"])}{english}</h3>'
    if kind == 'note':
        return f'<aside class="bs-reading-note" aria-label="ใจความของบท"><p>{E(block["text"])}</p></aside>'
    if kind == 'list':
        return '<ul>' + ''.join(f'<li>{E(item)}</li>' for item in block['items']) + '</ul>'
    if kind == 'tendencies':
        return '<ol class="bs-tendencies">' + ''.join(
            f'<li id="tendency-{first_tendency + i - 1:02d}"><span class="bs-item-number" aria-hidden="true">{i:02d}</span><div><h3>{E(item["title"])}</h3><p class="bs-term" lang="en">{E(item["english"])}</p><p>{E(item["text"])}</p></div></li>'
            for i, item in enumerate(block['items'], 1)) + '</ol>'
    if kind == 'talks':
        return '<ol class="bs-talks">' + ''.join(
            f'<li><span class="bs-item-number" aria-hidden="true">{i:02d}</span><div><h3 lang="en">{E(item["title"])}</h3><p>{E(item["text"])}</p><a class="bs-original-link" href="{E(item["href"])}">ต้นฉบับสุนทรพจน์ {i} ↗</a></div></li>'
            for i, item in enumerate(block['items'], 1)) + '</ol>'
    if kind == 'scoreboard':
        top = block['scaleMax']
        ticks = ''.join(f'<span style="--at:{scoreboard_width(10 ** n, top) if n else 0}%">${10 ** n:,}</span>' for n in range(0, int(math.log10(top)) + 1))
        rows = ''.join(
            f'<li style="--bar:{scoreboard_width(item["value"], top)}%"><p class="bs-score-who"><strong lang="en">{E(item["name"])}</strong><span lang="en">{E(item["company"])} · {E(item["years"])}</span></p>'
            f'<div class="bs-score-track" aria-hidden="true"><span class="bs-score-bar"></span></div>'
            f'<p class="bs-score-value"><strong>{scoreboard_money(item["value"])}</strong><span>{E(item["cagr"])} ต่อปี</span></p></li>'
            for item in block['items'])
        return (f'<figure class="bs-scoreboard"><figcaption><span class="bs-eyebrow">{E(block.get("eyebrow", "SCOREBOARD"))}</span><strong>{E(block["caption"])}</strong><span>{E(block.get("scaleNote", ""))}</span></figcaption>'
                f'<div class="bs-score-axis" aria-hidden="true">{ticks}</div><ol>{rows}</ol><p class="bs-score-source">{E(block["source"])}</p></figure>')
    if kind == 'timeline':
        rows = ''.join(
            f'<li><span class="bs-time-year">{E(item["year"])}</span><div><h3>'
            + (f'<a href="{E(item["href"])}">{E(item["title"])}</a>' if item.get("href") else E(item["title"]))
            + (f'<span lang="en">{E(item["english"])}</span>' if item.get("english") else '')
            + f'</h3><p>{E(item["text"])}</p></div></li>'
            for item in block['items'])
        return (f'<figure class="bs-timeline"><figcaption><span class="bs-eyebrow">{E(block.get("eyebrow", "TIMELINE"))}</span><strong>{E(block["caption"])}</strong></figcaption>'
                f'<ol>{rows}</ol></figure>')
    if kind == 'checklist':
        groups = ''.join(
            f'<li><p class="bs-check-group"><strong>{E(group["title"])}</strong>'
            + (f'<span lang="en">{E(group["english"])}</span>' if group.get("english") else '')
            + '</p><ol>'
            + ''.join(f'<li><a href="{E(item["href"])}"><span class="bs-check-num">{int(item["number"]):02d}</span><span>{E(item["label"])}</span></a></li>' for item in group['items'])
            + '</ol></li>'
            for group in block['groups'])
        note = f'<p class="bs-check-note">{E(block["note"])}</p>' if block.get('note') else ''
        return (f'<figure class="bs-checklist"><figcaption><span class="bs-eyebrow">{E(block.get("eyebrow", "CHECKLIST"))}</span><strong>{E(block["caption"])}</strong></figcaption>'
                f'<ol class="bs-check-groups">{groups}</ol>{note}</figure>')
    raise ValueError(f'Unknown book content block: {kind}')


def render_chapters(book):
    sections = []
    tendencies = 0
    for i, chapter in enumerate(book['chapters'], 1):
        references = []
        for slug in chapter.get('references', []):
            source = next((source for source in book['sourceLinks'] if source['url'].rstrip('/').rsplit('/', 1)[-1] == slug), None)
            assert source, f'Missing chapter source: {slug}'
            references.append(f'<a href="{E(source_href(source["url"]))}">{E(source["title"].split(" · ")[0])} ↗</a>')
        rendered = []
        for block in chapter["blocks"]:
            rendered.append(render_block(block, tendencies + 1))
            tendencies += len(block["items"]) if block["type"] == "tendencies" else 0
        source_line = f'<p class="bs-source-reference">{E(chapter.get("referencesLabel", "ต้นฉบับ"))} · ' + ' / '.join(references) + '</p>' if references else ''
        sections.append(f'<section class="bs-chapter" id="{E(chapter["id"])}"><p class="bs-eyebrow">บทที่ {i:02d}</p><h2>{E(chapter["title"])}</h2><p class="bs-chapter-subtitle"><span lang="en">{E(chapter["subtitle"])}</span></p>{"".join(rendered)}{source_line}</section>')
    return '\n'.join(sections)


def chapter_links(book, numbered=False):
    return ''.join(f'<a class="bs-chapter-link" href="#{E(key)}">'
                   + (f'<span aria-hidden="true">{i:02d}</span>' if numbered else '')
                   + f'<span>{E(label)}</span></a>'
                   for i, (key, label) in enumerate(reading_sections(book), 1))


def book_identity(book):
    return f'''<a class="bs-book-identity" href="#book-intro" aria-label="ข้อมูลหนังสือ: {E(book['title'])}">
      <span class="bs-nav-cover" style="--book-accent:{E(book['accent'])}" aria-hidden="true"><svg viewBox="0 0 24 32" fill="none" stroke="currentColor" stroke-width="1.2"><path d="M4 2h16v28H4zM7 2v28M10 9h7M10 13h7"/></svg>{cover_img(book, "../", 'alt="" width="44" height="64" decoding="async"')}</span>
      <span class="bs-book-identity-copy"><strong lang="en">{E(book['title'])}</strong><small lang="en">{E(book['author'])}</small></span>
    </a>'''


def reader_controls(book):
    return f'''<div class="bs-reader-toolbar" aria-label="เครื่องมือโหมดอ่าน" hidden>
    {book_identity(book)}
    <a class="bs-reader-exit" href="#book-intro" aria-label="กลับไปข้อมูลหนังสือ">← <span>ข้อมูลหนังสือ</span></a>
    <p class="bs-reader-current"><span>กำลังอ่าน</span><strong data-current-chapter>เริ่มอ่าน</strong></p>
    <div class="bs-reader-tools"><button type="button" data-open-toc aria-haspopup="dialog" aria-controls="book-toc-dialog">สารบัญ</button><button type="button" data-open-settings aria-haspopup="dialog" aria-controls="book-reader-settings" aria-label="ปรับการอ่าน">Aa</button><span class="bs-reader-theme-slot"></span></div>
  </div>
  <dialog class="bs-reader-dialog bs-toc-dialog" id="book-toc-dialog" aria-labelledby="book-toc-title">
    <div class="bs-dialog-heading"><h2 id="book-toc-title">สารบัญหนังสือ</h2><button type="button" data-close-dialog aria-label="ปิดสารบัญ" autofocus>✕</button></div>
    <p class="bs-small">{E(book['title'])} · {book['readingMinutes']} นาที</p>
    <nav aria-label="สารบัญสำหรับมือถือ"><a class="bs-chapter-link" href="#summary">Start reading</a>{chapter_links(book, True)}<a class="bs-chapter-link" href="#purchase">Purchase options ↗</a></nav>
  </dialog>
  <dialog class="bs-reader-dialog" id="book-reader-settings" aria-labelledby="book-settings-title">
    <div class="bs-dialog-heading"><h2 id="book-settings-title">ปรับการอ่าน</h2><button type="button" data-close-dialog aria-label="ปิดการตั้งค่าการอ่าน" autofocus>✕</button></div>
    <fieldset><legend>ขนาดตัวอักษร</legend><div class="bs-reader-options">{''.join(f'<label><input type="radio" name="reader-size" value="{size}" {"checked" if size == 20 else ""}><span>{size}</span></label>' for size in [18, 20, 22, 24])}</div></fieldset>
    <fieldset><legend>ระยะบรรทัด</legend><div class="bs-reader-options">{''.join(f'<label><input type="radio" name="reader-spacing" value="{value}" {"checked" if value == "1.9" else ""}><span>{label}</span></label>' for value, label in [('1.7', 'กระชับ'), ('1.9', 'ปกติ'), ('2.2', 'โปร่ง')])}</div></fieldset>
    <p class="bs-settings-sample" aria-hidden="true">อ่านให้กว้าง คิดให้รอบ<br>ค่อย ๆ เชื่อมแนวคิดเข้าด้วยกัน</p>
    <button class="bs-reader-reset" type="button" data-reset-reader>คืนค่าเริ่มต้น</button>
  </dialog>'''


def shell(title, description, path, body, schema, prefix="", book=None):
    url = BASE_URL + "/" + path
    image = BASE_URL + "/" + book.get("shareImage", book["cover"]) if book else BASE_URL + "/og-image.jpg"
    header = (ROOT / "partials/site-header.html").read_text().replace("@@PATH_PREFIX@@", prefix).rstrip()
    header = header.replace(f'href="{prefix}books.html"', f'href="{prefix}books.html" aria-current="page"')
    footer = (ROOT / "partials/site-footer.html").read_text().replace("@@PATH_PREFIX@@", prefix).rstrip()
    footer = footer.replace(f'href="{prefix}books.html"', f'href="{prefix}books.html" aria-current="page"')
    header = '\n'.join('  ' + line if line else '' for line in header.splitlines())
    footer = '\n'.join('  ' + line if line else '' for line in footer.splitlines())
    structured = json.dumps({"@context": "https://schema.org", "@graph": schema}, ensure_ascii=False).replace("<", "\\u003c")
    theme_default = 'dark' if book else ''
    rail = ''
    if book:
        rail = f'''<aside class="bs-book-rail" aria-label="เมนูหนังสือ">
          {book_identity(book)}
          <a class="bs-rail-back" href="../books.html" aria-label="กลับ Bookshelf">← <span>Bookshelf</span></a>
          <nav class="bs-rail-index" aria-label="สารบัญด้านข้าง"><p class="bs-eyebrow">IN THIS BOOK</p><a class="bs-chapter-link" href="#book-intro">Book information</a><a class="bs-chapter-link" href="#summary">Start reading</a>{chapter_links(book, True)}<a class="bs-chapter-link" href="#purchase">Purchase options ↗</a></nav>
          <button class="bs-mobile-toc" type="button" data-open-toc aria-haspopup="dialog" aria-controls="book-toc-dialog" hidden>สารบัญ</button>
          <div class="bs-rail-tools"></div>
        </aside>'''
    return f'''<!DOCTYPE html>
<!-- Generated by bookshelf_build.py from data/bookshelf.json. -->
<html lang="th"{' data-theme="dark"' if book else ''}>
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <script>try{{var t=localStorage.getItem('theme')||'{theme_default}';if(t==='light'||t==='dark')document.documentElement.setAttribute('data-theme',t);}}catch(e){{}}</script>
  <title>{E(title)} — Moatrices</title>
  <meta name="description" content="{E(description)}">
  <link rel="canonical" href="{url}">
  <meta property="og:type" content="{'article' if book else 'website'}">
  <meta property="og:site_name" content="Moatrices">
  <meta property="og:locale" content="th_TH">
  <meta property="og:title" content="{E(title)} — Moatrices">
  <meta property="og:description" content="{E(description)}">
  <meta property="og:url" content="{url}">
  <meta property="og:image" content="{image}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{E(title)} — Moatrices">
  <meta name="twitter:description" content="{E(description)}">
  <meta name="twitter:image" content="{image}">
  <link rel="icon" href="{prefix}favicon.svg" type="image/svg+xml">
  <link rel="alternate" type="application/rss+xml" title="Moatrices RSS" href="{prefix}feed.xml">
  <link rel="preload" href="{prefix}fonts/sarabun-400-thai.woff2" as="font" type="font/woff2" crossorigin>
  <link rel="stylesheet" href="{prefix}style.min.css">
  <link rel="stylesheet" href="{prefix}{asset_url('bookshelf.css')}">
{'  <link rel="stylesheet" href="' + prefix + asset_url('book-editorial.css') + '">' if book else ''}
  <script type="application/ld+json">{structured}</script>
</head>
<body class="bookshelf-page {'book-detail-page' if book else 'book-collection-page'}" {'style="--book-accent:' + E(book['accent']) + '" data-reading-src="' + prefix + asset_url('reading.js') + '"' if book else ''}>
  <a class="bs-skip" href="#main-content">ข้ามไปเนื้อหา</a>
{('  ' + rail) if rail else ''}
{reader_controls(book) if book else ''}
  <div class="top-accent"></div>
  <!-- SITE-HEADER-START -->
{header}
  <!-- SITE-HEADER-END -->
  <main id="main-content">
    <div class="container bs-container">
{body}
    </div>
  </main>
  <!-- SITE-FOOTER-START -->
{footer}
  <!-- SITE-FOOTER-END -->
  <button class="to-top" aria-label="กลับขึ้นด้านบน">↑</button>
  <script defer src="{prefix}{asset_url('app.min.js', 'app.js')}"></script>
  <script defer src="{prefix}{asset_url('bookshelf.js')}"></script>
{'  <script defer src="' + prefix + asset_url('book-reader.js') + '"></script>' if book else ''}
</body>
</html>
'''


def breadcrumb_schema(book=None):
    items = [{"@type": "ListItem", "position": 1, "name": "Moatrices", "item": BASE_URL + "/"}, {"@type": "ListItem", "position": 2, "name": "Bookshelf", "item": BASE_URL + "/books.html"}]
    if book:
        items.append({"@type": "ListItem", "position": 3, "name": book["title"], "item": BASE_URL + "/books/" + book["slug"] + ".html"})
    return {"@type": "BreadcrumbList", "itemListElement": items}


def collection(catalog):
    books = catalog["books"]
    featured = next((b for b in books if b.get("featured") and b["status"] == "ready"), None)
    feature = ""
    if featured:
        b = featured
        feature = f'''<section class="bs-feature" aria-labelledby="featured-title">
          <div class="bs-stage"><span class="bs-stage-note">FROM THE SHELF / FEATURED</span>{cover(b)}<span class="bs-stage-caption">{E(b['edition'])} · {b['year']}</span></div>
          <div class="bs-feature-copy"><p class="bs-eyebrow">คัดมาให้อ่าน · FEATURED BOOK</p><span class="bs-status">พร้อมอ่าน · {b['readingMinutes']} นาที</span>
            <h2 id="featured-title" class="bs-book-title" lang="en">{E(b['title'])}</h2><p class="bs-author">{E(b['author'])}</p>
            <p class="bs-feature-description">{E(b['shortDescription'])}</p><p class="bs-categories">{' · '.join(E(c) for c in b['categories'])}</p>
            <a class="bs-button bs-button-primary" href="books/{E(b['slug'])}.html">สำรวจหนังสือเล่มนี้ <span aria-hidden="true">↗</span></a>
          </div>
        </section>'''
    cards = []
    for number, b in enumerate(books, 1):
        search = " ".join([b["title"], b["titleThai"], b["author"], b["editor"], *b.get("searchAliases", []), *b["categories"], *([b["recommendedBy"].get("chipName", b["recommendedBy"]["name"])] if b.get("recommendedBy") else [])])
        recommended = f'<p class="bs-recommended">แนะนำโดย <span lang="en">{E(b["recommendedBy"].get("chipName", b["recommendedBy"]["name"]))}</span></p>' if b.get("recommendedBy") else ''

        title = f'<h3 class="bs-book-title" lang="en">{E(b["title"])}</h3>'
        link = f'books/{b["slug"]}.html'
        visual = cover(b, lazy=True)
        if b["status"] == "ready":
            visual = f'<a href="{link}" aria-label="สำรวจ {E(b["title"])}">{visual}</a>'
            title = f'<a href="{link}">{title}</a>'
        cards.append(f'''<article class="bs-card" data-book data-search="{E(search)}" data-categories="{E(json.dumps(b['categories'], ensure_ascii=False))}">
          <div class="bs-card-art">{visual}<span class="bs-card-number">{number:02d}</span></div>
          <div class="bs-card-meta"><span class="bs-status">{STATUS[b['status']]}</span><span>{b['readingMinutes']} นาที</span></div>{recommended}{title}<p class="bs-author">{E(b['author'])}</p><p>{E(b['shortDescription'])}</p><p class="bs-categories">{' · '.join(E(c) for c in b['categories'])}</p>
        </article>''')
    filters = ''.join(f'<button type="button" data-category="{E(c)}" aria-pressed="false">{E(c)}</button>' for c in catalog["categories"])
    body = f'''<header class="bs-intro"><div><p class="bs-eyebrow">MOATRICES / THE READING ROOM</p><h1 lang="en">Bookshelf<span>.</span></h1></div><p class="bs-intro-copy">อ่านให้กว้าง คิดให้รอบ<br><span>หนังสือว่าด้วยธุรกิจ การลงทุน และการตัดสินใจ<br>เลือกเล่มที่ช่วยต่อยอดคำถามของคุณ</span></p></header>
      {feature}
      <section id="shelf" class="bs-shelf" aria-labelledby="shelf-title"><div class="bs-section-heading"><div><p class="bs-eyebrow">THE COLLECTION</p><h2 id="shelf-title">บนชั้นหนังสือ</h2></div><span>{len(books):02d} เล่ม · ค่อย ๆ เติมทีละความคิด</span></div>
        <div class="bs-controls" hidden><label class="bs-search-label" for="book-search">ค้นหาหนังสือ</label><input id="book-search" type="search" placeholder="ชื่อไทย / อังกฤษ ผู้เขียน หรือหมวดหมู่" autocomplete="off"><div class="bs-filters" role="group" aria-label="กรองตามหมวดหมู่"><button type="button" data-category="" aria-pressed="true">ทั้งหมด</button>{filters}</div><p class="bs-results" role="status" aria-live="polite" aria-atomic="true"></p></div>
        <noscript><p class="bs-noscript">แสดงหนังสือทั้งหมด · เปิดอ่านแต่ละเล่มได้จากปกและชื่อหนังสือ</p></noscript>
        <div class="bs-grid">{''.join(cards)}</div>
        <div class="bs-empty" hidden><span class="bs-eyebrow">NO MATCHES YET</span><h3>ยังไม่พบเล่มที่ตรงกับคำค้น</h3><p>ลองชื่อผู้เขียน คำที่สั้นลง หรือกลับมาดูหนังสือทั้งหมด</p><button type="button" class="bs-button" data-clear-filters>ล้างตัวกรอง</button></div>
      </section>
      <aside class="bs-closing"><span class="bs-eyebrow">A NOTE ON THIS SHELF</span><p>เริ่มจากคำถาม<br>แล้วให้หนังสือช่วยเปิดมุมมอง</p><span>อ่านแนวคิดและเรื่องราวจากหนังสือ<br>เรียบเรียงให้อ่านต่อเนื่องในหน้าเดียว</span><a href="reading.html">เปิดคลังไว้อ่าน <span aria-hidden="true">↗</span></a></aside>'''
    schema = [{"@type": "CollectionPage", "name": "Bookshelf — Moatrices", "url": BASE_URL + "/books.html", "inLanguage": "th", "mainEntity": {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "position": i, "url": BASE_URL + "/books/" + b["slug"] + ".html", "name": b["title"]} for i, b in enumerate([b for b in books if b["status"] == "ready"], 1)]}}, breadcrumb_schema()]
    return shell("Bookshelf · อ่านให้กว้าง คิดให้รอบ", "หนังสือด้านธุรกิจ การลงทุน การตัดสินใจ และ Mental Models พร้อมบทความฉบับเต็มที่เรียบเรียงให้อ่านต่อเนื่อง", "books.html", body, schema)


def detail(b):
    L = labels(b)
    purchases = []
    for p in b["purchaseLinks"]:
        content = f'<span><strong>{E(p["store"])}</strong><small>{E(p["format"])}</small></span>'
        if p.get("url"):
            purchases.append(f'<a href="{E(p["url"])}" target="_blank" rel="noopener noreferrer{" sponsored" if p.get("affiliate") else ""}">{content}<span aria-hidden="true">↗</span><span class="bs-sr">เปิดเว็บไซต์ร้านค้าในแท็บใหม่</span></a>')
        else:
            purchases.append(f'<div class="bs-purchase-pending">{content}<small>ลิงก์ซื้อกำลังตรวจสอบ</small></div>')
    verified = max((p.get("verifiedAt", "") for p in b["purchaseLinks"]), default="")
    disclosure = f'<p class="bs-small">{E(b["affiliateDisclosure"])}</p>' if b["affiliateDisclosure"] else ''
    sections = render_chapters(b)
    sources = ''.join(f'<li><a href="{E(source_href(link["url"]))}">{E(link["title"])}</a></li>' for link in b["sourceLinks"])
    toc = chapter_links(b)
    date = datetime.date.fromisoformat(b["updatedAt"]).strftime("%d/%m/%Y")
    rec = b.get("recommendedBy")
    recommendation = ''
    if rec:
        rec_note = f'<span>{E(rec["note"])}</span>' if rec.get("note") else ''
        recommendation = (f'<figure class="bs-recommend"><p class="bs-eyebrow">{E(rec.get("eyebrow", "RECOMMENDED BY"))}</p><blockquote lang="{E(rec.get("quoteLang", "en"))}"><p>“{E(rec["quote"])}”</p></blockquote>'
                          f'<figcaption><strong lang="en">{E(rec["name"])}</strong> · <a href="{E(rec["url"])}">{E(rec["sourceTitle"])} ↗</a>{rec_note}</figcaption></figure>')
    body = f'''<nav class="bs-breadcrumb" aria-label="เส้นทางหน้า"><a href="../index.html">Moatrices</a><span>/</span><a href="../books.html">Bookshelf</a><span>/</span><span aria-current="page">{E(b['title'])}</span></nav>
      <div class="bs-detail-layout">
        <figure class="bs-detail-art"><div class="bs-stage">{cover(b, '../')}</div><figcaption class="bs-sr">{E(b.get('coverCaption', f"ปกฉบับปี {b['year']} · ตีพิมพ์ครั้งแรก {b['firstPublished']}"))}</figcaption></figure>
        <div class="bs-detail-content">
        <header class="bs-detail-copy" id="book-intro"><h1 class="bs-book-title" lang="en">{E(b.get('fullTitle', b['title']))}</h1><p class="bs-author" lang="en">{E(byline(b))}</p>{recommendation}
          <div class="bs-actions"><a class="bs-button bs-button-primary" href="#summary">{E(L['readCta'])} <span aria-hidden="true">→</span></a><button class="bs-button" type="button" data-open-toc hidden>ดูสารบัญ</button></div><p class="bs-reading-meta">{E(L['readingMeta'])} · {b['readingMinutes']} นาที · {len(reading_sections(b))} บท</p>
          <div class="bs-book-intro"><h2 class="bs-intro-heading">หนังสือเล่มนี้เกี่ยวกับอะไร</h2>{paragraphs(b.get('intro', [b['shortDescription']]))}</div>
          <a class="bs-buy-jump" href="#purchase">ดูตัวเลือกการซื้อ ↓</a>
        </header>
        <section class="bs-purchase" id="purchase" aria-labelledby="purchase-title"><div class="bs-section-heading"><h2 id="purchase-title">เลือกฉบับที่อยากอ่าน</h2><span>BUY THE BOOK</span></div><p class="bs-small">{E(b.get('purchaseNote', ''))}</p><div class="bs-purchase-rows">{''.join(purchases)}</div>{disclosure}<p class="bs-small">{"ลิงก์ปกติ ไม่มี affiliate · " if not b["affiliateDisclosure"] else ""}ตรวจสอบ {E(verified)}<br>ราคาและการจัดส่งดูได้จากเว็บไซต์ร้านค้า</p></section>
      <div class="bs-reading-layout" id="summary">
      <header class="bs-reader-header" hidden><div><p class="bs-eyebrow">BOOKSHELF · อ่าน {b['readingMinutes']} นาที</p><div class="bs-reader-title-slot"></div><p class="bs-small">{E(b['author'])} · {E(b['edition'])}</p></div></header>
      <div class="bs-reading-slot"></div>
      <aside class="bs-toc"><p class="bs-eyebrow">READING GUIDE</p><h2>IN THIS ARTICLE</h2><nav aria-label="สารบัญบทความ">{toc}</nav><span class="bs-small">ประมาณ {b['readingMinutes']} นาที</span></aside>
      <article class="bs-prose" aria-label="{E(L['proseAria'])}">{f'<p class="bs-editor-note">{E(b["proseNote"])}</p>' if b.get('proseNote') else ''}
        {sections}
        <section class="bs-chapter" id="sources"><p class="bs-eyebrow">บทที่ {len(reading_sections(b)):02d}</p><h2>แหล่งอ้างอิงและข้อมูลหนังสือ</h2><dl class="bs-facts"><dt>ชื่อหนังสือ</dt><dd>{E(b['title'])}</dd><dt>ผู้เขียน</dt><dd>{E(b['author'])}</dd>{f"<dt>{E(contributor(b)[1])}</dt><dd>{E(b['editor'])}</dd>" if b['editor'] else ''}<dt>ฉบับที่อ้างถึง</dt><dd>{E(b['edition'])} · {b['year']}</dd><dt>สำนักพิมพ์</dt><dd>{E(b['publisher'])}</dd>{f'<dt>ISBN</dt><dd>{E(b["isbn"])}</dd>' if b.get('isbn') else ''}<dt>อัปเดตบทความ</dt><dd><time datetime="{b['updatedAt']}">{date}</time></dd></dl><p class="bs-small">{E(b['editionNote'])}</p><ul class="bs-sources">{sources}</ul></section>
      </article></div></div></div>'''
    chapters = reading_sections(b)
    for i, (key, _) in enumerate(chapters):
        if i + 1 < len(chapters):
            next_key, label = chapters[i + 1]
            next_link = f'<nav class="bs-next-section" aria-label="อ่านหัวข้อถัดไป"><a href="#{E(next_key)}"><span><small>หัวข้อถัดไป · {i + 2:02d} / {len(chapters):02d}</small><strong>{E(label)}</strong></span><span aria-hidden="true">→</span></a></nav>'
        else:
            next_link = '<nav class="bs-next-section" aria-label="ท้ายบทความ"><a href="../books.html"><span><small>อ่านจบแล้ว</small><strong>กลับไปเลือกหนังสือ</strong></span><span aria-hidden="true">→</span></a></nav>'
        # Insert next-chapter navigation at the end of each complete section.
        start = body.index(f'id="{E(key)}"')
        depth = 1
        for match in re.finditer(r'<section\b|</section>', body[start:]):
            depth += 1 if match.group().startswith('<section') else -1
            if depth == 0:
                end = start + match.start()
                body = body[:end] + next_link + body[end:]
                break
    url = BASE_URL + "/books/" + b["slug"] + ".html"
    schema = [book_schema(b), {"@type": "Article", "headline": b["title"] + " — " + L["editionLabel"], "description": b["shortDescription"], "inLanguage": "th", "datePublished": b["updatedAt"], "dateModified": b["updatedAt"], "author": {"@type": "Organization", "name": "Moatrices", "url": BASE_URL + "/about.html"}, "about": {"@id": url + "#book"}, "mainEntityOfPage": url, "image": BASE_URL + "/" + b.get("shareImage", b["cover"]), "isBasedOn": [b["sourceLinks"][0]["url"]] + ([BASE_URL + "/" + b["fullArticle"]] if b.get("fullArticle") else [])}, breadcrumb_schema(b)]
    return shell(b["title"] + " · " + L["editionLabel"], b["shortDescription"], "books/" + b["slug"] + ".html", body, schema, "../", b)


def write_if_changed(path, text):
    path = ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text() != text:
        path.write_text(text, encoding="utf-8")


def build_bookshelf():
    catalog = load_catalog()
    write_if_changed("books.html", collection(catalog))
    ready = [b for b in catalog["books"] if b["status"] == "ready"]
    for book in ready:
        write_if_changed("books/" + book["slug"] + ".html", detail(book))
    print(f"bookshelf   : {len(catalog['books'])} books, {len(ready)} full articles (static HTML)")
    return ready


if __name__ == "__main__":
    build_bookshelf()
