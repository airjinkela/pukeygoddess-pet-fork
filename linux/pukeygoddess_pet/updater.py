"""Minimal GitHub Releases update check (no api.github.com rate limit).

Follows the same trick as the Windows updater: probe the
``/releases/latest`` URL and read its 302 Location header for the tag.
"""
from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass

RELEASES_LATEST_URL = "https://github.com/NagasakiS0y0/pukeygoddess-pet/releases/latest"
RELEASES_PAGE_URL = "https://github.com/NagasakiS0y0/pukeygoddess-pet/releases"

CURRENT_VERSION = "1.5.0"


@dataclass
class UpdateResult:
    message: str
    url: str = ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _parse_version(tag: str):
    v = tag.lstrip("vVOL").split("-")[0]
    parts = v.split(".")
    out = []
    for p in parts[:3]:
        try:
            out.append(int(p))
        except ValueError:
            out.append(0)
    while len(out) < 3:
        out.append(0)
    return tuple(out)


def check_for_updates() -> UpdateResult:
    try:
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            resp = opener.open(RELEASES_LATEST_URL, timeout=8)
            final_url = resp.geturl()
            resp.close()
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                final_url = e.headers.get("Location", "")
            else:
                raise
        if "/releases/tag/" not in final_url:
            return UpdateResult("未找到最新 Release 信息。", RELEASES_PAGE_URL)
        tag = final_url.rsplit("/releases/tag/", 1)[1].strip("/")
        if _parse_version(tag) > _parse_version(CURRENT_VERSION):
            return UpdateResult(f"发现新版本 {tag}（当前 {CURRENT_VERSION}）。", final_url)
        return UpdateResult(f"已是最新版本（{CURRENT_VERSION}）。")
    except Exception as exc:
        return UpdateResult(f"检查更新失败: {exc}", RELEASES_PAGE_URL)
