"""Publish the weekly review: a Facebook Page Reel and, if configured, an Instagram carousel."""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import os
import time
from pathlib import Path

import requests

GRAPH_VERSION = "v26.0"
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"
RUPLOAD = f"https://rupload.facebook.com/video-upload/{GRAPH_VERSION}"


def _env(*names: str) -> str:
    for n in names:
        v = (os.getenv(n) or "").strip()
        if v:
            return v
    return ""


def _token() -> str:
    return _env("META_ACCESS_TOKEN", "FACEBOOK_PAGE_TOKEN", "FB_PAGE_ACCESS_TOKEN")


def _check(resp: requests.Response, what: str) -> dict:
    if not resp.ok:
        # Meta error bodies never include the access token, so this is safe for public logs
        print(f"Meta API error during {what}: HTTP {resp.status_code}: {resp.text[:1000]}")
    resp.raise_for_status()
    return resp.json() if resp.content else {}


# ----- Facebook ----------------------------------------------------------------------
def facebook_page_token() -> str:
    """The Page's own token, which Facebook needs for posting video: FACEBOOK_PAGE_TOKEN if set,
    otherwise fetched with META_ACCESS_TOKEN (as the daily reel does)."""
    given = _env("FACEBOOK_PAGE_TOKEN", "FB_PAGE_ACCESS_TOKEN")
    if given:
        return given
    page_id, user_token = _env("FACEBOOK_PAGE_ID", "FB_PAGE_ID"), _env("META_ACCESS_TOKEN")
    if not page_id or not user_token:
        raise RuntimeError("Missing FACEBOOK_PAGE_ID or META_ACCESS_TOKEN for Facebook.")
    data = _check(requests.get(f"{GRAPH}/{page_id}", params={"fields": "access_token", "access_token": user_token},
                               timeout=30), "Facebook Page token lookup")
    token = str(data.get("access_token") or "")
    if not token:
        raise RuntimeError("META_ACCESS_TOKEN can't get a token for the Page; check it can manage the Page.")
    return token


def publish_facebook_reel(video: Path, description: str) -> str:
    page_id = _env("FACEBOOK_PAGE_ID", "FB_PAGE_ID")
    token = facebook_page_token()
    if not page_id:
        raise RuntimeError("Missing FACEBOOK_PAGE_ID for Facebook.")

    start = _check(
        requests.post(f"{GRAPH}/{page_id}/video_reels",
                      data={"upload_phase": "start", "access_token": token}, timeout=60),
        "Facebook reel start",
    )
    video_id = start.get("video_id")
    if not video_id:
        raise RuntimeError(f"Unexpected Facebook reel start response: {start}")

    payload = video.read_bytes()
    upload = _check(
        requests.post(
            start.get("upload_url") or f"{RUPLOAD}/{video_id}",
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(len(payload)),
                "Content-Type": "application/octet-stream",
            },
            data=payload,
            timeout=300,
        ),
        "Facebook reel upload",
    )
    if not upload.get("success", True):
        raise RuntimeError(f"Facebook reel upload failed: {upload}")

    _check(
        requests.post(
            f"{GRAPH}/{page_id}/video_reels",
            data={
                "upload_phase": "finish",
                "video_id": video_id,
                "video_state": "PUBLISHED",
                "description": description,
                "access_token": token,
            },
            timeout=60,
        ),
        "Facebook reel finish",
    )
    print(f"Facebook reel submitted: video {video_id}")

    # Processing happens on Meta's side; report the status for the log, but don't fail on it.
    for _ in range(30):
        time.sleep(10)
        try:
            st = requests.get(f"{GRAPH}/{video_id}", params={"fields": "status", "access_token": token}, timeout=30)
            status = (st.json() or {}).get("status", {}) if st.ok else {}
        except Exception:  # noqa: BLE001
            status = {}
        video_status = status.get("video_status")
        print(f"Facebook reel status: {video_status or status or 'unknown'}")
        if video_status in ("ready", "published") or status.get("publishing_phase", {}).get("status") == "complete":
            break
        if video_status == "error":
            raise RuntimeError(f"Facebook reel processing failed: {status}")
    return str(video_id)


