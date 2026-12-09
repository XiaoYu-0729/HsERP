"""图形验证码。

* 服务端生成 4 位随机码，答案只存在缓存里（默认 Redis），3 分钟过期；
* 校验成功即删除（一次性），避免同一个验证码被复用撞库；
* 渲染优先用 Pillow 出 PNG；Pillow 缺失时降级为 SVG（仍带干扰线，但字符是矢量文本，
  安全性弱于位图，因此仅在依赖缺失时兜底）。

关于 ``AUTH_CAPTCHA_FORMAT``：
默认 ``png``（位图，抗机器识别）。
开发/自动化环境可以显式设成 ``svg``，此时字符以矢量文本输出、可被脚本读取，
用于端到端联调自动填验证码；生产环境（``config/settings/prod.py``）强制为 ``png``。
"""
from __future__ import annotations

import base64
import io
import random
import secrets
import uuid

from django.conf import settings
from django.core.cache import cache

CAPTCHA_KEY = "auth:captcha:{cid}"
# 去掉 0/O、1/I 等易混淆字符，减少用户输错
CHARS = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
FONT_CANDIDATES = (
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/consolab.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)


def generate() -> dict:
    length = settings.AUTH_CAPTCHA_LENGTH
    code = "".join(secrets.choice(CHARS) for _ in range(length))
    cid = uuid.uuid4().hex

    cache.set(CAPTCHA_KEY.format(cid=cid), code.upper(), timeout=settings.AUTH_CAPTCHA_TTL)
    return {
        "captchaId": cid,
        "image": _render(code),
        "expiresIn": settings.AUTH_CAPTCHA_TTL,
    }


def verify(cid: str, code: str) -> bool:
    """校验并作废。任何一步失败都返回 False，不区分「过期」与「错误」。"""
    if not cid or not code:
        return False
    key = CAPTCHA_KEY.format(cid=cid)
    expected = cache.get(key)
    cache.delete(key)
    if not expected:
        return False
    return str(code).strip().upper() == expected


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------
def _render(code: str) -> str:
    """按配置选择渲染格式。

    ``AUTH_CAPTCHA_FORMAT=svg`` 时直接输出矢量文本（供自动化联调读取）；
    默认 png；Pillow 不可用时无条件降级 SVG，避免验证码服务整体挂掉。
    """
    fmt = (getattr(settings, "AUTH_CAPTCHA_FORMAT", "png") or "png").lower()
    if fmt == "svg":
        return _render_svg(code)
    try:
        return _render_png(code)
    except Exception:  # noqa: BLE001 - 字体/依赖异常时降级，不影响登录主流程
        return _render_svg(code)


def _load_font(size: int):
    from PIL import ImageFont

    for path in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _render_png(code: str) -> str:
    from PIL import Image, ImageDraw

    width, height = 128, 44
    image = Image.new("RGB", (width, height), (246, 248, 252))
    draw = ImageDraw.Draw(image)

    # 干扰线
    for _ in range(6):
        draw.line(
            [(random.randint(0, width), random.randint(0, height)) for _ in range(2)],
            fill=(random.randint(140, 200), random.randint(150, 210), random.randint(170, 230)),
            width=1,
        )
    # 噪点
    for _ in range(180):
        draw.point((random.randint(0, width), random.randint(0, height)),
                   fill=(random.randint(150, 220),) * 3)

    font = _load_font(28)
    step = width // (len(code) + 1)
    for index, char in enumerate(code):
        layer = Image.new("RGBA", (32, 34), (0, 0, 0, 0))
        ImageDraw.Draw(layer).text((2, 0), char, font=font,
                                   fill=(random.randint(20, 90), random.randint(20, 90), random.randint(70, 150), 255))
        layer = layer.rotate(random.randint(-22, 22), expand=False, resample=Image.BICUBIC)
        image.paste(layer, (step * (index + 1) - 18, random.randint(3, 8)), layer)

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def _render_svg(code: str) -> str:
    width, height = 128, 44
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">',
             f'<rect width="100%" height="100%" fill="#f6f8fc"/>']
    for _ in range(5):
        x1, y1 = random.randint(0, width), random.randint(0, height)
        x2, y2 = random.randint(0, width), random.randint(0, height)
        parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#b9c6db"/>')
    step = width // (len(code) + 1)
    for index, char in enumerate(code):
        angle = random.randint(-20, 20)
        x = step * (index + 1) - 10
        parts.append(
            f'<text x="{x}" y="32" font-family="Verdana,Arial,sans-serif" font-size="26" '
            f'font-weight="bold" fill="#2b4a7d" transform="rotate({angle} {x} 26)">{char}</text>'
        )
    parts.append("</svg>")
    return "data:image/svg+xml;base64," + base64.b64encode("".join(parts).encode()).decode()
