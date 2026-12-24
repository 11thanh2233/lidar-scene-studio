"""prompter.py — AI Prompter: đổi một câu lệnh bằng lời thành bản mô tả cảnh (scenespec), bằng cách người dùng chọn.

  offline      không AI, không mạng: khớp từ khoá tiếng Việt/Anh với mẫu cảnh có sẵn và lớp vật của bộ dữ liệu
  anthropic    Claude API (khoá của người dùng)
  openai       OpenAI API; gemini = Google Gemini qua cổng tương thích OpenAI; ollama = model chạy trên máy (miễn phí)
  custom       nhà cung cấp bất kỳ có API kiểu OpenAI (/models, /chat/completions): người dùng tự điền địa chỉ, model, khoá
  claude-cli   Claude Code đã đăng nhập sẵn trên máy (`claude -p`); codex-cli = Codex CLI (`codex exec`)

Mọi model chỉ được gọi một lần để viết bản mô tả; máy thử ngay trên dữ liệu (check), có lỗi thì gửi lý do để model sửa,
tối đa REPAIRS lần. Bản mô tả vẫn qua validate_spec, insert.fit và checker của validate.py như mọi đường khác.
Chỉ dùng thư viện chuẩn (urllib, subprocess). Danh sách model lấy từ API của từng nhà cung cấp, không ghi cứng.

  python -I prompter.py   # tự kiểm: bộ đọc offline, bóc JSON, vòng sửa với model giả; không gọi mạng
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

REPAIRS = 2
ANTHROPIC_VERSION = "2026-10-21"
CLAUDE_EFFORTS = ["low", "medium", "high", "xhigh", "max"]
OPENAI_EFFORTS = ["low", "medium", "high"]
PROVIDERS = {   # base: địa chỉ API mặc định; key: tên khoá trong settings.json; env: biến môi trường dùng khi chưa lưu khoá
    "offline": {},
    "anthropic": {"base": "https://api.anthropic.com/v1", "key": "anthropic_key", "env": "ANTHROPIC_API_KEY", "efforts": CLAUDE_EFFORTS},
    "openai": {"base": "https://api.openai.com/v1", "key": "openai_key", "env": "OPENAI_API_KEY", "efforts": OPENAI_EFFORTS},
    "gemini": {"base": "https://generativelanguage.googleapis.com/v1beta/openai", "key": "gemini_key", "env": "GEMINI_API_KEY", "efforts": OPENAI_EFFORTS},
    "ollama": {"base": "http://localhost:11434/v1"},
    "custom": {"key": "custom_key", "efforts": OPENAI_EFFORTS},
    "claude-cli": {"cmd": "claude"},
    "codex-cli": {"cmd": "codex", "efforts": OPENAI_EFFORTS},
}
DEFAULT = {"provider": "offline", "model": "", "effort": "", "base": "", "deep": False}

SYSTEM = """You turn a user's request (often Vietnamese) into a scene spec for LiDAR Scene Studio. The tool inserts labelled
objects (cut from real scans, or ray-cast from 3D models) into existing LiDAR scenes of ONE fixed dataset, optionally adds
rain or fog, and checks every inserted object. First write 2 to 5 short lines of reasoning in the user's language (which labels and counts, where,
weather, how many scenes, anything the dataset cannot do), then the spec as ONE JSON object in a ```json code fence.

Rules: keep the user's words in "prompt"; give a short "name" in the user's language; use only labels listed under
"labels" below (dataset classes with donor counts, or 3D models). Motion and "length" > 1 need has_pose = true. If part of
the request cannot be expressed (no such class, snow, night), drop that part and keep the rest. Prefer 10-30 scenes
unless the user gives a number; never more than 500 frames in total (scenes x length).

{reference}

Dataset: {brief}

Example spec: {example}"""

CLASSIFIER = r"(?:con|chiếc|cái|người|bạn|em|xe)\s+"
WORD_NUM = {"một": 1, "hai": 2, "ba": 3, "bốn": 4, "năm": 5, "sáu": 6, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
FEW = r"vài|mấy|một vài|a few|some|several"
MANY = r"nhiều|đông|đám đông|nhóm|đàn|bầy|many|crowd|group|herd|lots of"
# ponytail: khớp từ khoá, cụm dài đứng trước để "người đi bộ" không bị đọc thành "người"; chỉ hiểu tiếng Việt có dấu và tiếng Anh
LABELS = [
    (r"người đi bộ|khách bộ hành|pedestrians?", "pedestrian"), (r"trẻ em|trẻ con|em bé|đứa trẻ|children|child|kids?", "pedestrian_child"),
    (r"xe máy chở hàng|xe ba gác|cargo motorbikes?", "motorcycle_cargo"), (r"xe tải|trucks?", "truck"),
    (r"xe buýt|xe bus|xe khách|buses|bus", "bus"), (r"xe đạp|bicycles?|bikes?", "bicycle"),
    (r"xe máy|xe gắn máy|motorbikes?|motorcycles?|scooters?", "motorcycle"), (r"xe đẩy|hàng rong|xe bán hàng|vendor carts?", "vendor_cart"),
    (r"ba gác|xe ba bánh chở hàng|cargo tricycles?", "tricycle_cargo"), (r"xích lô|xích-lô|cyclos?|pedicabs?", "cyclo"),
    (r"quán cóc|quán vỉa hè|street stalls?", "street_stall"), (r"rạp cưới|rạp đám cưới|wedding tents?", "wedding_tent"),
    (r"đống cát|đống vật liệu|sand piles?", "sand_pile"),
    (r"thùng hàng|cargo box(?:es)?", "cargo_box"), (r"lốp xe|lốp|tires?|tyres?", "tire"),
    (r"cành cây|cây gãy|cây đổ|branch(?:es)?", "branch"), (r"rào chắn|barriers?", "barrier"),
    (r"cọc tiêu|nón giao thông|traffic cones?|cones?", "traffic_cone"), (r"rơ moóc|trailers?", "trailer"),
    (r"xe công trình|xe xúc|construction vehicles?", "construction_vehicle"), (r"vật rơi|đồ rơi|debris", "debris"),
    (r"trâu|buffalo(?:es)?", "buffalo"), (r"bò|cows?|cattle", "cow"), (r"chó|dogs?", "dog"), (r"dê|goats?", "goat"),
    (r"hươu|nai|deer", "deer"), (r"ô tô|ôtô|xe con|xe hơi|cars?", "car"), (r"người|people|persons?", "pedestrian"),
]
# từ không dùng để chọn mẫu: từ chung và từ thời tiết (thời tiết đọc riêng, không kéo theo mẫu "Mưa trong phố")
STOP = set("tạo cho tôi mình một bộ dữ liệu dataset cảnh với có các những của và trên ở trong khi đi bị xe đường phía trước the a an of "
           "with in on and to for scene scenes make create road mưa to lớn nhỏ sương mù dày đặc trời quang rain fog heavy dense".split())


# vận tốc ghi trong câu lệnh: số (hoặc khoảng "5-10", lấy giữa) kèm đơn vị, đổi ra m/giây; hoặc chữ chậm / nhanh, lấy đầu thấp / đầu cao của lớp vật
_NUM = r"(\d+(?:[.,]\d+)?)"
_PER = r"\s*(?:/|một|mỗi|trên|per|an?)\s*"
SPEED_RX = re.compile(rf"(?<![\w.,]){_NUM}(?:\s*(?:-|–|đến|tới|to)\s*{_NUM})?\s*(?:(?P<kmh>km/?h|kph|(?:km|cây số|kilomet|kilômét|kilometers?|kilometres?){_PER}(?:h|giờ|hours?))"
                      rf"|(?P<mph>mph|(?:dặm|miles?){_PER}(?:giờ|hours?))|(?P<ms>mps|(?:m|mét|meters?|metres?){_PER}(?:s|giây|seconds?)))(?!\w)")
SLOW, FAST = r"chậm|chầm chậm|từ từ|thong thả|slow|slowly", r"nhanh|tốc độ cao|fast|quickly|speeding"
SPEEDS = {   # m/giây (chậm, nhanh) theo lớp, cùng con số với phần hướng dẫn của scenespec; lớp không ghi ở đây: (1, 3)
    "pedestrian": (1, 1.6), "pedestrian_child": (1, 2), "bicycle": (3, 5), "motorcycle": (6, 10), "motorcycle_cargo": (6, 10), "car": (6, 12),
    "bus": (5, 9), "truck": (5, 9), "trailer": (5, 9), "construction_vehicle": (2, 4), "vendor_cart": (0.8, 1.5), "tricycle_cargo": (4, 8), "cyclo": (2, 4),
    **{a: (0.8, 1.5) for a in ("buffalo", "cow", "dog", "goat", "deer")},
}


def _speeds(text, at):
    """Vận tốc (m/giây) của từng nhãn, at = {nhãn: vị trí trong text}. Một vận tốc thuộc về các vật được nhắc ngay trước nó
    ("bò và chó 5 km/h": cả hai; "xe máy 30 km/h và người đi bộ": chỉ xe máy); ghi trước mọi vật thì áp cho mọi vật."""
    toks = []
    for m in SPEED_RX.finditer(text):
        v = [float(g.replace(",", ".")) for g in m.groups()[:2] if g]
        toks.append((m.start(), sum(v) / len(v) * (1 / 3.6 if m.group("kmh") else 0.44704 if m.group("mph") else 1.0)))
    toks += [(m.start(), i) for i, rx in enumerate((SLOW, FAST)) for m in re.finditer(rf"(?<!\w)(?:{rx})(?!\w)", text)]
    toks.sort()
    out = {}
    for label, p in at.items():
        hit = next((v for q, v in toks if q > p), toks[0][1] if toks and toks[0][0] < min(at.values()) else None)
        if hit is not None:   # int = chỉ số chậm / nhanh; scenespec nhận 0,1 tới 30 m/giây
            out[label] = round(min(max(SPEEDS.get(label, (1, 3))[hit] if isinstance(hit, int) else hit, 0.1), 30), 2)
    return out


def _has(rx, s):
    return re.search(rf"(?<!\w)(?:{rx})(?!\w)", s) is not None


def _count(text, at):
    """Số vật ghi ngay trước nhãn (vị trí at): "3 con bò", "hai xe tải", "vài người". None nếu không ghi."""
    head = text[max(0, at - 30):at]
    m = re.search(rf"(\d+|{'|'.join(WORD_NUM)})\s+(?:{CLASSIFIER})?$", head)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else WORD_NUM[m.group(1)]
        return min(max(n, 1), 12)
    if re.search(rf"(?:{FEW})\s+(?:{CLASSIFIER})?$", head):
        return [2, 4]
    if re.search(rf"(?:{MANY})\s+(?:{CLASSIFIER})?$", head):
        return [3, 6]
    return None


def offline(prompt: str, brief: dict, scenarios: list[dict]) -> dict:
    """Đọc câu lệnh không cần AI. Trả {"spec": bản mô tả hoặc None, "template": tên mẫu đã dùng, "missing": nhãn bộ dữ liệu không có}."""
    text = " " + prompt.lower().strip() + " "
    have = {c.lower() for c in brief.get("donors", {})} | set(brief.get("meshes", []))
    found, at, rest = {}, {}, text
    for rx, label in LABELS:   # nhãn được nhắc, kèm số lượng; xoá chỗ đã khớp (giữ nguyên độ dài, vị trí còn dùng cho vận tốc) để cụm ngắn không khớp lại
        for m in re.finditer(rf"(?<!\w)(?:{rx})(?!\w)", rest):
            found.setdefault(label, _count(rest, m.start()))
            at.setdefault(label, m.start())
        rest = re.sub(rf"(?<!\w)(?:{rx})(?!\w)", lambda m: " " * len(m.group()), rest)
    speed = _speeds(text, at) if brief.get("has_pose") else {}   # không có vị trí xe theo frame thì chỉ làm được cảnh tĩnh
    rest = SPEED_RX.sub(" ", rest)   # số và đơn vị vận tốc không phải từ khoá chọn mẫu
    alias = {c: m for m, c in brief.get("mesh_class", {}).items() if m in have}   # lớp không có mẫu scan thì dùng mô hình 3D gộp vào lớp đó
    found = {(l if l in have else alias.get(l, l)): n for l, n in found.items()}
    speed = {(l if l in have else alias.get(l, l)): v for l, v in speed.items()}
    missing = [l for l in found if l not in have]
    found = {l: n for l, n in found.items() if l in have}

    words = set(re.findall(r"\w+", rest)) - STOP   # từ còn lại sau khi bỏ tên vật
    best, score = None, 0
    for sc in scenarios:   # mẫu gần nhất: chung từ khoá với tên và câu lệnh gốc; có nêu vật thì mẫu chỉ được chứa vật đã nêu
        sp = sc["spec"]
        labels = {str(o.get("label")) for o in sp.get("objects") or []}
        w = len(words & (set(re.findall(r"\w+", f"{sp.get('name', '')} {sp.get('prompt', '')}".lower())) - STOP))
        if labels <= have and ((found and labels <= set(found) and w >= 1) or (not found and w >= 2)) and w + 2 * len(labels) > score:
            best, score = sc, w + 2 * len(labels)
    spec = copy.deepcopy(best["spec"]) if best else None

    wx = None
    if _has(r"lỗi cảm biến|hỏng cảm biến|cảm biến lỗi|sensor faults?|faulty sensor", text):
        wx = {"model": "sensor"}
    elif _has(r"mưa|rain|rainy|raining", text):
        m = re.search(r"(\d+)\s*mm", text)
        rate = int(m.group(1)) if m else 50 if _has(r"to|lớn|nặng|heavy|storm", text) else 8 if _has(r"nhỏ|phùn|lâm râm|light|drizzle", text) else 25
        wx = {"model": "rain", "rate": min(max(rate, 1), 200), "wet": 1.0}
    elif _has(r"sương|sương mù|fog|foggy|mist", text):
        m = re.search(r"(?:tầm nhìn|visibility)\D{0,12}(\d+)", text)
        v = int(m.group(1)) if m else 30 if _has(r"dày|đặc|dense|thick|heavy", text) else 60
        wx = {"model": "fog", "v": min(max(v, 20), 600)}
    elif _has(r"trời quang|trời đẹp|nắng|clear|sunny", text):
        wx = {"model": "none"}

    if spec is None and not found and not wx:
        return {"spec": None, "template": None, "missing": missing}
    if spec is None:
        spec = {"frames": {"scenes": 20, "length": 1}, "objects": [], "weather": {"model": "none"}, "seed": 42}
    fs = spec.setdefault("frames", {})
    m = re.search(r"(\d+)\s*(?:cảnh|scenes?|khung|frames?|mẫu|samples?)(?!\w)", text)
    if m:
        fs["scenes"] = int(m.group(1))
    if wx:
        spec["weather"] = wx

    pose = "roof" if _has(r"lật ngửa|lật|overturned|flipped", text) else "side" if _has(r"nằm nghiêng|đổ nghiêng|on its side", text) else None
    crossing = _has(r"qua đường|băng qua|sang đường|cắt ngang|crossing|cross(?:es)? the road", text)
    move = crossing and brief.get("has_pose")
    kind = "cross" if crossing else "along"   # vật có vận tốc mà không băng qua thì chạy dọc làn
    zone = ("crossing" if crossing else "roadside" if _has(r"lề đường|vỉa hè|ven đường|roadside|sidewalk|kerb|curb", text)
            else "ego_lane" if _has(r"trên làn|làn xe mình|trước mặt|phía trước|ahead|in front", text) else "road")
    old = {str(o.get("label")) for o in spec.get("objects") or []}
    for o in spec.get("objects") or []:   # số lượng ghi rõ trong câu lệnh thắng số của mẫu
        if found.get(o.get("label")) is not None:
            o["count"] = found[o["label"]]
        if o.get("label") in speed:   # vận tốc ghi trong câu lệnh cũng thắng vận tốc của mẫu
            mo = o.get("motion") or {}
            o["motion"] = {**mo, "type": kind if mo.get("type", "static") == "static" else mo["type"], "speed": speed[o["label"]]}
    for label, n in found.items():
        if label in old:
            continue
        o = {"label": label, "count": n if n is not None else [1, 3], "where": {"zone": zone, "range": [8, 35]}}
        if crossing:
            o["heading"] = "across"
        if _has(r"ngược chiều|đi ngược|wrong[- ]way|against traffic", text):
            o["heading"] = "against"
        if _has(r"sau xe|khuất|che khuất|bị che|occluded|hidden|behind", text) and "car" in have:
            o["where"]["hidden_by"] = {"label": [c for c in ("car", "truck", "bus") if c in have]}
        if pose:
            o["pose"] = pose
        if move or label in speed:
            o["motion"] = {"type": kind, "speed": speed.get(label, 1.2)}
        spec["objects"].append(o)
    if move or any(o.get("label") in speed for o in spec["objects"]):
        fs["length"] = max(int(fs.get("length", 1)), 8)
    fs["scenes"] = min(max(int(fs.get("scenes", 20)), 1), 500 // max(int(fs.get("length", 1)), 1))
    spec["name"] = prompt.strip()[:60]
    spec["prompt"] = prompt.strip()
    return {"spec": spec, "template": best["spec"].get("name") if best else None, "missing": missing}


def spec_from(text: str) -> dict:
    """Bản mô tả trong câu trả lời của model: đối tượng JSON đầu tiên đọc được (bỏ qua ```json và lời dẫn nếu có)."""
    t = re.sub(r"```(?:json)?", "", text)
    i = t.find("{")
    while i >= 0:
        try:
            obj, _ = json.JSONDecoder().raw_decode(t, i)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
        i = t.find("{", i + 1)
    raise ValueError("no JSON object in the reply")


class AIError(RuntimeError):
    """Lỗi từ nhà cung cấp model, kèm chữ cho người dùng (vi, en)."""
    def __init__(self, vi, en):
        super().__init__(vi)
        self.en = en


def _http(url, body=None, headers=None, timeout=180):
    req = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), method="GET" if body is None else "POST",
                                 headers={"content-type": "application/json", "user-agent": "lidar-scene-studio", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read())
            err = err[0] if isinstance(err, list) and err else err   # Gemini đôi khi trả mảng
            msg = (err.get("error") or {}).get("message", "") if isinstance(err.get("error"), dict) else str(err.get("error") or "")
        except (ValueError, AttributeError):
            msg = ""
        raise AIError(f"API trả lỗi {e.code}: {msg or e.reason}", f"The API returned {e.code}: {msg or e.reason}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        why = getattr(e, "reason", e)
        raise AIError(f"Không gọi được {url.split('/')[2]}: {why}", f"Could not reach {url.split('/')[2]}: {why}") from None


def base_of(c: dict) -> str:
    return (c.get("base") or PROVIDERS[c["provider"]].get("base") or "").rstrip("/")


def cli_path(provider: str):
    return shutil.which(PROVIDERS[provider]["cmd"]) if "cmd" in PROVIDERS.get(provider, {}) else None


def models(c: dict, key: str) -> list[dict]:
    """Model của nhà cung cấp, đọc từ API của họ: [{id, name, efforts}]. efforts rỗng = model không nhận mức suy nghĩ."""
    p = c["provider"]
    if p in ("offline", "claude-cli", "codex-cli"):
        return []
    if p == "anthropic":
        out, after = [], None
        for _ in range(5):   # tối đa 5 trang × 100 model
            r = _http(f"{base_of(c)}/models?limit=100" + (f"&after_id={after}" if after else ""), headers={"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION})
            for m in r.get("data", []):
                eff = (m.get("capabilities") or {}).get("effort") or {}
                out.append({"id": m["id"], "name": m.get("display_name") or m["id"],
                            "efforts": [e for e in CLAUDE_EFFORTS if (eff.get(e) or {}).get("supported")] if eff.get("supported") else []})
            if not r.get("has_more"):
                break
            after = r.get("last_id")
        return out
    if p in ("openai", "gemini", "custom") and not key:
        raise AIError("Chưa có khoá API cho nhà cung cấp này.", "No API key for this provider yet.")
    r = _http(f"{base_of(c)}/models", headers={"authorization": f"Bearer {key}"} if key else {}, timeout=20)
    ids = sorted({str(m.get("id", "")).removeprefix("models/") for m in r.get("data", []) if m.get("id")})
    if p == "openai":   # ponytail: bỏ model không trò chuyện được (ảnh, giọng nói, embedding…) theo tên
        ids = [i for i in ids if not re.search(r"embed|tts|whisper|dall-e|image|audio|realtime|transcribe|moderation|search|davinci|babbage", i)]
    return [{"id": i, "name": i, "efforts": PROVIDERS[p].get("efforts", [])} for i in ids]


def chat(c: dict, key: str, system: str, messages: list[dict]) -> str:
    """Một lần hỏi model, trả chữ trả lời. messages: [{role: user|assistant, content: str}]."""
    p, model, effort = c["provider"], c.get("model") or "", c.get("effort") or ""
    if p in ("claude-cli", "codex-cli"):
        exe = cli_path(p)
        if not exe:
            raise AIError(f"Không thấy lệnh {PROVIDERS[p]['cmd']} trên máy. Cài và đăng nhập trước, rồi mở lại Studio.",
                          f"The {PROVIDERS[p]['cmd']} command is not installed. Install it, sign in, then reopen Studio.")
        talk = "\n\n".join(f"{'USER' if m['role'] == 'user' else 'YOU (earlier reply)'}:\n{m['content']}" for m in messages)
        args = [exe, "-p", "--output-format", "text"] + (["--model", model] if model else []) if p == "claude-cli" else \
               [exe, "exec", "--skip-git-repo-check"] + (["-m", model] if model else []) + (["-c", f"model_reasoning_effort={effort}"] if effort else []) + ["-"]
        try:
            r = subprocess.run(args, input=f"{system}\n\n{talk}", capture_output=True, text=True, encoding="utf-8", timeout=300,
                               cwd=tempfile.gettempdir(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise AIError("Lệnh CLI chạy quá 5 phút, đã dừng.", "The CLI ran for over 5 minutes and was stopped.") from None
        if r.returncode:
            tail = (r.stderr or r.stdout).strip()[-400:]
            raise AIError(f"{PROVIDERS[p]['cmd']} báo lỗi: {tail}", f"{PROVIDERS[p]['cmd']} failed: {tail}")
        return r.stdout
    if not model:
        raise AIError("Chưa chọn model: mở Cài đặt, mục AI.", "No model selected: open Settings, AI.")
    if p == "anthropic":
        body = {"model": model, "max_tokens": 16000, "system": system, "messages": messages}
        if effort:
            body["output_config"] = {"effort": effort}
        r = _http(f"{base_of(c)}/messages", body, {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}, timeout=300)
        if r.get("stop_reason") == "refusal":
            raise AIError("Claude từ chối yêu cầu này.", "Claude declined this request.")
        return "\n".join(b["text"] for b in r.get("content", []) if b.get("type") == "text")
    if p == "ollama":   # API gốc của Ollama: ép trả JSON, tắt suy nghĩ, mở rộng ngữ cảnh (mặc định 4096 token, không đủ cho bản hướng dẫn)
        body = {"model": model, "messages": [{"role": "system", "content": system}, *messages], "stream": False, "format": "json",
                "think": False, "options": {"num_ctx": 16384}}
        url = re.sub(r"/v1$", "", base_of(c)) + "/api/chat"
        try:
            r = _http(url, body, timeout=900)
        except AIError as e:   # model không có chế độ suy nghĩ thì không nhận think
            if "think" not in str(e):
                raise
            body.pop("think")
            r = _http(url, body, timeout=900)
        return (r.get("message") or {}).get("content") or ""
    body = {"model": model, "messages": [{"role": "system", "content": system}, *messages]}
    if effort:
        body["reasoning_effort"] = effort
    head = {"authorization": f"Bearer {key}"} if key else {}
    try:
        r = _http(f"{base_of(c)}/chat/completions", body, head, timeout=300)
    except AIError as e:   # model không suy nghĩ thì không nhận reasoning_effort: hỏi lại một lần không kèm
        if "reasoning_effort" not in body or "400" not in str(e):
            raise
        body.pop("reasoning_effort")
        r = _http(f"{base_of(c)}/chat/completions", body, head, timeout=300)
    try:
        return r["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise AIError("Câu trả lời của API không đúng dạng chat/completions.", "The API reply is not in chat/completions format.") from None


def _small(brief: dict) -> dict:
    """Phần của ds_brief mà model cần: nhãn kèm số mẫu, mô hình 3D, có pose không, nơi chốn, từ mô tả hay gặp."""
    cls = brief.get("mesh_class", {})   # mô hình 3D gộp vào một lớp (baby_standing → pedestrian_child): nói rõ để model chọn đúng nhãn
    meshes = {m: f"3D model of {cls[m]}: use this label for {cls[m]}" if m in cls else "3D model" for m in brief.get("meshes", [])}
    return {"labels": {**brief.get("donors", {}), **meshes}, "has_pose": brief.get("has_pose"),
            "locations": brief.get("locations"), "desc_words": brief.get("desc_words", [])[:40]}


def _problem(res: dict) -> str:
    if res.get("errors"):
        return "The spec has errors: " + " ".join(res["errors"])
    r = res["report"]
    return (f"No scene could be placed (asked {r.get('scenes_requested')}, got {r.get('scenes')}). Rejection reasons: "
            f"{json.dumps(r.get('rejects', {}))}. Notes: {' '.join(r.get('notes', []))}. Loosen zone, range, count or the frame filter.")


def generate(prompt: str, brief: dict, reference: str, example: dict, check, c: dict, key: str, scenarios=(), note=None, think=None) -> dict:
    """Câu lệnh → bản mô tả đã thử. check(spec) -> kết quả spec_preview. Trả {spec, preview, ok, turns, provider, template, missing, problem}."""
    note, think = note or (lambda s: None), think or (lambda s: None)   # think(chữ): lời giải thích của model trước JSON
    if c["provider"] == "offline":
        note("Đọc câu lệnh (không dùng AI)")
        r = offline(prompt, brief, list(scenarios))
        if not r["spec"]:
            return {**r, "preview": None, "ok": False, "turns": 0, "provider": "offline"}
        note("Dựng cảnh thử")
        res = check(r["spec"])
        ok = not res.get("errors") and (bool(res["report"]["scenes"]) or not r["spec"].get("objects"))
        return {**r, "preview": res, "ok": ok, "turns": 1, "provider": "offline", "problem": None if ok else _problem(res)}
    system = SYSTEM.format(reference=reference, brief=json.dumps(_small(brief), ensure_ascii=False), example=json.dumps(example, ensure_ascii=False))
    messages, spec, res, problem = [{"role": "user", "content": f"Request: {prompt}"}], None, None, ""
    for turn in range(1, REPAIRS + 2):
        note(f"Model đang viết bản mô tả (lần {turn})" if turn == 1 else f"Model đang sửa bản mô tả (lần {turn})")
        text = chat(c, key, system, messages)
        think(re.split(r"```|\{", text or "", maxsplit=1)[0])
        try:
            spec = spec_from(text)
        except ValueError:
            problem = "Your reply had no JSON object."
        else:
            spec.setdefault("prompt", prompt)
            note("Dựng cảnh thử")
            res = check(spec)
            if not res.get("errors") and (res["report"]["scenes"] or not spec.get("objects")):
                return {"spec": spec, "preview": res, "ok": True, "turns": turn, "provider": c["provider"]}
            problem = _problem(res)
        messages += [{"role": "assistant", "content": text or "(empty)"}, {"role": "user", "content": problem + " Say in one line what you change, then the corrected JSON spec in a ```json fence."}]
    return {"spec": spec, "preview": res, "ok": False, "turns": REPAIRS + 1, "provider": c["provider"], "problem": problem}


def demo():
    brief = {"donors": {"car": 300, "pedestrian": 120, "truck": 40}, "meshes": ["cow", "buffalo", "branch", "dog"], "has_pose": True}
    scen = [{"spec": {"name": "Gia súc qua đường", "prompt": "cảnh trâu bò đi qua đường", "frames": {"scenes": 12, "length": 8},
                      "objects": [{"label": "buffalo", "count": [2, 4], "where": {"zone": "crossing"}}], "weather": {"model": "none"}}}]
    r = offline("Tạo 30 cảnh trâu bò qua đường trong mưa to", brief, scen)
    assert r["template"] == "Gia súc qua đường" and r["spec"]["frames"]["scenes"] == 30 and r["spec"]["frames"]["length"] == 8
    assert r["spec"]["weather"] == {"model": "rain", "rate": 50, "wet": 1.0} and {o["label"] for o in r["spec"]["objects"]} == {"buffalo", "cow"}
    r = offline("3 người đi bộ và hai xe tải trên lề đường, sương dày", brief, scen)
    objs = {o["label"]: o for o in r["spec"]["objects"]}
    assert r["template"] is None and objs["pedestrian"]["count"] == 3 and objs["truck"]["count"] == 2 and objs["truck"]["where"]["zone"] == "roadside"
    assert r["spec"]["weather"] == {"model": "fog", "v": 30}
    r = offline("10 cảnh có trẻ em và chó", brief, scen)   # bộ dữ liệu không có trẻ em: báo thiếu, vẫn làm phần còn lại
    assert r["missing"] == ["pedestrian_child"] and [o["label"] for o in r["spec"]["objects"]] == ["dog"] and r["spec"]["frames"]["scenes"] == 10
    r = offline("10 cảnh có trẻ em và chó", {**brief, "meshes": brief["meshes"] + ["baby_standing"], "mesh_class": {"baby_standing": "pedestrian_child"}}, scen)
    assert not r["missing"] and {o["label"] for o in r["spec"]["objects"]} == {"baby_standing", "dog"}   # trẻ em lấy mô hình 3D khi kho không có
    assert "pedestrian_child" in _small({"meshes": ["baby_standing"], "mesh_class": {"baby_standing": "pedestrian_child"}})["labels"]["baby_standing"]
    assert offline("xin chào", brief, scen)["spec"] is None
    # vận tốc: đổi đơn vị ra m/giây, thuộc về vật nhắc ngay trước nó; chậm / nhanh lấy theo lớp
    mo = lambda p, b=brief: {o["label"]: o.get("motion") for o in offline(p, b, [])["spec"]["objects"]}
    assert mo("2 ô tô chạy 36 km/h và 3 người đi bộ") == {"car": {"type": "along", "speed": 10.0}, "pedestrian": None}
    assert mo("bò và chó qua đường 1,5 m/s") == {"cow": {"type": "cross", "speed": 1.5}, "dog": {"type": "cross", "speed": 1.5}}
    assert mo("vận tốc 18-36 km/giờ: 2 xe tải, 1 ô tô") == {"truck": {"type": "along", "speed": 7.5}, "car": {"type": "along", "speed": 7.5}}
    assert mo("a car at 20 mph and people walking slowly") == {"car": {"type": "along", "speed": 8.94}, "pedestrian": {"type": "along", "speed": 1}}
    assert mo("ô tô chạy nhanh, xe tải 200 km/h") == {"car": {"type": "along", "speed": 12}, "truck": {"type": "along", "speed": 30}}
    assert mo("bò qua đường") == {"cow": {"type": "cross", "speed": 1.2}} and mo("ô tô 36 km/h", {**brief, "has_pose": False}) == {"car": None}
    r = offline("trâu qua đường 2 m/s trong mưa 30 mm", brief, scen)   # mẫu có sẵn: vận tốc của câu lệnh thắng, 30 mm vẫn là mưa
    assert r["template"] and r["spec"]["objects"][0]["motion"] == {"type": "cross", "speed": 2.0} and r["spec"]["weather"]["rate"] == 30
    assert offline("5 ô tô 36 km/h", brief, [])["spec"]["frames"]["length"] == 8
    scen.append({"spec": {"name": "Xe tải lật chắn làn", "prompt": "xe tải lật chắn ngang làn của xe mình, trời sương mù", "objects": [{"label": "truck"}]}})
    r = offline("15 cảnh có 3 người đi bộ ở lề đường và 2 xe tải, trời mưa", brief, scen)
    assert r["template"] is None and "pose" not in {k for o in r["spec"]["objects"] for k in o}
    assert spec_from('Đây:\n```json\n{"a": {"b": 1}}\n```') == {"a": {"b": 1}}
    # vòng sửa: lần 1 lỗi nhãn, lần 2 đúng; lời model và lý do lỗi được gửi lại
    seen = []

    def fake_chat(c, key, system, messages):
        seen.append(list(messages))
        return '{"objects": [{"label": "unicorn"}]}' if len(seen) == 1 else '{"objects": [{"label": "cow"}]}'

    def check(spec):
        return {"errors": ["objects[0].label: 'unicorn'"]} if spec["objects"][0]["label"] == "unicorn" else {"errors": [], "report": {"scenes": 2}}
    global chat
    real, chat = chat, fake_chat
    try:
        out = generate("bò", brief, "REF", {}, check, {"provider": "openai", "model": "m"}, "k")
    finally:
        chat = real
    assert out["ok"] and out["turns"] == 2 and out["spec"]["objects"][0]["label"] == "cow" and "unicorn" in seen[1][-1]["content"]
    print("prompter.py: ok")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    demo()
