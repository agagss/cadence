"""
Downloads free-to-use Touhou sprites for the GUI's webtab pet (gui/touhou_pet.py) into
gui/media/pet/sprites/<id>_idle.png and <id>_drag.png.

Sources, tried in this order (--source picks one):
  mini  "Touhou 16x16 Mini Pack" by Majstek (reale-ly.itch.io/touhou-mini-pack): every
        windows-era character, so all the pet's characters. License: free for
        non-commercial projects, credit "Majstek", no NSFW use.
  fumo  "Touhou Fumo Factory" by Jaysa (opengameart.org/content/touhou-fumo-factory):
        CC0 (public domain). Only Reimu and Cirno; fills the gaps the first one left.
  --zip PATH   any pack you downloaded yourself (a .zip or a folder): files are matched
        to the characters by name (e.g. ".../Reimu.png").

The credits of what was used go to gui/media/pet/sprites/CREDITS.txt.

    python gui/pet_sprites.py              # download what is missing
    python gui/pet_sprites.py --force      # download again, replacing the sprites
    python gui/pet_sprites.py --zip ~/Downloads/Touhou\\ 16x16\\ Mini\\ Pack\\ Full.zip

Only the Python standard library is needed; with Pillow (installed with Gradio) the
sprites are also trimmed, scaled up crisply and given a mirrored drag pose.
"""
import argparse
import io
import json
import re
import sys
import urllib.parse
import urllib.request
import zipfile
from http.cookiejar import CookieJar
from pathlib import Path

GUI_DIR = Path(__file__).resolve().parent
SPRITES_DIR = GUI_DIR / "media" / "pet" / "sprites"
CREDITS_FILE = SPRITES_DIR / "CREDITS.txt"
USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0 Safari/537.36")
TIMEOUT_SEC = 60
SPRITE_PX = 96            # the pet draws sprites in a 96x96 box (_character_svg)

# Character id -> words its sprite file name may hold (lower case).
NAME_KEYS = {
    "reimu": ["reimu"],
    "marisa": ["marisa"],
    "cirno": ["cirno"],
    "sakuya": ["sakuya"],
    "youmu": ["youmu"],
    "koishi": ["koishi"],
}
# File names with these words are sheets / other versions, never a single pose.
SKIP_WORDS = ("sheet", "tileset", "tilesheet", "tiles", "all_", "preview", "bow",
              "gohei", "star", "icon", "cover", "banner")

MINI_PACK = {
    "key": "mini",
    "page": "https://reale-ly.itch.io/touhou-mini-pack",
    "credit": ("Touhou 16x16 Mini Pack by Majstek (https://reale-ly.itch.io/touhou-mini-pack)."
               " Non-commercial use only, credit \"Majstek\", no NSFW/R-18 use."),
}
FUMO_PACK = {
    "key": "fumo",
    "page": "https://opengameart.org/content/touhou-fumo-factory",
    "files": {"reimu": "fumoreimu.png", "cirno": "fumocirno.png"},
    "credit": ("Touhou Fumo Factory by Jaysa "
               "(https://opengameart.org/content/touhou-fumo-factory), CC0."),
}
FAN_RULES = ("Touhou Project characters are (c) Team Shanghai Alice / ZUN; used under the "
             "Touhou Project fan content guidelines.")


def character_ids() -> list[str]:
    """
    Inputs: none.
    Output: list[str] - the pet's character ids (touhou_pet.TOUHOU_CHARACTERS), or the
    NAME_KEYS ids when that module cannot be imported.
    """
    try:
        try:
            from gui.touhou_pet import TOUHOU_CHARACTERS
        except ImportError:
            sys.path.insert(0, str(GUI_DIR))
            from touhou_pet import TOUHOU_CHARACTERS
        return [str(c["id"]) for c in TOUHOU_CHARACTERS]
    except Exception:
        return list(NAME_KEYS)


