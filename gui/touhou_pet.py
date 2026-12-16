import base64
import html
import json
import random
from pathlib import Path

SETTINGS_PATH = Path(__file__).resolve().parent / "settings.json"
DEFAULT_PET_ENABLED = True

# Sprites live as separate image files: gui/media/pet/sprites/<id>_<state>.png.
# They are read lazily and returned as inline SVG that embeds the PNG (data URL), so
# they work in gr.HTML regardless of Gradio's file-serving paths.
SPRITES_DIR = Path(__file__).resolve().parent / "media" / "pet" / "sprites"

TOUHOU_CHARACTERS = [
    {
        "id": "reimu",
        "name_en": "Reimu Hakurei",
        "name_zh": "博丽灵梦",
        "hair": "#2b1d2e",
        "ribbon": "#e11d48",
        "outfit": "#dc2626",
        "trim": "#fef9c3",
        "accent": "#f43f5e",
        "lines_en": ["Spotless shrine maiden duty!", "Got any donations?", "Don't touch my gohei!"],
        "lines_zh": ["博丽神社巫女参上！", "今天有香火钱吗？", "别乱碰御币哦！"],
        "drag_lines_en": ["Eek?! Put me down gently!", "Whoa, where are we flying?!", "Careful with my ribbon!"],
        "drag_lines_zh": ["呀？！轻点放下来！", "哇啊，这是要飞去哪？！", "小心我的蝴蝶结哦！"],
        "drop_lines_en": ["Hmph, landed safely!", "Okay, new spot claimed.", "Next time warn me first!"],
        "drop_lines_zh": ["哼哼，安全着陆！", "好啦，新地盘占领完毕。", "下次记得先打个招呼！"],
    },
    {
        "id": "marisa",
        "name_en": "Marisa Kirisame",
        "name_zh": "雾雨魔理沙",
        "hair": "#facc15",
        "ribbon": "#1e1b4b",
        "outfit": "#1e293b",
        "trim": "#f8fafc",
        "accent": "#eab308",
        "lines_en": ["Spark away, da ze!", "Borrowing your spark~", "Magic is all about guts!"],
        "lines_zh": ["来一发魔炮吧，da ze！", "稍微借用一下灵感~", "魔法靠的是气势！"],
        "drag_lines_en": ["Ooh, shortcut flight, da ze!", "My hat's holding on tight!", "Wheee~ faster than a broom!"],
        "drag_lines_zh": ["哦哦，走捷径起飞啦，da ze！", "帽子抓紧别掉啦！", "哇呼~比扫帚还快！"],
        "drop_lines_en": ["Sparkle touchdown, da ze!", "Dropped right on target~", "Ready for another spell!"],
        "drop_lines_zh": ["闪亮着陆，da ze！", "精准降落到新位置~", "随时准备再来一发！"],
    },
    {
        "id": "cirno",
        "name_en": "Cirno",
        "name_zh": "琪露诺",
        "hair": "#38bdf8",
        "ribbon": "#0284c7",
        "outfit": "#0ea5e9",
        "trim": "#e0f2fe",
        "accent": "#7dd3fc",
        "lines_en": ["⑨ I'm the strongest!", "Freeze! *brrr*", "Math is super easy!"],
        "lines_zh": ["⑨ 我是最强的！", "冻住不许动~", "算术什么的超简单！"],
        "drag_lines_en": ["Waaah! Air-freeze mode!", "⑨ Flying without wings?!", "Brrr, so breezy up here!"],
        "drag_lines_zh": ["哇啊啊！空中急冻模式！", "⑨ 没翅膀也能飞？！", "呜呼，高空好凉快！"],
        "drop_lines_en": ["⑨ Froze the landing spot!", "Strongest drop ever!", "Didn't even melt a bit!"],
        "drop_lines_zh": ["⑨ 把落点冻住啦！", "史上最强空降！", "一点都没化掉哦！"],
    },
    {
        "id": "sakuya",
        "name_en": "Sakuya Izayoi",
        "name_zh": "十六夜咲夜",
        "hair": "#cbd5e1",
        "ribbon": "#2563eb",
        "outfit": "#1e3a8a",
        "trim": "#f1f5f9",
        "accent": "#60a5fa",
        "lines_en": ["Tea time is right on schedule.", "Time is on my side.", "Mind where you step~"],
        "lines_zh": ["下午茶准时准备好了。", "时间站在我这边。", "小心脚下哦~"],
        "drag_lines_en": ["A sudden relocation, how brisk.", "Even time feels a little dizzy~", "No silver knives needed here."],
        "drag_lines_zh": ["突然的移动，真是利落呢。", "连时间都觉得有点晕~", "这里不需要飞刀哦。"],
        "drop_lines_en": ["Tidily placed right on time.", "Tea service resumed.", "Right where I intended."],
        "drop_lines_zh": ["整整齐齐准时就位。", "下午茶服务继续。", "刚好是我计划的位置。"],
    },
    {
        "id": "youmu",
        "name_en": "Youmu Konpaku",
        "name_zh": "魂魄妖梦",
        "hair": "#e2e8f0",
        "ribbon": "#10b981",
        "outfit": "#065f46",
        "trim": "#ecfdf5",
        "accent": "#34d399",
        "lines_en": ["Roukanken is ready!", "Half-phantom floating along~", "Training never stops!"],
        "lines_zh": ["楼观剑随时待命！", "半灵飘呀飘~", "修行永无止境！"],
        "drag_lines_en": ["Kyaa! My phantom is spinning!", "Mid-air sword balance training!", "Whoa, floating extra fast!"],
        "drag_lines_zh": ["呀啊！半灵在转圈圈啦！", "空中平衡特训开始！", "哇，飘得特别快！"],
        "drop_lines_en": ["Stance steady, feet planted!", "Half-phantom reunited!", "Back to focused training!"],
        "drop_lines_zh": ["架势稳住，双脚站定！", "和半灵重新会合啦！", "继续专心修行！"],
    },
    {
        "id": "koishi",
        "name_en": "Koishi Komeiji",
        "name_zh": "古明地恋",
        "hair": "#fde047",
        "ribbon": "#ec4899",
        "outfit": "#111827",
        "trim": "#fdf2f8",
        "accent": "#f472b6",
        "lines_en": ["Unconsciously waving hello~", "Where did I walk to?", "Heart throbs with fun!"],
        "lines_zh": ["无意识地打个招呼~", "我走到哪里啦？", "小心脏扑通扑通！"],
        "drag_lines_en": ["Ehehe~ floating by magic?", "My hat is a little bouncy~", "Wheee, unconscious lift-off!"],
        "drag_lines_zh": ["诶嘿嘿~是魔法在飘吗？", "帽子有点弹弹的~", "哇呼，无意识起飞啦！"],
        "drop_lines_en": ["Boing~ new spot discovered!", "Heart goes doki-doki~", "Where am I now? Hehe~"],
        "drop_lines_zh": ["嘭~发现新地方啦！", "小心脏扑通扑通~", "现在到哪儿啦？嘿嘿~"],
    },
]


