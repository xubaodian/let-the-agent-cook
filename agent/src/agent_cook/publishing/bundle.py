"""A portable draft. Never extract its archive or execute a build on the host."""
import html
import io
import json
import re
import stat
import zlib
from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZIP_STORED, ZIP_DEFLATED, ZipFile

from agent_cook.sandbox.limits import (
    MAX_SITE_ARCHIVE, MAX_SITE_ASSET, MAX_SITE_EXPANDED, MAX_SITE_FILES, SCENE_EXTENSIONS,
)
from agent_cook.sandbox.paths import portable_path

SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
IMAGES = {".webp", ".png", ".jpeg", ".jpg"}
TEXT = {".html", ".js", ".mjs", ".css", ".json", ".svg"}
STATIC = IMAGES | TEXT | set(SCENE_EXTENSIONS) | {".gif", ".ico", ".woff", ".woff2", ".ttf"}
SECRET = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:github_pat_|ghp_|sk-)[a-zA-Z0-9_-]{20,}"
                    rb"|(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)['\"]?\s*[:=]\s*['\"][^'\"]{8,}", re.I)
REFERENCE = re.compile(r"""<(?:script|img|link|audio|video|source)\b[^>]*?\b(?:src|href)\s*=\s*["']([^"']+)["']""", re.I)


def check_asset(path: str, data: bytes) -> None:
    if (portable_path(path) != path or not re.fullmatch(r"[\w./@+ -]+", path)
            or any(part.startswith(".") or part.lower() in {"node_modules", "functions", "_worker.js",
                   "wrangler.json", "package.json", "package-lock.json", "credentials.json", "secrets.json"}
                   for part in path.split("/"))
            or PurePosixPath(path).suffix.lower() not in STATIC):
        raise ValueError(f"不允许发布这个文件：{path}")
    if len(data) > MAX_SITE_ASSET:
        raise ValueError(f"单个静态资源超过 25 MiB，请分块导出：{path}")
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in IMAGES and image_type(data) != suffix[1:].replace("jpeg", "jpg"):
        raise ValueError(f"图片格式与扩展名不一致：{path}")
    if suffix in TEXT:
        if SECRET.search(data):
            raise ValueError(f"检测到疑似凭据，请移除后重试：{path}")
        data.decode("utf-8")


def check_page(files: dict[str, bytes]) -> None:
    import posixpath

    if not files.get("index.html", b"").strip():
        raise ValueError("缺少入口 index.html。")
    for name, data in files.items():
        if not name.lower().endswith(".html"):
            continue
        for ref in REFERENCE.findall(data.decode()):
            parsed = urlsplit(html.unescape(ref))
            if parsed.scheme in ("data", "https") or ref.startswith("#"):
                continue
            if parsed.scheme or parsed.netloc:
                raise ValueError(f"请替换非 HTTPS 或本地资源：{name}")
            path = posixpath.normpath(posixpath.join("/", posixpath.dirname(name), unquote(parsed.path)))
            if path.lstrip("/") not in files:
                raise ValueError(f"请补齐 {name} 引用的文件：{path}")


def image_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    raise ValueError("封面需要 PNG、JPEG 或 WebP 图片。")