# ----------------------------------------------------------------------------
# HTTP
# ----------------------------------------------------------------------------
def make_opener():
    """
    Inputs: none.
    Output: urllib OpenerDirector keeping cookies (itch.io's CSRF check needs them).
    """
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    opener.addheaders = [("User-Agent", USER_AGENT)]
    return opener


def fetch(opener, url: str, data: dict | None = None, referer: str | None = None) -> bytes:
    """
    Inputs: opener; url (str); data (dict|None) - form fields, sent as a POST when given;
    referer (str|None).
    Output: bytes - the response body. Raises urllib.error.URLError / HTTPError.
    """
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body)
    if referer:
        req.add_header("Referer", referer)
    if body is not None:
        req.add_header("X-Requested-With", "XMLHttpRequest")
    with opener.open(req, timeout=TIMEOUT_SEC) as resp:
        return resp.read()


# ----------------------------------------------------------------------------
# Sources
# ----------------------------------------------------------------------------
def itch_download(page: str, log=print) -> bytes:
    """
    Inputs: page (str) - a free itch.io asset page; log - print-like callable.
    Output: bytes - the first downloadable file of the page (the pack's .zip), fetched the
    way the page's own Download button does: its CSRF token, then POST
    <page>/file/<upload id> for the file's CDN address. A page that first shows a
    download page (<page>/download_url) is followed too. Raises RuntimeError with what
    went wrong.
    """
    opener = make_opener()
    html = fetch(opener, page).decode("utf-8", "replace")
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    if not m:
        raise RuntimeError("no csrf_token on the itch.io page")
    csrf = m.group(1)
    ids = re.findall(r'data-upload_id="(\d+)"', html)
    query, where = "source=view_game&as_props=1&after_download_lightbox=true", page
    if not ids:                                    # "Download" opens a download page
        info = json.loads(fetch(opener, f"{page}/download_url", {"csrf_token": csrf}, page))
        dl_page = info.get("url") or ""
        if not dl_page:
            raise RuntimeError(f"itch.io gave no download page: {info}")
        html = fetch(opener, dl_page, referer=page).decode("utf-8", "replace")
        ids = re.findall(r'data-upload_id="(\d+)"', html)
        key = dl_page.rstrip("/").rsplit("/", 1)[-1]
        query, where = f"source=game_download&key={key}", dl_page
        m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
        csrf = m.group(1) if m else csrf
    if not ids:
        raise RuntimeError("no downloadable file on the itch.io page")
    info = json.loads(fetch(opener, f"{page}/file/{ids[0]}?{query}",
                            {"csrf_token": csrf}, where))
    url = info.get("url")
    if not url:
        raise RuntimeError(f"itch.io gave no file address: {info}")
    log(f"[pet] Downloading {url.split('?')[0].rsplit('/', 1)[-1]} ...")
    return fetch(opener, url, referer=where)


def oga_files(page: str, names: dict, log=print) -> dict:
    """
    Inputs: page (str) - an opengameart.org content page; names (dict) - character id ->
    file name on that page; log - print-like callable.
    Output: dict - character id -> PNG bytes of each file found (its link on the page,
    else the usual sites/default/files/<name> address). Missing files are logged, not
    raised.
    """
    opener = make_opener()
    try:
        html = fetch(opener, page).decode("utf-8", "replace")
    except Exception as e:
        log(f"[pet] Could not open {page}: {e}")
        html = ""
    links = re.findall(r'(?:https?://opengameart\.org)?/sites/default/files/[^"\'\s<>]+', html)
    out = {}
    for cid, name in names.items():
        url = next((u for u in links if u.rsplit("/", 1)[-1] == name), None)
        url = url or f"/sites/default/files/{name}"
        if url.startswith("/"):
            url = "https://opengameart.org" + url
        try:
            out[cid] = fetch(opener, url, referer=page)
        except Exception as e:
            log(f"[pet] {name}: {e}")
    return out


