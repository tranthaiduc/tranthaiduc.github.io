"""Lấy bài mới của Thái Đức trên vnf1.com và thêm vào mục News của index.html.

Chỉ đọc trang công khai của VNF1, không cần mật khẩu. Chỉ dùng thư viện có sẵn của Python.

  python .github/vnf1/sync.py                 tìm bài mới và thêm vào trang
  python .github/vnf1/sync.py --dry-run       chỉ xem có bài nào mới, không ghi gì
  python .github/vnf1/sync.py --url LINK      thêm đúng một bài, kể cả bài cũ
"""
import argparse
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

SITE = "https://vnf1.com"
SITEMAP = SITE + "/__sitemap__/vi-VN.xml"
AUTHOR = "Thái Đức"
PROFILE = "/profile/thaiduc8089"
MEDIA = "https://storage.googleapis.com/tf1_prod_images/"
WINDOW_DAYS = 14          # chỉ xét bài đăng hoặc sửa trong 14 ngày gần nhất
MAX_IMAGE = 5_000_000
MAX_VIDEO = 25_000_000

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "index.html"
IMAGES = ROOT / "images" / "news"
STATE = Path(__file__).with_name("state.json")      # bài đã thêm, được lưu trong repo
CHECKED = ROOT / ".vnf1-cache" / "checked.json"     # bài của tác giả khác, chỉ để đỡ tải lại
FAILED = ROOT / ".vnf1-failed"
ANCHOR = re.compile(r'(<h4 class="sub" id="news">News</h4>\s*<div class="posts">\r?\n)')


class Problem(Exception):
    """Trang VNF1 không còn giống như công cụ này mong đợi."""


def fetch(url, limit=4_000_000):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; portfolio-news-sync)"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                data = response.read(limit + 1)
            if len(data) > limit:
                raise Problem(f"File quá lớn: {url}")
            return data
        except urllib.error.HTTPError as error:
            if error.code < 500 or attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise
        time.sleep(3 * (attempt + 1))


def webp_size(data):
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise Problem("Ảnh không phải webp")
    kind = data[12:16]
    if kind == b"VP8X":
        return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
    if kind == b"VP8L":
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if kind == b"VP8 ":
        return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
    raise Problem("Không đọc được kích thước ảnh webp")


def attr(value):
    return html.escape(value or "", quote=True)


class Article(HTMLParser):
    """Đọc trang bài viết. Phần thân bài chỉ giữ lại các thẻ trong danh sách cho phép."""

    RENAME = {"h1": "h3", "h2": "h3", "h3": "h4", "h4": "h4", "h5": "h4", "h6": "h4", "b": "strong", "i": "em"}
    KEEP = {"p", "h3", "h4", "ul", "ol", "li", "blockquote", "strong", "em", "sup", "sub", "a", "figure",
            "figcaption", "table", "caption", "thead", "tbody", "tr", "th", "td"}
    SKIP = {"script", "style", "noscript", "svg", "button", "iframe", "template"}
    VOID = {"img", "br", "hr", "input", "source", "meta", "link", "wbr", "area", "col", "embed", "track"}

    def __init__(self, page):
        super().__init__(convert_charrefs=True)
        self.meta, self.links = {}, set()
        self.out, self.stack, self.media = [], [], []
        self.found = self.inside = False
        self.skipping = 0
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            self.meta.setdefault(a.get("property") or a.get("name") or "", a.get("content") or "")
        if tag == "a":
            self.links.add((a.get("href") or "").split("?")[0])
        if not self.inside:
            if tag == "div" and "article-body" in (a.get("class") or "").split() and not self.found:
                self.found = self.inside = True
                self.stack = [("div", None)]
            return
        if self.skipping:
            self.skipping += tag not in self.VOID
            return
        if tag == "iframe":
            video = re.match(r"https://www\.youtube(?:-nocookie)?\.com/embed/([\w-]{6,20})", a.get("src") or "")
            if video:
                self.out.append(f'<div class="clip" data-video="https://www.youtube.com/embed/{video[1]}" '
                                f'data-title="{attr(a.get("title"))}"></div>')
        if tag in self.SKIP:
            self.skipping = 1
            return
        if tag == "img":
            self.add_media("img", a)
        elif tag == "br":
            self.out.append("<br>")
        if tag in self.VOID:
            return
        name = self.RENAME.get(tag, tag)
        opened = None
        if tag == "video":
            self.add_media("video", a)
        elif name == "a":
            url = urljoin(SITE, a.get("href") or "")
            if urlsplit(url).scheme in ("http", "https"):
                self.out.append(f'<a href="{attr(url)}" target="_blank" rel="noopener">')
                opened = "a"
        elif name in self.KEEP:
            span = "".join(f' {k}="{a[k]}"' for k in ("colspan", "rowspan") if (a.get(k) or "").isdigit())
            self.out.append(f"<{name}{span}>")
            opened = name
        self.stack.append((tag, opened))

    def add_media(self, kind, a):
        if (a.get("src") or "").startswith(MEDIA):
            self.out.append(f"\0{len(self.media)}\0")
            self.media.append((kind, a))

    def handle_endtag(self, tag):
        if not self.inside or tag in self.VOID:
            return
        if self.skipping:
            self.skipping -= 1
            return
        if tag not in [t for t, _ in self.stack]:
            return
        while self.stack:
            name, opened = self.stack.pop()
            if opened:
                self.out.append(f"</{opened}>")
            if name == tag:
                break
        if not self.stack:
            self.inside = False

    def handle_data(self, data):
        if self.inside and not self.skipping:
            self.out.append(html.escape(re.sub(r"\s+", " ", data.replace("\0", "")), quote=False))

    def mine(self):
        return self.meta.get("article:author", "").strip() == AUTHOR and PROFILE in self.links

    def blocks(self):
        body = "".join(self.out)
        block = "p|h3|h4|ul|ol|li|blockquote|figure|figcaption|table|caption|thead|tbody|tr|th|td"
        body = re.sub(rf"\s*(</?(?:{block})(?: [^>]*)?>)\s*", r"\1", body)
        body = re.sub(r"<(p|h3|h4|li|figcaption|blockquote)>(?:\s|\xa0|<br>)*</\1>", "", body)
        body = re.sub(r"<figure>(?:<figcaption>.*?</figcaption>)?</figure>", "", body)
        body = re.sub(r"(</(?:p|h3|h4|ul|ol|blockquote|figure|table)>)(?=<(?:p|h3|h4|ul|ol|blockquote|figure|table)>)",
                      r"\1\n", body)
        return [line for line in body.split("\n") if line.strip()]