def load_pet_enabled(path: Path = SETTINGS_PATH) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "touhou_pet" in data:
            return bool(data["touhou_pet"])
    except (OSError, json.JSONDecodeError, TypeError):
        pass
    return DEFAULT_PET_ENABLED


def save_pet_enabled(enabled: bool, path: Path = SETTINGS_PATH) -> None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        data = {}
    data["touhou_pet"] = bool(enabled)
    try:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        print(f"[GUI] Could not save the Touhou pet setting: {exc}")


def pick_random_character(rng: random.Random | None = None) -> dict:
    r = rng if rng is not None else random.SystemRandom()
    return r.choice(TOUHOU_CHARACTERS)


def _character_svg(char: dict, dragging: bool = False) -> str:
    """Inputs: char (dict) - a TOUHOU_CHARACTERS entry; dragging (bool) - True while the pet
    is being dragged (uses the <id>_drag.png sprite, else <id>_idle.png).
    Output: str - the sprite as inline SVG that embeds the PNG file (data URL) at 84x84,
    rendered pixelated; falls back to an empty SVG with the accent color if the file is
    missing."""
    char_id = str(char.get("id") or "reimu")
    accent = char.get("accent") or "#f43f5e"
    state = "drag" if dragging else "idle"
    path = SPRITES_DIR / f"{char_id}_{state}.png"
    if not path.is_file():
        path = SPRITES_DIR / f"{char_id}_idle.png"
    if not path.is_file():
        return (
            f'<svg viewBox="0 0 96 96" width="84" height="84" aria-hidden="true" '
            f'style="display:block;pointer-events:none;">'
            f'<rect x="16" y="12" width="64" height="64" rx="10" fill="{accent}" opacity="0.35"/>'
            f'</svg>'
        )
    try:
        data = base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError:
        return '<svg viewBox="0 0 96 96" width="84" height="84" aria-hidden="true"></svg>'
    return (
        f'<svg viewBox="0 0 96 96" width="84" height="84" aria-hidden="true" '
        f'style="display:block;pointer-events:none;">'
        f'<image href="data:image/png;base64,{data}" x="0" y="0" width="96" height="96" '
        f'preserveAspectRatio="xMidYMid meet" '
        f'style="image-rendering:pixelated;filter:drop-shadow(0 6px 14px rgba(0,0,0,0.28));"/>'
        f'</svg>'
    )