def archive_pngs(path_or_bytes) -> dict:
    """
    Inputs: path_or_bytes - zip bytes, or the Path of a .zip file or of a folder.
    Output: dict - file path inside it (str) -> bytes, for every .png in it.
    """
    if isinstance(path_or_bytes, (bytes, bytearray)):
        zf = zipfile.ZipFile(io.BytesIO(path_or_bytes))
    else:
        p = Path(path_or_bytes).expanduser()
        if p.is_dir():
            return {str(f.relative_to(p)): f.read_bytes()
                    for f in p.rglob("*") if f.suffix.lower() == ".png"}
        zf = zipfile.ZipFile(p)
    with zf:
        return {n: zf.read(n) for n in zf.namelist() if n.lower().endswith(".png")}


def match_characters(pngs: dict, ids: list[str]) -> dict:
    """
    Inputs: pngs (dict) - file path -> bytes; ids (list[str]) - character ids wanted.
    Output: dict - character id -> bytes of the file that fits it best: its name holds one
    of the character's NAME_KEYS and none of SKIP_WORDS; the shortest such name wins
    (e.g. "Reimu.png" over "Reimu_alt.png").
    """
    out = {}
    for cid in ids:
        keys = NAME_KEYS.get(cid, [cid])
        hits = []
        for path in pngs:
            stem = Path(path).stem.lower()
            if any(k in stem for k in keys) and not any(w in stem for w in SKIP_WORDS):
                hits.append(path)
        if hits:
            best = min(hits, key=lambda p: (len(Path(p).stem), len(p)))
            out[cid] = pngs[best]
    return out


