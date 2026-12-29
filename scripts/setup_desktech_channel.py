from pathlib import Path
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]

DESCRIPTION = (
    "Welcome to DeskTech USA! We break down the best PC peripherals, ergonomic office chairs, "
    "mechanical keyboards, monitors, and desk setup gear on Amazon. No fluff, no paid hype—"
    "just clear Top 5 comparisons, real specs, and honest Buy If / Skip If verdicts to help "
    "you build a cleaner, faster workspace.\n\n"
    "New Top 5 gear guides every week!"
)

KEYWORDS = (
    '"desk setup" "pc accessories" "mechanical keyboard" "ergonomic office chair" '
    '"gaming monitor" "tech reviews" "best desk gear" "amazon tech finds" '
    '"home office setup" "desktech usa"'
)


def main():
    secrets_path = Path("client_secrets.json")
    token_path = Path("youtube_token_desktech.json")

    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), SCOPES)
            creds = flow.run_local_server(port=8765, open_browser=True, prompt="consent")
        token_path.write_text(creds.to_json(), encoding="utf-8")

    yt = build("youtube", "v3", credentials=creds)

    ch_resp = yt.channels().list(part="snippet,brandingSettings", mine=True).execute()
    items = ch_resp.get("items", [])
    if not items:
        raise RuntimeError("No YouTube channel found for the selected account!")

    ch = items[0]
    ch_id = ch["id"]
    ch_title = ch["snippet"].get("title", "")
    ch_handle = ch["snippet"].get("customUrl", "")
    print(f"CONNECTED_CHANNEL: id={ch_id} | title={ch_title} | handle={ch_handle}", flush=True)

    if "wisebuyer" in ch_title.lower() or "wisebuyer" in ch_handle.lower():
        token_path.unlink(missing_ok=True)
        raise RuntimeError(
            "ABORTED: You selected @WiseBuyerPicks instead of @DeskTechUSA! "
            "Deleted temporary token so @WiseBuyerPicks remains untouched."
        )

    # 1. Upload Banner
    banner_path = Path("assets/desktech_banner.png")
    print("Uploading channel banner...", flush=True)
    media = MediaFileUpload(str(banner_path), mimetype="image/png", resumable=True)
    ban_res = yt.channelBanners().insert(media_body=media).execute()
    banner_url = ban_res["url"]
    print(f"BANNER_UPLOADED: {banner_url}", flush=True)

    # 2. Update Channel Branding (Description, Keywords, Country, Language, Banner)
    branding = ch.get("brandingSettings", {})
    branding.setdefault("channel", {})
    branding.setdefault("image", {})

    branding["channel"]["description"] = DESCRIPTION
    branding["channel"]["keywords"] = KEYWORDS
    branding["channel"]["country"] = "US"
    branding["channel"]["defaultLanguage"] = "en"
    branding["image"]["bannerExternalUrl"] = banner_url

    yt.channels().update(
        part="brandingSettings",
        body={
            "id": ch_id,
            "brandingSettings": branding,
        },
    ).execute()
    print("CHANNEL_BRANDING_UPDATED_SUCCESSFULLY!", flush=True)


if __name__ == "__main__":
    main()