def build(url, page, number):
    """Trả về (khối HTML của bài, các file ảnh cần ghi)."""
    slug = url.rstrip("/").rsplit("/", 1)[1]
    title = page.meta.get("og:title", "").strip()
    lead = page.meta.get("og:description", "").strip()
    cover = page.meta.get("og:image", "")
    blocks = page.blocks()
    if not (page.found and title and lead and cover.startswith(MEDIA) and blocks):
        raise Problem(f"Không đọc được đủ tiêu đề, ảnh bìa hoặc nội dung: {url}")

    words, stamp = slug.rsplit("-", 1)
    base = f"{words[:48].strip('-')}-{stamp}"
    files = {}

    def picture(src, name):
        data = None
        for size in ("s800", None):         # bản rộng 800px, nếu không có thì lấy đúng ảnh trong bài
            try:
                data = fetch(re.sub(r"/s\d+/", f"/{size}/", src) if size else src, MAX_IMAGE)
                break
            except urllib.error.HTTPError:
                if size is None:
                    raise
        size = webp_size(data)
        files[name] = data
        return size

    width, height = picture(cover, f"{base}.webp")
    media = []
    for i, (kind, a) in enumerate(page.media, 1):
        if kind == "img":
            w, h = picture(a["src"], f"{base}-{i}.webp")
            media.append(f'<img src="images/news/{base}-{i}.webp" alt="{attr(a.get("alt"))}" '
                         f'width="{w}" height="{h}" loading="lazy">')
        else:
            poster = ""
            if (a.get("poster") or "").startswith(MEDIA):
                picture(a["poster"], f"{base}-{i}.webp")
                poster = f' poster="images/news/{base}-{i}.webp"'
            source = a["src"]
            try:
                files[f"{base}-{i}.mp4"] = fetch(source, MAX_VIDEO)
                source = f"images/news/{base}-{i}.mp4"
            except Problem:     # clip quá nặng để chép về, phát thẳng từ VNF1
                print(f"Clip nặng, phát từ VNF1: {source}")
            media.append(f'<video src="{attr(source)}"{poster} controls preload="none"></video>')
    body = "\n".join(" " * 18 + re.sub("\0(\\d+)\0", lambda m: media[int(m[1])], line) for line in blocks)

    text = html.escape(title, quote=False)
    block = f"""\
            <!-- NEWS {number}: {re.sub('-{2,}', '-', title).replace('>', '')} -->
            <article class="post news">
              <button class="card" type="button">
                <span class="frame"><img src="images/news/{base}.webp" alt="" width="{width}" height="{height}" loading="lazy"></span>
                <span class="card-title" lang="vi">{text}</span>
              </button>
              <dialog aria-labelledby="news-{number}">
                <button class="close" type="button" aria-label="Close">×</button>
                <div class="reader" lang="vi">
                  <h2 id="news-{number}">{text}</h2>
                  <p class="source" lang="en">Published on <a href="{attr(url)}" target="_blank" rel="noopener">VNF1</a></p>
                  <p class="lead">{html.escape(lead, quote=False)}</p>
{body}
                </div>
              </dialog>
            </article>

"""
    return block, files


