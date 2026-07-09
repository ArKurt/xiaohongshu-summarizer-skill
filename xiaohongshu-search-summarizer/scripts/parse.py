import json
import os
import sys
import requests
from urllib.parse import urlparse, unquote


ALLOWED_IMAGE_DOMAINS = ("xhscdn.com", "xiaohongshu.com")
DEFAULT_IMAGE_BYTES = 15 * 1024 * 1024
LARGE_IMAGE_BYTES = 50 * 1024 * 1024
IMAGE_SIGNATURES = (
    (b"\xff\xd8\xff", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
    (b"RIFF", ".webp"),
    (b"BM", ".bmp"),
)
CONTENT_TYPE_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
}


def is_safe_image_url(url):
    """Validate that an image URL is from a known Xiaohongshu domain and uses HTTPS."""
    try:
        parsed = urlparse(url)
        if parsed.scheme != "https":
            return False
        hostname = (parsed.hostname or "").lower().rstrip(".")
        return any(
            hostname == domain or hostname.endswith(f".{domain}")
            for domain in ALLOWED_IMAGE_DOMAINS
        )
    except Exception:
        return False


def _image_extension_from_response(url, content_type, content):
    """Pick a file extension from trusted response metadata and image signatures."""
    if content_type:
        mime = content_type.split(";", 1)[0].strip().lower()
        if mime in CONTENT_TYPE_EXTENSIONS:
            return CONTENT_TYPE_EXTENSIONS[mime]

    for signature, ext in IMAGE_SIGNATURES:
        if content.startswith(signature):
            if ext == ".webp" and content[8:12] != b"WEBP":
                continue
            return ext

    path = unquote(urlparse(url).path).lower()
    _, ext = os.path.splitext(path)
    if ext in CONTENT_TYPE_EXTENSIONS.values():
        return ext

    return ".jpg"


def download_image(img_url, img_path, headers):
    """Download an allowlisted image URL with size and content validation."""
    if not is_safe_image_url(img_url):
        raise ValueError(f"untrusted image URL: {img_url}")

    large_mode = False
    with requests.get(
        img_url,
        headers=headers,
        timeout=10,
        allow_redirects=False,
        stream=True,
    ) as res:
        if res.status_code != 200:
            raise RuntimeError(f"HTTP {res.status_code}")

        content_type = res.headers.get("Content-Type", "")
        if content_type and not content_type.lower().startswith("image/"):
            raise RuntimeError(f"unexpected Content-Type: {content_type}")

        content_length = res.headers.get("Content-Length")
        if content_length:
            declared_size = int(content_length)
            if declared_size > LARGE_IMAGE_BYTES:
                raise RuntimeError(f"image too large: {declared_size} bytes")
            if declared_size > DEFAULT_IMAGE_BYTES:
                large_mode = True
                print(
                    f"Large image mode enabled for {img_url}: "
                    f"{declared_size} bytes declared",
                    file=sys.stderr,
                )

        chunks = []
        total = 0
        for chunk in res.iter_content(chunk_size=8192):
            if not chunk:
                continue
            total += len(chunk)
            if total > LARGE_IMAGE_BYTES:
                raise RuntimeError(f"image too large: exceeds {LARGE_IMAGE_BYTES} bytes")
            if not large_mode and total > DEFAULT_IMAGE_BYTES:
                large_mode = True
                print(
                    f"Large image mode enabled for {img_url}: "
                    f"stream exceeded {DEFAULT_IMAGE_BYTES} bytes",
                    file=sys.stderr,
                )
            chunks.append(chunk)

    content = b"".join(chunks)
    if not any(
        content.startswith(signature)
        and (ext != ".webp" or content[8:12] == b"WEBP")
        for signature, ext in IMAGE_SIGNATURES
    ):
        raise RuntimeError("response is not a recognized image")

    ext = _image_extension_from_response(img_url, content_type, content)
    final_path = os.path.splitext(img_path)[0] + ext
    with open(final_path, "wb") as img_f:
        img_f.write(content)
    return final_path


def _extract_playwright_json(text):
    if "### Ran Playwright code" in text:
        text = text.split("### Ran Playwright code")[0]
    if "### Result" in text:
        text = text.split("### Result", 1)[1].strip()

    text = text.strip()
    if text.startswith('"') and text.endswith('"'):
        import ast

        try:
            text = ast.literal_eval(text)
        except (SyntaxError, ValueError):
            pass
    return json.loads(text)


def generate_report(keyword, json_path, output_dir):
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        print(f"File {json_path} not found.")
        return 1

    try:
        data = _extract_playwright_json(text)
    except json.JSONDecodeError as e:
        print(f"JSON decode failed: {e}")
        return 1

    os.makedirs(output_dir, exist_ok=True)

    md_filename = f"{keyword.replace(' ', '_')}_raw_data.md"
    md_path = os.path.join(output_dir, md_filename)

    output_md = f"# 小红书「{keyword}」搜索原始数据提取\n\n"
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko)"
    }

    count = 0
    for i, post in enumerate(data):
        if not isinstance(post, dict):
            continue

        count += 1
        title = post.get("title", f"帖子 {i+1}")
        desc = post.get("desc", "")
        images = post.get("images", [])

        output_md += f"## {count}. {title}\n\n"

        desc_lines = desc.split("\\n") if "\\n" in desc else desc.split("\n")
        for line in desc_lines:
            line = line.strip()
            if not line:
                continue
            if line.startswith("#"):
                continue
            output_md += f"> {line}\n"
        output_md += "\n"

        comments = post.get("comments", [])
        if comments:
            output_md += "**💬 Top 评论：**\n"
            for c in comments:
                user = c.get("user", "User")
                content = c.get("content", "").replace("\n", " ")
                output_md += f"- **{user}**: {content}\n"
            output_md += "\n"

        for j, img_url in enumerate(images):
            try:
                img_path = os.path.join(output_dir, f"post_{count}_img_{j+1}")
                saved_path = download_image(img_url, img_path, headers)
                output_md += f"![图 {j+1}]({saved_path})\n"
            except Exception as e:
                print(f"Skipping image {img_url}: {e}", file=sys.stderr)

        output_md += "\n---\n\n"

    with open(md_path, "w", encoding="utf-8") as f:
        f.write(output_md)

    print(f"Report generated successfully at: {md_path}")
    return 0


def main(argv=None):
    argv = argv or sys.argv[1:]
    if len(argv) < 3:
        print("Usage: parse.py <keyword> <json_file_path> <output_dir>")
        return 1
    return generate_report(argv[0], argv[1], argv[2])


if __name__ == "__main__":
    sys.exit(main())