# ----------------------------------------------------------------------------
# Images
# ----------------------------------------------------------------------------
def prepare(png: bytes) -> tuple[bytes, bytes | None]:
    """
    Inputs: png (bytes) - one sprite (or a strip of frames).
    Output: (idle, drag) - PNG bytes for <id>_idle.png and <id>_drag.png. With Pillow: the
    first square frame of a strip, trimmed to its pixels, centred on a square, scaled up
    by a whole number (nearest neighbour, so pixel art stays sharp) to at most
    SPRITE_PX, and the drag pose is the same sprite mirrored. Without Pillow: the file as
    it is and no drag pose (the pet then shows the idle one while dragged).
    """
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return png, None
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    w, h = img.size
    if w >= 2 * h:                                 # a horizontal strip: first frame
        img = img.crop((0, 0, h, h))
    elif h >= 2 * w:                               # a vertical strip
        img = img.crop((0, 0, w, w))
    box = img.getchannel("A").getbbox()
    if box:
        img = img.crop(box)
    side = max(img.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(img, ((side - img.width) // 2, side - img.height))   # stand on the floor
    scale = max(1, SPRITE_PX // side)
    if scale > 1:
        square = square.resize((side * scale, side * scale), Image.NEAREST)

    def to_png(im) -> bytes:
        """Inputs: im (PIL.Image). Output: bytes - it as PNG."""
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()

    return to_png(square), to_png(ImageOps.mirror(square))


def save(cid: str, png: bytes) -> None:
    """
    Inputs: cid (str) - character id; png (bytes) - its sprite.
    Output: None. Writes SPRITES_DIR/<cid>_idle.png and, when made, <cid>_drag.png (an old
    drag pose is removed when none is made, so it can not stay from another pack).
    """
    idle, drag = prepare(png)
    SPRITES_DIR.mkdir(parents=True, exist_ok=True)
    (SPRITES_DIR / f"{cid}_idle.png").write_bytes(idle)
    drag_path = SPRITES_DIR / f"{cid}_drag.png"
    if drag:
        drag_path.write_bytes(drag)
    elif drag_path.exists():
        drag_path.unlink()


def has_sprite(cid: str) -> bool:
    """Inputs: cid (str). Output: bool - SPRITES_DIR/<cid>_idle.png exists."""
    return (SPRITES_DIR / f"{cid}_idle.png").is_file()


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
def download_sprites(source: str = "auto", zip_path: str | None = None, force: bool = False,
                     log=print) -> dict:
    """
    Inputs: source (str) - "auto" (mini, then fumo for what is still missing), "mini" or
    "fumo"; zip_path (str|None) - a pack you downloaded yourself (.zip or folder), used
    instead of the downloads; force (bool) - replace sprites that are already there;
    log - print-like callable for progress.
    Output: dict - {"saved": {id: source key}, "missing": [ids without a sprite]}.
    Writes the sprites and CREDITS.txt (the credits of every source used, kept from
    earlier runs). Network errors of one source are logged and the next one is tried;
    never raises for them.
    """
    ids = character_ids()
    wanted = [c for c in ids if force or not has_sprite(c)]
    saved: dict[str, str] = {}
    credits: dict[str, str] = {}
    if not wanted:
        log("[pet] Every character already has a sprite (use --force to replace them).")
        return {"saved": saved, "missing": []}

    def use(found: dict, key: str, credit: str) -> None:
        """Inputs: found (dict id -> bytes), key, credit (str). Output: None; saves them."""
        for cid, png in found.items():
            if cid in wanted and cid not in saved:
                try:
                    save(cid, png)
                    saved[cid] = key
                    credits[key] = credit
                    log(f"[pet] {cid}: saved ({key}).")
                except Exception as e:
                    log(f"[pet] {cid}: the image could not be used ({e}).")

    if zip_path:
        try:
            use(match_characters(archive_pngs(zip_path), wanted), "zip",
                f"Your own pack: {Path(zip_path).expanduser().name} (check its license).")
        except Exception as e:
            log(f"[pet] Could not read {zip_path}: {e}")
    else:
        if source in ("auto", "mini"):
            try:
                pack = itch_download(MINI_PACK["page"], log)
                use(match_characters(archive_pngs(pack), wanted), "mini", MINI_PACK["credit"])
            except Exception as e:
                log(f"[pet] The Mini Pack could not be downloaded ({e}). Download it by hand "
                    f"from {MINI_PACK['page']} and run: python gui/pet_sprites.py --zip "
                    "<the .zip>")
        if source in ("auto", "fumo"):
            todo = {c: n for c, n in FUMO_PACK["files"].items()
                    if c in wanted and c not in saved}
            if todo:
                use(oga_files(FUMO_PACK["page"], todo, log), "fumo", FUMO_PACK["credit"])

    if credits:
        old = CREDITS_FILE.read_text(encoding="utf-8").splitlines() if CREDITS_FILE.is_file() else []
        lines = [ln for ln in old if ln.strip()]
        for text in list(credits.values()) + [FAN_RULES]:
            if text not in lines:
                lines.append(text)
        CREDITS_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    missing = [c for c in ids if not has_sprite(c)]
    log(f"[pet] Done: {len(saved)} saved" + (f", still without a sprite: {', '.join(missing)}"
                                             if missing else "") + ".")
    return {"saved": saved, "missing": missing}


def main(argv=None) -> int:
    """
    Inputs: argv (list[str]|None) - command line (see the module docstring).
    Output: int - exit code: 0 when every character has a sprite, else 1.
    """
    ap = argparse.ArgumentParser(description="Download free Touhou sprites for the GUI pet.")
    ap.add_argument("--source", choices=("auto", "mini", "fumo"), default="auto")
    ap.add_argument("--zip", dest="zip_path", help="a pack you downloaded (.zip or folder)")
    ap.add_argument("--force", action="store_true", help="replace the sprites already there")
    args = ap.parse_args(argv)
    result = download_sprites(args.source, args.zip_path, args.force)
    return 0 if not result["missing"] else 1


if __name__ == "__main__":
    sys.exit(main())
