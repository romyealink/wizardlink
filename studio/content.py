import base64
import io
import json
import re
import uuid
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from PIL import Image, UnidentifiedImageError

THEMES = {
    "violet": ("#eee8fe", "#392267"),
    "rose": ("#fce7ef", "#793454"),
    "midnight": ("#1e2239", "#d1befb"),
    "sage": ("#dfece1", "#284c3a"),
}
RESERVED = {
    "admin",
    "studio",
    "signup",
    "login",
    "logout",
    "billing",
    "static",
    "q",
    "accounts",
    "health",
    "verify",
    "reset",
    "api",
    "demo",
    "report",
    "go",
    "favicon",
    "www",
    "pricing",
}


def clean_handle(value):
    h = value.strip().lower()
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{1,28})[a-z0-9]", h) or h in RESERVED:
        raise ValueError(
            "Choose an available handle of 3–30 letters, digits or hyphens."
        )
    return h


def new_draft(name):
    return {
        "name": name,
        "bio": "",
        "theme": "violet",
        "background": "#eee8fe",
        "accent": "#392267",
        "logo": "",
        "links": [],
    }


def image_data(upload):
    if upload.size > 3_000_000:
        raise ValueError("Choose a logo smaller than 3 MB.")
    try:
        with Image.open(upload) as img:
            if img.width * img.height > 12_000_000:
                raise ValueError("Use a smaller image.")
            img.thumbnail((360, 360))
            out = io.BytesIO()
            img.convert("RGBA").save(out, "WEBP", quality=85)
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
        raise ValueError("Use a PNG, JPEG or WebP logo.")
    return "data:image/webp;base64," + base64.b64encode(out.getvalue()).decode()


def parse_editor(request, previous):
    p = request.POST
    name = p.get("name", "").strip()
    bio = p.get("bio", "").strip()
    if not name or len(name) > 80 or len(bio) > 240:
        raise ValueError("Enter a brand name and keep the bio under 241 characters.")
    colors = [p.get(k, "") for k in ("background", "accent")]
    if any(not re.fullmatch(r"#[\da-fA-F]{6}", v) for v in colors):
        raise ValueError("Choose valid theme colors.")
    raw = json.loads(p.get("links", "[]"))
    if not isinstance(raw, list):
        raise ValueError("Refresh the editor and try again.")
    existing = {row["id"] for row in previous["links"]}
    links = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("One of the links is invalid.")
        label = str(item.get("label", "")).strip()
        url = str(item.get("url", "")).strip()
        kind = item.get("kind", "link")
        if not label or len(label) > 100 or kind not in ("heading", "link", "social"):
            raise ValueError("Give every item a title of up to 100 characters.")
        if kind != "heading":
            try:
                URLValidator(schemes=["https", "http"])(url)
            except ValidationError:
                raise ValueError(f"Use a full https:// address for {label}.")
        key = item.get("id")
        if key not in existing or key in seen:
            key = uuid.uuid4().hex
        seen.add(key)
        links.append(
            {
                "id": key,
                "kind": kind,
                "label": label,
                "url": url if kind != "heading" else "",
            }
        )
    logo = "" if p.get("remove_logo") else previous.get("logo", "")
    if request.FILES.get("logo"):
        logo = image_data(request.FILES["logo"])
    return {
        "name": name,
        "bio": bio,
        "theme": p.get("theme") if p.get("theme") in THEMES else "violet",
        "background": colors[0],
        "accent": colors[1],
        "links": links,
        "logo": logo,
    }


def foreground(color):
    parts = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [
        v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in parts
    ]
    return "#101119" if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.2 else "#ffffff"