# The pixel font of the speech bubble: DotGothic16 (Google Fonts, OFL; Latin, kana and
# most kanji), then Zpix / Fusion Pixel when installed (full Chinese), then the system
# monospace font when offline.
PET_FONT_URL = "https://fonts.googleapis.com/css2?family=DotGothic16&display=swap"
PET_FONT = ("'DotGothic16', 'Zpix', 'Fusion Pixel 12px Proportional SC', "
            "'Fusion Pixel 12px Monospaced SC', monospace")
PET_INK = "#1f1a2e"        # outline and text color of the pixel bubble
PET_PAPER = "#fffdf4"      # the bubble's fill


def pet_css(enabled: bool) -> str:
    """
    Inputs: enabled (bool) - the pet is shown.
    Output: str - the pet's <style>: placement, the idle / drag sprite switch, and the
    pixel-art speech bubble (3px outline with cut corners, a stepped tail) in the pixel
    font PET_FONT.
    """
    display = "flex" if enabled else "none"
    ink, paper = PET_INK, PET_PAPER
    return (
        "<style id=\"touhou-pet-style\">"
        f"@import url('{PET_FONT_URL}');"
        "#touhou-pet-style-host, #touhou-pet-widget-host { pointer-events: none; }"
        f"#touhou-pet-wrap {{ position: fixed; right: 24px; bottom: 24px; z-index: 9999; "
        f"display: {display}; flex-direction: column; align-items: center; gap: 6px; "
        f"user-select: none; touch-action: none; cursor: grab; pointer-events: auto; }}"
        "#touhou-pet-wrap.dragging { cursor: grabbing; }"
        "#touhou-pet-wrap.dragging #touhou-pet-avatar { transform: scale(1.08) rotate(-4deg); }"
        "#touhou-pet-wrap.dragging #touhou-pet-bubble { transform: translateY(-3px); }"
        # The sprite SVGs carry an inline style="display:block", which beats a plain
        # display:none here, so the idle / drag switch needs !important (without it both
        # sprites showed, one above the other).
        "#touhou-pet-wrap .touhou-pet-svg-drag { display: none !important; }"
        "#touhou-pet-wrap.dragging .touhou-pet-svg-idle { display: none !important; }"
        "#touhou-pet-wrap.dragging .touhou-pet-svg-drag { display: block !important; }"
        f"#touhou-pet-bubble {{ position: relative; max-width: 210px; padding: 6px 9px; "
        f"margin-bottom: 9px; border: none; border-radius: 0; background: {paper}; "
        f"color: {ink}; font-family: {PET_FONT}; font-size: 13px; line-height: 1.45; "
        "letter-spacing: 0.5px; -webkit-font-smoothing: none; font-smooth: never; "
        "text-rendering: optimizeSpeed; "
        f"box-shadow: 0 -3px 0 0 {ink}, 0 3px 0 0 {ink}, -3px 0 0 0 {ink}, 3px 0 0 0 {ink}, "
        "3px 6px 0 0 rgba(0, 0, 0, 0.22); "
        "text-align: center; pointer-events: none; transition: transform 0.12s steps(2, end); }"
        # The tail: a 15x9 stair of 3px steps under the bubble in the outline color, with a
        # smaller stair of the fill inside it, so it reads as drawn in pixels.
        "#touhou-pet-bubble::before, #touhou-pet-bubble::after { content: ''; "
        "position: absolute; left: calc(50% - 7.5px); top: 100%; width: 15px; height: 9px; }"
        f"#touhou-pet-bubble::before {{ background: {ink}; clip-path: polygon(0 0, 15px 0, "
        "15px 3px, 12px 3px, 12px 6px, 9px 6px, 9px 9px, 6px 9px, 6px 6px, 3px 6px, "
        "3px 3px, 0 3px); }"
        f"#touhou-pet-bubble::after {{ background: {paper}; clip-path: polygon(3px 0, "
        "12px 0, 12px 3px, 9px 3px, 9px 6px, 6px 6px, 6px 3px, 3px 3px); }"
        # Hidden 5 s after each line (PET_JS adds .quiet): a short stepped fade, and the
        # bubble keeps its space so the sprite stays where it is.
        "#touhou-pet-bubble.quiet { opacity: 0; visibility: hidden; "
        "transition: opacity 0.3s steps(3, end), visibility 0s linear 0.3s; }"
        "@keyframes touhou-pet-bob { 0%, 100% { transform: translateY(0px); } "
        "50% { transform: translateY(-6px); } }"
        "@keyframes touhou-pet-hop { 0% { transform: translateY(0) scale(1); } "
        "45% { transform: translateY(-16px) scale(1.06); } "
        "100% { transform: translateY(0) scale(1); } }"
        "#touhou-pet-avatar { animation: touhou-pet-bob 2.6s steps(4, end) infinite; }"
        "#touhou-pet-wrap.dragging #touhou-pet-avatar { animation: none; }"
        "#touhou-pet-wrap.hop #touhou-pet-avatar { animation: touhou-pet-hop 0.45s steps(5, end); }"
        "</style>"
    )


