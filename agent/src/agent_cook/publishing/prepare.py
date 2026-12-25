"""Prepare screenshots or slides using the existing task sandbox only."""
from pathlib import PurePosixPath
from uuid import uuid4

from agent_cook.publishing.bundle import Bundle, check_asset, image_type
from agent_cook.sandbox.interface import Sandbox
from agent_cook.sandbox.limits import MAX_TRANSFER_BYTES, MAX_SITE_EXPANDED
from agent_cook.sandbox.paths import portable_path

_RENDER = """
import sys, pypdfium2 as pdf
doc = pdf.PdfDocument(sys.argv[1]+'.pdf')
assert 0 < len(doc) <= 100
for i, page in enumerate(doc):
    page.render(scale=min(1440/page.get_width(), 2160/page.get_height())).to_pil().convert('RGB').save(sys.argv[1]+str(i)+'.jpg',quality=84)
print(len(doc))
"""

_PLAYER = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>演示文稿</title>
<style>body{margin:0;background:#161622;color:white;display:grid;height:100dvh;grid-template-rows:1fr auto}
img{width:100%;height:100%;min-height:0;object-fit:contain}nav{display:flex;align-items:center;gap:1em;
justify-content:center;padding:12px;flex-wrap:wrap}button{padding:8px 14px}a{color:white}</style>
<img alt="幻灯片" src="0.jpg"><nav><button>上一页</button><span aria-live="polite"></span>
<button>下一页</button><button>全屏</button><!--download--></nav>
<script>
const [prev,next,full]=document.querySelectorAll("button"), count=__COUNT__;
let i=0,x;
function show(n){
 i=Math.min(count-1,Math.max(0,n));
 document.querySelector("img").src=i+".jpg";
 document.querySelector("span").textContent=(i+1)+" / "+count;
 prev.disabled=!i;next.disabled=i===count-1;
}
prev.onclick=()=>show(i-1);next.onclick=()=>show(i+1);
full.hidden=!document.fullscreenEnabled;
full.onclick=()=>document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen();
onkeydown=e=>{if(e.key==="ArrowLeft")show(i-1);if(e.key==="ArrowRight")show(i+1)};
ontouchstart=e=>x=e.touches[0].clientX;
ontouchend=e=>{const d=x-e.changedTouches[0].clientX;if(Math.abs(d)>50)show(i+Math.sign(d))};
show(0)
</script></html>"""


async def prepare(box: Sandbox, *, entry: str, slug: str, title: str, summary: str, kind: str,
                  assets=(), cover=None, include_original=False) -> Bundle:
    entry = portable_path(entry)
    data = await box.get_file(entry)
    prefix = "cook-" + uuid4().hex
    if kind == "slides":
        if not entry.lower().endswith(".pptx") or assets:
            raise ValueError("演示文稿请只选择 PPTX 入口。")
        await box.put_file(prefix + ".pptx", data)
        count = None
        for argv in (["soffice", "--headless", "--convert-to", "pdf:impress_pdf_Export", "--outdir", ".", prefix + ".pptx"],
                     ["python", "-I", "-c", _RENDER, prefix]):
            result = await box.exec(argv, cwd=".", timeout_seconds=120)
            if result.exit_code or result.timed_out:
                raise ValueError("无法渲染演示，请检查 LibreOffice、pypdfium2 和页数（最多 100 页）。")
            count = result.stdout.strip()
        if not count or not count.isdigit() or not 1 <= int(count) <= 100:
            raise ValueError("无法确认幻灯片数量。")
        files = {"index.html": _PLAYER.replace("__COUNT__", str(int(count))).encode()}
        for i in range(int(count)):
            page = await box.get_file(f"{prefix}{i}.jpg")
            image_type(page)
            files[f"{i}.jpg"] = page
            if sum(map(len, files.values())) > MAX_TRANSFER_BYTES:
                raise ValueError("幻灯片预览过大，请精简后重试。")
        shot = files["0.jpg"]
    else:
        if not entry.lower().endswith((".html", ".htm")) or include_original:
            raise ValueError("网页和游戏需要 HTML 入口。")
        root = PurePosixPath(entry).parent
        files = {"index.html": data}
        for item in assets:
            name = PurePosixPath(portable_path(item)).relative_to(root).as_posix()
            if name in files or item == entry:
                raise ValueError("请勿重复选取入口或资源。")
            files[name] = await box.get_file(item)
            check_asset(name, files[name])
            if sum(map(len, files.values())) > MAX_SITE_EXPANDED:
                raise ValueError("静态资源超过 192 MiB。")
        if not cover:
            cover = prefix + ".png"
            result = await box.request("playwright", {"path": entry, "screenshot": cover}, timeout_seconds=65)
            if result.get("page_errors"):
                raise ValueError("网页预览出现脚本错误，请修复后再发布。")
    if cover:
        shot = await box.get_file(cover)
    return Bundle(slug, title, summary, kind, files, shot, data if include_original else None)
