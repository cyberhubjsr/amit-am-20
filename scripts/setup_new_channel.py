import argparse
import json
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]

CHANNEL_CONFIGS = {
    "gearlab": {
        "expected_label": "GearLab USA",
        "token_file": "youtube_token_gearlab.json",
        "banner_file": "assets/gearlab_banner.png",
        "watermark_file": "assets/gearlab_watermark.png",
        "forbidden_substrings": ["wisebuyer", "desktech", "desk tech", "homelab", "home lab"],
        "description": (
            "Welcome to GearLab USA! We break down the best cordless power tools, garage equipment, "
            "pressure washers, car jump starters, dash cams, and workshop gear on Amazon. No paid hype, "
            "no marketing fluff—just real torque & spec comparisons, durability checks, and honest "
            "Buy If / Skip If verdicts so you buy the right tool the first time.\n\n"
            "New Top 5 garage & tool buying guides every week!"
        ),
        "keywords": (
            '"power tools" "cordless drill" "garage tools" "car accessories" "pressure washer" '
            '"jump starter" "tool reviews" "best tools amazon" "workshop gear" "gearlab usa"'
        ),
    },
    "homelab": {
        "expected_label": "HomeLab USA",
        "token_file": "youtube_token_homelab.json",
        "banner_file": "assets/homelab_banner.png",
        "watermark_file": "assets/homelab_watermark.png",
        "forbidden_substrings": ["wisebuyer", "desktech", "desk tech", "gearlab", "gear lab"],
        "description": (
            "Welcome to HomeLab USA! We break down the best smart home & kitchen appliances on Amazon—"
            "from espresso machines, air fryers, and ice makers to robot vacuums and HEPA air purifiers. "
            "No paid hype—just clear Top 5 comparisons, real capacity & performance specs, and honest "
            "Buy If / Skip If verdicts for modern American homes.\n\n"
            "New Top 5 home & kitchen appliance guides every week!"
        ),
        "keywords": (
            '"kitchen appliances" "home appliances" "espresso machine" "air purifier" "robot vacuum" '
            '"air fryer" "smart home" "amazon home finds" "appliance reviews" "homelab usa"'
        ),
    },
}


def run_threaded_oauth(secrets_path: Path, port: int) -> Credentials:
    flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), SCOPES)
    redirect_uri = f"http://127.0.0.1:{port}/"
    flow.redirect_uri = redirect_uri
    auth_url, _ = flow.authorization_url(prompt="consent", access_type="offline")

    captured = {"path": None}
    done_evt = threading.Event()

    class OAuthHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if "code=" in self.path or "error=" in self.path:
                captured["path"] = self.path
                msg = b"<html><body style='font-family:sans-serif;padding:40px'><h2>Authentication complete! You may close this tab.</h2></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)
                done_evt.set()
            else:
                self.send_response(204)
                self.end_headers()

        def log_message(self, fmt, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", port), OAuthHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    print(f"AUTH_URL: {auth_url}", flush=True)
    try:
        webbrowser.open(auth_url)
    except Exception:
        pass

    if not done_evt.wait(timeout=600):
        server.shutdown()
        raise TimeoutError("Timed out waiting for OAuth callback")

    server.shutdown()
    full_resp = f"https://127.0.0.1:{port}{captured['path']}"
    flow.fetch_token(authorization_response=full_resp)
    return flow.credentials


def set_watermark(creds: Credentials, ch_id: str, wm_path: Path):
    sess = AuthorizedSession(creds)
    wm_bytes = wm_path.read_bytes()
    meta = json.dumps(
        {
            "timing": {"type": "offsetFromStart", "offsetMs": 0},
            "position": {"type": "corner", "cornerPosition": "bottomRight"},
        }
    )
    boundary = "===ChannelWatermarkBoundary==="
    body = (
        f"--{boundary}\r\n"
        f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
        f"{meta}\r\n"
        f"--{boundary}\r\n"
        f"Content-Type: image/png\r\n\r\n"
    ).encode("utf-8") + wm_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

    resp = sess.post(
        f"https://www.googleapis.com/upload/youtube/v3/watermarks/set?channelId={ch_id}&uploadType=multipart",
        data=body,
        headers={"Content-Type": f"multipart/related; boundary={boundary}"},
    )
    if resp.status_code not in (200, 204):
        raise RuntimeError(f"Watermark upload failed ({resp.status_code}): {resp.text[:300]}")
    print(f"WATERMARK_SET_SUCCESSFULLY (HTTP {resp.status_code})", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", required=True, choices=list(CHANNEL_CONFIGS.keys()))
    parser.add_argument("--port", type=int, default=8769)
    args = parser.parse_args()

    cfg = CHANNEL_CONFIGS[args.channel]
    secrets_path = Path("client_secrets.json")
    token_path = Path(cfg["token_file"])

    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            creds = run_threaded_oauth(secrets_path, args.port)
        token_path.write_text(creds.to_json(), encoding="utf-8")

    yt = build("youtube", "v3", credentials=creds)
    ch_resp = yt.channels().list(part="snippet,brandingSettings", mine=True).execute()
    items = ch_resp.get("items", [])
    if not items:
        token_path.unlink(missing_ok=True)
        raise RuntimeError("No YouTube channel found for the selected account!")

    ch = items[0]
    ch_id = ch["id"]
    ch_title = ch["snippet"].get("title", "")
    ch_handle = ch["snippet"].get("customUrl", "")
    print(f"CONNECTED_CHANNEL: id={ch_id} | title={ch_title} | handle={ch_handle}", flush=True)

    combined = f"{ch_title} {ch_handle}".lower()
    for bad in cfg["forbidden_substrings"]:
        if bad in combined:
            token_path.unlink(missing_ok=True)
            raise RuntimeError(
                f"ABORTED: Selected existing channel '{ch_title}' ({ch_handle}) instead of '{cfg['expected_label']}'! "
                "Token deleted to protect existing channels."
            )

    banner_path = Path(cfg["banner_file"])
    print(f"Uploading banner {banner_path}...", flush=True)
    media = MediaFileUpload(str(banner_path), mimetype="image/png", resumable=True)
    ban_res = yt.channelBanners().insert(media_body=media).execute()
    banner_url = ban_res["url"]
    print(f"BANNER_UPLOADED: {banner_url}", flush=True)

    branding = ch.get("brandingSettings", {})
    branding.setdefault("channel", {})
    branding.setdefault("image", {})
    branding["channel"]["description"] = cfg["description"]
    branding["channel"]["keywords"] = cfg["keywords"]
    branding["channel"]["country"] = "US"
    branding["channel"]["defaultLanguage"] = "en"
    branding["image"]["bannerExternalUrl"] = banner_url

    yt.channels().update(
        part="brandingSettings",
        body={"id": ch_id, "brandingSettings": branding},
    ).execute()
    print("CHANNEL_BRANDING_UPDATED_SUCCESSFULLY!", flush=True)

    set_watermark(creds, ch_id, Path(cfg["watermark_file"]))
    print(f"ALL_DONE_FOR_{args.channel.upper()}!", flush=True)


if __name__ == "__main__":
    main()