def add(url, page):
    raw = INDEX.read_bytes().decode("utf-8")
    number = max(map(int, re.findall(r'id="news-(\d+)"', raw)), default=0) + 1
    if not ANCHOR.search(raw):
        raise Problem("Không tìm thấy mục News trong index.html")
    block, files = build(url, page, number)
    if "\r\n" in raw:
        block = block.replace("\n", "\r\n")
    for name, data in files.items():
        (IMAGES / name).write_bytes(data)
    INDEX.write_bytes(ANCHOR.sub(lambda m: m[1] + block, raw, count=1).encode("utf-8"))
    print(f"Đã thêm: {page.meta['og:title']} ({len(files)} file)")


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write_json(path, data):
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


def recent_posts():
    found = re.findall(r"<loc>([^<]+/post/[^<]+)</loc>\s*<lastmod>([^<]+)</lastmod>", fetch(SITEMAP).decode("utf-8"))
    if not found:
        raise Problem("Danh sách bài (sitemap) của VNF1 trống hoặc đã đổi định dạng")
    since = datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)
    posts = []
    for url, date in found:
        when = datetime.fromisoformat(date.strip().replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when >= since and re.fullmatch(r"https://vnf1\.com/post/[a-z0-9-]+-\d+", url):
            posts.append((int(url.rsplit("-", 1)[1]), url))
    return [url for _, url in sorted(posts)]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    options = argparse.ArgumentParser()
    options.add_argument("--dry-run", action="store_true")
    options.add_argument("--url")
    options = options.parse_args()

    state = read_json(STATE, {"imported": [], "alerts": []})
    before = json.dumps(state)
    checked = set(read_json(CHECKED, []))
    alerts = {}

    if options.url:
        url = options.url.split("?")[0]
        if not re.fullmatch(r"https://vnf1\.com/post/[a-z0-9-]+-\d+", url):
            sys.exit("Link phải có dạng https://vnf1.com/post/...")
        waiting = [url]
    else:
        try:
            waiting = [u for u in recent_posts() if u not in state["imported"] and u not in checked]
        except Problem as problem:
            waiting, alerts["sitemap"] = [], str(problem)
        except OSError as error:
            print(f"::warning::Chưa kết nối được VNF1, lần chạy sau sẽ thử lại: {error}")
            return

    def load(url):
        try:
            return url, Article(fetch(url).decode("utf-8"))
        except OSError as error:
            print(f"::warning::Chưa tải được {url}: {error}")
            return url, None

    with ThreadPoolExecutor(3) as pool:
        pages = [(url, page) for url, page in pool.map(load, waiting) if page]
    if len(pages) >= 5 and not any(page.meta.get("article:author") for _, page in pages):
        alerts["author"] = "Trang bài viết của VNF1 không còn ghi tên tác giả"
        pages = []

    for url, page in pages:
        if not page.mine():
            if page.meta.get("article:author"):
                checked.add(url)
            if options.url:
                sys.exit("Bài này không phải của " + AUTHOR)
            continue
        if url in state["imported"]:
            sys.exit("Bài này đã có trên trang")
        if options.dry_run:
            print("Bài mới:", page.meta.get("og:title"), url)
            continue
        try:
            add(url, page)
            state["imported"].append(url)
        except Problem as problem:
            alerts[url] = str(problem)
        except OSError as error:
            print(f"::warning::Chưa tải đủ ảnh của {url}, lần chạy sau sẽ thử lại: {error}")

    print(f"Đã xem {len(pages)} bài chưa kiểm tra lần nào.")
    if options.dry_run:
        return
    write_json(CHECKED, sorted(checked))
    fresh = [text for key, text in alerts.items() if key not in state["alerts"]]
    if not options.url:
        state["alerts"] = sorted(alerts)
    if json.dumps(state) != before:
        write_json(STATE, state)
    for text in alerts.values():
        print(f"::warning::{text}")
    if fresh:      # chỉ báo lỗi (GitHub gửi email) một lần cho mỗi sự cố
        FAILED.write_text("\n".join(fresh), encoding="utf-8")


if __name__ == "__main__":
    main()
