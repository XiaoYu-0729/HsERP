"""端到端联调验证：走 Vite 代理（127.0.0.1:5173）访问后端，验证前后端在同一源下的行为。

    python scripts/e2e_proxy_check.py

验证点：代理转发、验证码下发、登录下发 HttpOnly Cookie、Bearer 访问、
refresh 轮换（Cookie 被替换）、登出后 refresh 失效。
注意：需要先后启动 Django(8000) 与 Vite(5173)。
"""
from __future__ import annotations

import base64
import http.cookiejar
import json
import re
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:5173/api"


def build_opener():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar)), jar


def call(opener, method: str, path: str, payload: dict | None = None, token: str = ""):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(f"{BASE}{path}", data=data, method=method)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with opener.open(request, timeout=15) as response:
            return json.loads(response.read().decode()), response.headers
    except urllib.error.HTTPError as exc:
        return json.loads(exc.read().decode()), exc.headers


def captcha_code(image: str) -> str:
    """拿到验证码明文。

    后端配置 ``AUTH_CAPTCHA_FORMAT=svg`` 时，字符以矢量文本输出，可以直接读出来；
    生产是位图（png），客户端无法识别，此时提示改配置或临时关闭验证码。
    """
    if image.startswith("data:image/svg"):
        raw = base64.b64decode(image.split(",", 1)[1])
        return "".join(re.findall(r">([A-Z0-9])</text>", raw.decode()))
    raise SystemExit(
        "当前验证码是位图（png），脚本无法自动识别。\n"
        "  本地联调：在后端 .env 里设 AUTH_CAPTCHA_FORMAT=svg，或设 AUTH_CAPTCHA_ENABLED=0 关闭验证码。"
    )


def main() -> None:
    opener, jar = build_opener()
    ok, fail = [], []

    def check(name, condition, detail=""):
        (ok if condition else fail).append(name)
        print(f"  [{'PASS' if condition else 'FAIL'}] {name} {detail}")

    print("\n== 通过 Vite 代理的登录链路 ==")
    cap, _ = call(opener, "GET", "/auth/captcha/")
    code = captcha_code(cap["data"]["image"])
    check("验证码可下发", len(code) == 4, code)

    login, headers = call(opener, "POST", "/auth/login/", {
        "username": "admin", "password": "Admin123456",
        "captchaId": cap["data"]["captchaId"], "captchaCode": code, "remember": False,
    })
    check("登录成功", login["code"] == 200, login["msg"])
    token = login["data"]["accessToken"]
    set_cookie = headers.get("Set-Cookie", "")
    check("Cookie 含 HttpOnly", "HttpOnly" in set_cookie, set_cookie[:80])

    boot, _ = call(opener, "GET", "/menus/bootstrap/", token=token)
    check("Bearer 访问首屏数据", boot["code"] == 200, boot["msg"])
    check("返回侧边栏菜单", len(boot["data"]["menus"]) > 0, str(len(boot["data"]["menus"])))
    check("返回顶栏配置", len(boot["data"]["topbars"]) > 0, str(list(boot["data"]["topbars"].values())[:1]))

    before = jar._cookies
    refreshed, headers2 = call(opener, "POST", "/auth/refresh/")
    check("refresh 成功", refreshed["code"] == 200, refreshed["msg"])
    check("refresh 轮换了 access_token", refreshed["data"]["accessToken"] != token)
    check("响应重新下发 Cookie", headers2.get("Set-Cookie", "") != "")

    new_token = refreshed["data"]["accessToken"]
    profile, _ = call(opener, "GET", "/auth/profile/", token=new_token)
    check("新 access_token 可用", profile["code"] == 200, profile["msg"])

    out, _ = call(opener, "POST", "/auth/logout/")
    check("登出成功", out["code"] == 200, out["msg"])
    after, _ = call(opener, "POST", "/auth/refresh/")
    check("登出后 refresh 失效", after["code"] == 401, str(after["code"]))

    print(f"\n通过 {len(ok)} 项，失败 {len(fail)} 项")
    for item in fail:
        print("  - " + item)


if __name__ == "__main__":
    main()
