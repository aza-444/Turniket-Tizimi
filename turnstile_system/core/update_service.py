"""Dastur yangilanishlarini GitHub Releases orqali tekshirish servisi."""

import re
from typing import Dict, List, Tuple

import requests

APP_VERSION = "2.0.0"
GITHUB_REPO = "aza-444/Turniket-Tizimi"
GITHUB_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"


def parse_version(version_str: str) -> Tuple[int, ...]:
    """Versiya satrini solishtiriladigan sonli kortejga aylantiradi."""
    cleaned = (version_str or "").strip().lstrip("vV")
    nums = [int(x) for x in re.findall(r"\d+", cleaned)]
    return tuple(nums) if nums else (0,)


def check_for_updates(timeout: int = 8) -> Dict:
    """GitHub Releases dan eng so'nggi versiyani tekshiradi."""
    try:
        resp = requests.get(
            GITHUB_RELEASE_API,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"SmartControl/{APP_VERSION}",
            },
            timeout=timeout,
        )
        if resp.status_code != 200:
            return {
                "ok": False,
                "current_version": APP_VERSION,
                "latest_version": APP_VERSION,
                "has_update": False,
                "release_name": "",
                "release_notes": "",
                "html_url": f"https://github.com/{GITHUB_REPO}/releases",
                "published_at": "",
                "assets": [],
                "error": f"GitHub API javob kodi: {resp.status_code}",
            }

        data = resp.json()
        tag = str(data.get("tag_name") or "").strip()
        latest_ver = tag.lstrip("vV") or APP_VERSION
        has_update = parse_version(latest_ver) > parse_version(APP_VERSION)

        assets: List[Dict] = []
        for a in data.get("assets") or []:
            size_mb = round(float(a.get("size") or 0) / (1024 * 1024), 1)
            assets.append({
                "name": a.get("name", ""),
                "size_mb": size_mb,
                "download_url": a.get("browser_download_url", ""),
            })

        return {
            "ok": True,
            "current_version": APP_VERSION,
            "latest_version": latest_ver,
            "has_update": has_update,
            "release_name": data.get("name") or tag or f"v{latest_ver}",
            "release_notes": data.get("body") or "",
            "html_url": data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases",
            "published_at": (data.get("published_at") or "")[:10],
            "assets": assets,
            "error": "",
        }
    except Exception as exc:
        return {
            "ok": False,
            "current_version": APP_VERSION,
            "latest_version": APP_VERSION,
            "has_update": False,
            "release_name": "",
            "release_notes": "",
            "html_url": f"https://github.com/{GITHUB_REPO}/releases",
            "published_at": "",
            "assets": [],
            "error": str(exc),
        }