def pet_html(enabled: bool, lang: str = "en", character: dict | None = None) -> str:
    """
    Inputs: enabled (bool); lang (str) - "en" / "zh"; character (dict|None) - a
    TOUHOU_CHARACTERS entry, None = a random one.
    Output: str - the pet's HTML for gr.HTML (a hidden host when disabled). It holds no
    script or inline handler (gr.HTML may drop both): dragging, clicking and the speech
    lines are run by PET_JS, which the GUI installs once with demo.load(js=PET_JS) and
    which reads the lines from the data-* attributes here.
    """
    if not enabled:
        return '<div id="touhou-pet-host" style="display:none;"></div>'
    char = character or pick_random_character()
    is_zh = lang == "zh"
    name = char["name_zh"] if is_zh else char["name_en"]
    lines = list(char["lines_zh"] if is_zh else char["lines_en"])
    drag_lines = list(char.get("drag_lines_zh" if is_zh else "drag_lines_en") or lines)
    drop_lines = list(char.get("drop_lines_zh" if is_zh else "drop_lines_en") or lines)

    all_chars = []
    for c in TOUHOU_CHARACTERS:
        c_name = c["name_zh"] if is_zh else c["name_en"]
        c_lines = list(c["lines_zh"] if is_zh else c["lines_en"])
        c_drag = list(c.get("drag_lines_zh" if is_zh else "drag_lines_en") or c_lines)
        c_drop = list(c.get("drop_lines_zh" if is_zh else "drop_lines_en") or c_lines)
        all_chars.append({
            "id": c["id"],
            "name": c_name,
            "lines": c_lines,
            "drag_lines": c_drag,
            "drop_lines": c_drop,
        })

    greeting = lines[0] if lines else name
    lines_attr = html.escape(json.dumps(lines, ensure_ascii=False), quote=True)
    drag_lines_attr = html.escape(json.dumps(drag_lines, ensure_ascii=False), quote=True)
    drop_lines_attr = html.escape(json.dumps(drop_lines, ensure_ascii=False), quote=True)
    chars_attr = html.escape(json.dumps(all_chars, ensure_ascii=False), quote=True)
    title_attr = html.escape(name, quote=True)
    greeting_html = html.escape(greeting)
    idle_svg = _character_svg(char, dragging=False).replace(
        "<svg ", '<svg class="touhou-pet-svg-idle" ', 1
    )
    drag_svg = _character_svg(char, dragging=True).replace(
        "<svg ", '<svg class="touhou-pet-svg-drag" ', 1
    )
    svg = idle_svg + drag_svg

    char_id_attr = html.escape(str(char.get("id") or ""), quote=True)
    return (
        f'<div id="touhou-pet-host">'
        f'<div id="touhou-pet-wrap" data-char-id="{char_id_attr}" '
        f'data-lines="{lines_attr}" data-line-idx="0" '
        f'data-drag-lines="{drag_lines_attr}" data-drag-idx="0" '
        f'data-drop-lines="{drop_lines_attr}" data-drop-idx="0" '
        f'data-chars="{chars_attr}" data-other-idx="0" data-other-line-idx="0" '
        f'title="{title_attr}">'
        f'<div id="touhou-pet-bubble">{greeting_html}</div>'
        f'<div id="touhou-pet-avatar">{svg}</div>'
        f'</div>'
        f'</div>'
    )