# ----- R2 (public URL for Instagram) ---------------------------------------------------
def _sign_s3_v4(method: str, host: str, uri: str, payload: bytes, access_key: str, secret_key: str,
                content_type: str, region: str = "auto") -> dict[str, str]:
    now = dt.datetime.now(dt.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(payload).hexdigest()
    canonical_headers = f"host:{host}\nx-amz-content-sha256:{payload_hash}\nx-amz-date:{amz_date}\n"
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = f"{method}\n{uri}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"
    scope = f"{date_stamp}/{region}/s3/aws4_request"
    to_sign = f"AWS4-HMAC-SHA256\n{amz_date}\n{scope}\n{hashlib.sha256(canonical_request.encode()).hexdigest()}"

    def _h(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode(), hashlib.sha256).digest()

    k = _h(_h(_h(_h(f"AWS4{secret_key}".encode(), date_stamp), region), "s3"), "aws4_request")
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    return {
        "Authorization": f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={signed_headers}, Signature={sig}",
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
        "Content-Type": content_type,
    }


def _r2_request(method: str, key: str, payload: bytes = b"", content_type: str = "video/mp4") -> requests.Response:
    account = _env("R2_ACCOUNT_ID")
    bucket = _env("R2_BUCKET_NAME")
    access = _env("R2_ACCESS_KEY_ID")
    secret = _env("R2_SECRET_ACCESS_KEY")
    host = f"{account}.r2.cloudflarestorage.com"
    uri = f"/{bucket}/{key}"
    headers = _sign_s3_v4(method, host, uri, payload, access, secret, content_type)
    return requests.request(method, f"https://{host}{uri}", data=payload or None, headers=headers, timeout=300)


def r2_configured() -> bool:
    return all(_env(n) for n in ("R2_ACCOUNT_ID", "R2_BUCKET_NAME", "R2_ACCESS_KEY_ID",
                                  "R2_SECRET_ACCESS_KEY", "R2_PUBLIC_BASE_URL"))


# ----- Instagram -------------------------------------------------------------------------
def instagram_configured() -> bool:
    return bool(_env("IG_USER_ID") and _token() and r2_configured())


def publish_instagram_carousel(images: list[Path], caption: str, key_prefix: str) -> str:
    """Post the page slides as one Instagram carousel (2-10 JPEGs, 4:5)."""
    ig_user = _env("IG_USER_ID")
    token = _token()
    images = images[:10]
    if len(images) < 2:
        raise RuntimeError("An Instagram carousel needs at least two images.")
    keys = []
    try:
        children = []
        for i, img in enumerate(images, start=1):
            key = f"weekly-review/{key_prefix}/slide_{i:02d}.jpg"
            _r2_request("PUT", key, img.read_bytes(), content_type="image/jpeg").raise_for_status()
            keys.append(key)
            url = f"{_env('R2_PUBLIC_BASE_URL').rstrip('/')}/{key}"
            child = _check(requests.post(f"{GRAPH}/{ig_user}/media",
                                         data={"image_url": url, "is_carousel_item": "true",
                                               "access_token": token}, timeout=60),
                           f"Instagram carousel slide {i}")
            children.append(child["id"])
        container = _check(requests.post(f"{GRAPH}/{ig_user}/media",
                                         data={"media_type": "CAROUSEL", "children": ",".join(children),
                                               "caption": caption[:2200], "access_token": token},
                                         timeout=60), "Instagram carousel container")
        creation_id = container["id"]
        for _ in range(30):  # images are usually ready within seconds
            st = _check(requests.get(f"{GRAPH}/{creation_id}",
                                     params={"fields": "status_code", "access_token": token}, timeout=30),
                        "Instagram carousel status")
            if st.get("status_code") == "FINISHED":
                break
            if st.get("status_code") in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram carousel processing failed: {st}")
            time.sleep(5)
        pub = _check(requests.post(f"{GRAPH}/{ig_user}/media_publish",
                                   data={"creation_id": creation_id, "access_token": token}, timeout=60),
                     "Instagram publish")
        media_id = str(pub.get("id") or creation_id)
        print(f"Published Instagram carousel {media_id} ({len(children)} slides)")
        return media_id
    finally:
        for key in keys:
            try:
                _r2_request("DELETE", key)
            except Exception as exc:  # noqa: BLE001
                print(f"Warning: could not delete {key} from R2: {exc}")


def check_connections() -> bool:
    """Check the secrets work without posting anything. Prints one line per check."""
    ok = True

    def report(name: str, good: bool, detail: str) -> None:
        nonlocal ok
        ok = ok and good
        print(f"{'OK  ' if good else 'FAIL'} {name}: {detail}")

    token = _token()
    page_id = _env("FACEBOOK_PAGE_ID", "FB_PAGE_ID")
    if not token or not page_id:
        report("Facebook", False, "FACEBOOK_PAGE_ID or META_ACCESS_TOKEN is missing")
    else:
        resp = requests.get(f"{GRAPH}/{page_id}", params={"fields": "name", "access_token": token}, timeout=30)
        report("Facebook page", resp.ok, resp.json().get("name", "") if resp.ok else resp.text[:300])
        try:
            facebook_page_token()
            report("Facebook Page token", True, "available for posting the reel")
        except Exception as exc:  # noqa: BLE001
            report("Facebook Page token", False, type(exc).__name__)  # the message could hold the token in a URL

    ig_user = _env("IG_USER_ID")
    if not ig_user:
        report("Instagram", False, "IG_USER_ID is missing (the carousel will be skipped)")
    elif token:
        resp = requests.get(f"{GRAPH}/{ig_user}", params={"fields": "username", "access_token": token}, timeout=30)
        report("Instagram account", resp.ok, "@" + resp.json().get("username", "") if resp.ok else resp.text[:300])

    missing = [n for n in ("R2_ACCOUNT_ID", "R2_BUCKET_NAME", "R2_ACCESS_KEY_ID",
                           "R2_SECRET_ACCESS_KEY", "R2_PUBLIC_BASE_URL") if not _env(n)]
    if missing:
        report("R2", False, "missing " + ", ".join(missing))
    else:
        key = "weekly-review/connection-check.txt"
        try:
            put = _r2_request("PUT", key, b"Brochfax connection check", content_type="text/plain")
            if not put.ok:
                report("R2 upload", False, f"HTTP {put.status_code}: {put.text[:300]}")
            else:
                url = f"{_env('R2_PUBLIC_BASE_URL').rstrip('/')}/{key}"
                got = requests.get(url, timeout=30)
                report("R2 upload", True, "accepted")
                report("R2 public link", got.ok and b"Brochfax" in got.content,
                       "Instagram can fetch the slides" if got.ok else f"HTTP {got.status_code} from {url}")
            _r2_request("DELETE", key)
        except Exception as exc:  # noqa: BLE001
            report("R2", False, str(exc)[:300])
    return ok