@dataclass(frozen=True)
class Bundle:
    slug: str
    title: str
    summary: str
    kind: str
    files: dict[str, bytes]
    cover: bytes
    original: bytes | None = None

    def __post_init__(self):
        if (not all(isinstance(v, str) for v in (self.slug, self.title, self.summary, self.kind))
                or not re.fullmatch(SLUG, self.slug) or len(self.slug) > 40
                or not 1 <= len(self.title.strip()) <= 100 or not 1 <= len(self.summary.strip()) <= 300
                or self.kind not in ("slides", "game", "website")):
            raise ValueError("请检查作品类型、标题、简介与英文短名。")
        if SECRET.search((self.title + " " + self.summary).encode()):
            raise ValueError("标题或简介中疑似包含凭据。")
        if len(self.cover) > 4 * 1024**2:
            raise ValueError("封面超过 4 MiB，请压缩图片。")
        image_type(self.cover)
        if not 1 <= len(self.files) <= MAX_SITE_FILES:
            raise ValueError(f"请提供 1 至 {MAX_SITE_FILES} 个静态文件。")
        if len({p.casefold() for p in self.files}) != len(self.files):
            raise ValueError("静态资源名称重复。")
        expanded = (sum(map(len, self.files.values())) + len(self.cover) + len(self.original or b"")
                    + len(json.dumps(self.metadata, ensure_ascii=False).encode()))
        if expanded > MAX_SITE_EXPANDED:
            raise ValueError("发布包展开后超过 192 MiB。")
        if self.original and len(self.original) > MAX_SITE_ASSET:
            raise ValueError("PPTX 原件超过 25 MiB。")
        if self.original is not None and (self.kind != "slides" or not self.original.startswith(b"PK\x03\x04")):
            raise ValueError("仅演示文稿可附加原始 PPTX。")
        for path, data in self.files.items():
            check_asset(path, data)
        check_page(self.files)

    @property
    def metadata(self):
        return dict(slug=self.slug, title=self.title, summary=self.summary, kind=self.kind)

    def encode(self) -> bytes:
        stream = io.BytesIO()
        with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
            archive.writestr("work.json", json.dumps(self.metadata, ensure_ascii=False))
            archive.writestr("cover", self.cover)
            if self.original:
                archive.writestr("original.pptx", self.original)
            for name, data in self.files.items():
                archive.writestr("site/" + name, data)
        if len(stream.getbuffer()) > MAX_SITE_ARCHIVE:
            raise ValueError("发布包超过 128 MiB，请压缩素材或去掉可选原件。")
        return stream.getvalue()

    @classmethod
    def decode(cls, data: bytes):
        if len(data) > MAX_SITE_ARCHIVE:
            raise ValueError("发布包超过 128 MiB。")
        try:
            with ZipFile(io.BytesIO(data)) as z:
                entries = z.infolist()
                if len(entries) > MAX_SITE_FILES + 3 or sum(i.file_size for i in entries) > MAX_SITE_EXPANDED:
                    raise ValueError("发布包展开后超出文件数或 192 MiB 限制。")
                names = set()
                for item in entries:
                    name = item.filename
                    if (name.casefold() in names or item.is_dir() or name != item.orig_filename
                            or stat.S_ISLNK(item.external_attr >> 16) or item.file_size > MAX_SITE_ASSET
                            or (name == "work.json" and item.file_size > 64 * 1024)
                            or (name == "cover" and item.file_size > 4 * 1024**2)
                            or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                            or not (name in ("work.json", "cover", "original.pptx") or name.startswith("site/"))):
                        raise ValueError("发布包包含不支持的文件或重复路径。")
                    names.add(name.casefold())
                info = json.loads(z.read("work.json"))
                if not isinstance(info, dict) or set(info) != {"slug", "title", "summary", "kind"}:
                    raise ValueError("请检查作品清单。")
                return cls(**info, files={n[5:]: z.read(n) for n in z.namelist() if n.startswith("site/")},
                           cover=z.read("cover"), original=z.read("original.pptx") if "original.pptx" in names else None)
        except (BadZipFile, KeyError, RuntimeError, EOFError, UnicodeError, json.JSONDecodeError, zlib.error) as exc:
            raise ValueError("发布包损坏或缺少必要文件。") from exc

    def assets(self, original: bool) -> dict[str, bytes]:
        if not original:
            return self.files
        if not self.original:
            raise ValueError("发布包未附带原始 PPTX。")
        page = self.files["index.html"].replace(b"<!--download-->", b'<a download href="slides.pptx">PPTX</a>')
        return {**self.files, "index.html": page, "slides.pptx": self.original}

    def revision(self, original: bool) -> str:
        files = {k: sha256(v).hexdigest() for k, v in self.assets(original).items()}
        return sha256(json.dumps([self.metadata, files, sha256(self.cover).hexdigest()],
                                 sort_keys=True).encode()).hexdigest()