# Installed once per page by the GUI (demo.load(None, js=PET_JS)). It moves the pet out of
# Gradio's wrappers into <body> (a transformed wrapper would make position:fixed follow
# the page), puts it back where it was last dropped (localStorage), and runs it with
# document-level pointer events: drag anywhere in the window (kept inside it), a click
# says the next line, a drop says a landing line. A re-rendered pet (language change)
# replaces the old one in place; a switched-off pet is removed.
PET_JS = r"""
() => {
  if (window.__cadencePet) return;
  window.__cadencePet = true;
  const KEY = 'cadence.touhouPet.pos';
  const say = (w, attr, idxAttr) => {
    const b = w.querySelector('#touhou-pet-bubble');
    let arr = [];
    try { arr = JSON.parse(w.getAttribute(attr) || '[]'); } catch (e) {}
    if (!b || !Array.isArray(arr) || !arr.length) return;
    const i = (parseInt(w.getAttribute(idxAttr) || '0', 10) + 1) % arr.length;
    w.setAttribute(idxAttr, String(i));
    b.textContent = String(arr[i]);
    show(w);
  };
  const hop = (w) => { w.classList.remove('hop'); void w.offsetWidth; w.classList.add('hop'); };
  // A line stays SPEECH_MS, then the bubble hides (.quiet keeps its space, so the
  // sprite does not jump); each new line shows it again and restarts the timer.
  const SPEECH_MS = 5000;
  const show = (w) => {
    const b = w.querySelector('#touhou-pet-bubble');
    if (!b) return;
    b.classList.remove('quiet');
    clearTimeout(w._quietTimer);
    w._quietTimer = setTimeout(() => b.classList.add('quiet'), SPEECH_MS);
  };
  const place = (w, x, y) => {
    const maxX = Math.max(0, (window.innerWidth || 0) - w.offsetWidth);
    const maxY = Math.max(0, (window.innerHeight || 0) - w.offsetHeight);
    w.style.left = Math.min(Math.max(0, x), maxX) + 'px';
    w.style.top = Math.min(Math.max(0, y), maxY) + 'px';
    w.style.right = 'auto';
    w.style.bottom = 'auto';
  };
  const restore = (w) => {
    try {
      const p = JSON.parse(localStorage.getItem(KEY) || 'null');
      if (p && typeof p.x === 'number' && typeof p.y === 'number') place(w, p.x, p.y);
    } catch (e) {}
  };
  const mount = () => {
    const host = document.getElementById('touhou-pet-widget-host');
    if (!host) return;
    const fresh = host.querySelector('#touhou-pet-wrap');
    const off = host.querySelector('#touhou-pet-host[style*="display:none"], #touhou-pet-host[style*="display: none"]');
    if (fresh) {
      document.querySelectorAll('body > #touhou-pet-wrap').forEach((e) => { if (e !== fresh) e.remove(); });
      document.body.appendChild(fresh);
      requestAnimationFrame(() => restore(fresh));
      show(fresh);                       // the greeting also hides after SPEECH_MS
    } else if (off) {
      document.querySelectorAll('body > #touhou-pet-wrap').forEach((e) => e.remove());
    }
  };
  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; mount(); });
  }).observe(document.body, {childList: true, subtree: true});
  mount();

  let drag = null;
  document.addEventListener('pointerdown', (ev) => {
    const w = ev.target && ev.target.closest ? ev.target.closest('#touhou-pet-wrap') : null;
    if (!w || (typeof ev.button === 'number' && ev.button !== 0)) return;
    const r = w.getBoundingClientRect();
    drag = {w: w, sx: ev.clientX, sy: ev.clientY, ox: ev.clientX - r.left,
            oy: ev.clientY - r.top, moved: false};
    ev.preventDefault();
  }, true);
  window.addEventListener('pointermove', (ev) => {
    if (!drag) return;
    const d = drag, dx = ev.clientX - d.sx, dy = ev.clientY - d.sy;
    if (!d.moved && dx * dx + dy * dy < 16) return;
    if (!d.moved) {
      d.moved = true;
      d.w.classList.add('dragging');
      say(d.w, 'data-drag-lines', 'data-drag-idx');
    }
    place(d.w, ev.clientX - d.ox, ev.clientY - d.oy);
    ev.preventDefault();
  }, {passive: false});
  const end = (ev) => {
    if (!drag) return;
    const d = drag;
    drag = null;
    d.w.classList.remove('dragging');
    if (d.moved) {
      say(d.w, 'data-drop-lines', 'data-drop-idx');
      try {
        localStorage.setItem(KEY, JSON.stringify({x: parseFloat(d.w.style.left) || 0,
                                                  y: parseFloat(d.w.style.top) || 0}));
      } catch (e) {}
    } else if (ev.type === 'pointerup') {
      say(d.w, 'data-lines', 'data-line-idx');
    }
    hop(d.w);
  };
  window.addEventListener('pointerup', end);
  window.addEventListener('pointercancel', end);
  window.addEventListener('resize', () => {
    const w = document.querySelector('body > #touhou-pet-wrap');
    if (w && w.style.left) place(w, parseFloat(w.style.left), parseFloat(w.style.top));
  });
}
"""
