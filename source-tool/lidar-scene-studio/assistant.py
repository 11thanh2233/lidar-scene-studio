"""assistant.py — ô câu lệnh trong Studio: Claude đọc yêu cầu bằng lời, viết bản mô tả cảnh, thử, sửa, rồi nộp.

Gọi thẳng Claude Messages API bằng urllib (Studio chỉ dùng thư viện chuẩn và numpy/scipy). Các công cụ chạy ngay trong
tiến trình app.py, cùng phép tính với MCP (mcp_server.py), nên kết quả như nhau dù dùng ô câu lệnh hay Claude Code.

  ANTHROPIC_API_KEY   bắt buộc; không có thì giao diện ẩn ô câu lệnh và chỉ cách dùng MCP
  STUDIO_MODEL        mặc định claude-opus-5-5
  STUDIO_EFFORT       low | medium | high | xhigh | max, mặc định medium

  python3 assistant.py   # tự kiểm vòng lặp công cụ với một API giả, không gọi mạng
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

API = "https://api.anthropic.com/v1/messages"
MAX_TURNS = 14
MAX_RESULT = 40_000   # ký tự mỗi kết quả công cụ gửi lại cho mô hình

SYSTEM = """You turn a user's request (often Vietnamese) into a scene spec for LiDAR Scene Studio, a tool that inserts
labelled objects (cut from real scans, or ray-cast from 3D models) into existing LiDAR scenes of ONE dataset, optionally
adds rain or fog, and checks every inserted object. The dataset is fixed by the user; you cannot change it.

Workflow: describe_dataset and spec_reference first. Optionally find_frames / describe_frame to see what scenes look
like. Write a spec that keeps the user's words in "prompt" and uses only labels the dataset or 3D models have.
preview_spec on 2-3 scenes, read the rejection reasons, adjust zone, range, count or frame filters, preview again.
When the preview places what was asked, call submit_spec; that ends your work.

If part of the request cannot be expressed (no such class or 3D model, no ego pose for motion, unsupported weather such
as snow or night), do not drop it silently: either submit the closest spec and say exactly what is missing, or, if
nothing meaningful is left, do not submit and explain why. Reply to the user in Vietnamese, briefly."""

_obj = {"type": "object", "description": "scene spec JSON, see spec_reference"}
TOOLS = [
    {"name": "describe_dataset", "description": "Classes with donor counts, 3D models, map, ego pose, locations and words used in scene descriptions of the dataset.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "spec_reference", "description": "Scene-spec vocabulary and the example specs (scenarios).",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "find_frames", "description": "Frames matching a frames.where filter: how many scenes/segments and a few frame ids.",
     "input_schema": {"type": "object", "properties": {"where": {"type": "object"}, "length": {"type": "integer"}, "limit": {"type": "integer"}}}},
    {"name": "describe_frame", "description": "One frame in numbers: existing objects relative to the ego vehicle, road and free space around, free cells per zone.",
     "input_schema": {"type": "object", "properties": {"frame": {"type": "string"}}, "required": ["frame"]}},
    {"name": "preview_spec", "description": "Validate a spec and compile a few scenes: placements, requested vs obtained, rejection reasons, notes.",
     "input_schema": {"type": "object", "properties": {"spec": _obj, "scenes": {"type": "integer"}}, "required": ["spec"]}},
    {"name": "submit_spec", "description": "Hand the final spec to the user. It is previewed once more; it is accepted only if it validates and places at least one scene (or is weather-only).",
     "input_schema": {"type": "object", "properties": {"spec": _obj, "summary": {"type": "string", "description": "one or two Vietnamese sentences for the user: what the spec does and what could not be expressed"}},
                      "required": ["spec", "summary"]}},
]


def available() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def settings() -> dict:
    return {"model": os.environ.get("STUDIO_MODEL", "claude-opus-5-5"), "effort": os.environ.get("STUDIO_EFFORT", "medium")}


def post(body: dict) -> dict:
    """Một lần gọi Messages API. Lỗi HTTP thành RuntimeError có thông báo của API."""
    req = urllib.request.Request(API, json.dumps(body).encode(), method="POST", headers={
        "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2026-10-21",
        "anthropic-beta": "server-side-fallback-2026-07-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", {}).get("message", "")
        except (ValueError, AttributeError):
            msg = ""
        raise RuntimeError(f"Claude API trả lỗi {e.code}: {msg or e.reason}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"Không gọi được Claude API: {e.reason}") from None


def _text(content) -> str:
    return "\n".join(b["text"] for b in content if b.get("type") == "text").strip()


def ask(prompt: str, dataset: str, run_tool, call=post, note=None, cfg=None, think=None) -> dict:
    """Vòng lặp công cụ. run_tool(tên, đầu vào) -> dict (lỗi thì raise). note(chuỗi): báo tiến độ cho giao diện.
    Trả {"spec": bản mô tả hoặc None, "preview": kết quả thử lần cuối, "message": lời Claude, "turns": số lượt}."""
    cfg, note = cfg or settings(), note or (lambda s: None)   # cfg: model và mức suy nghĩ chọn ở Cài đặt > AI
    messages = [{"role": "user", "content": f"Dataset: {dataset}\n\nRequest: {prompt}"}]
    for turn in range(1, MAX_TURNS + 1):
        note(f"Claude đang suy nghĩ (lượt {turn})")
        r = call({"model": cfg["model"], "max_tokens": 16000, "system": SYSTEM, "tools": TOOLS, "messages": messages,
                  "output_config": {"effort": cfg["effort"]}, "cache_control": {"type": "ephemeral"}, "fallbacks": "default"})
        if r.get("stop_reason") == "refusal":
            return {"spec": None, "message": "Claude từ chối yêu cầu này" + (f" ({r['stop_details'].get('category')})" if r.get("stop_details") else "") + ".", "turns": turn}
        if r.get("stop_reason") == "max_tokens":
            return {"spec": None, "message": "Câu trả lời của Claude bị cắt vì quá dài. Thử viết yêu cầu gọn hơn.", "turns": turn}
        for b in r["content"]:   # khối suy nghĩ và lời Claude: giao diện hiện như khung chat
            if think and b.get("type") in ("thinking", "text"):
                think(b.get("thinking") or b.get("text") or "")
        messages.append({"role": "assistant", "content": r["content"]})   # trả lại nguyên vẹn: khối suy nghĩ phải giữ đúng như nhận
        uses = [b for b in r["content"] if b.get("type") == "tool_use"]
        if not uses:
            return {"spec": None, "message": _text(r["content"]) or "Claude không nộp bản mô tả nào.", "turns": turn}
        results, done = [], None
        for u in uses:
            note(f"Claude gọi {u['name']}")
            try:
                out, err = run_tool(u["name"], u.get("input") or {}), False
            except Exception as e:   # lỗi công cụ là thông tin cho mô hình sửa, không làm hỏng cả vòng
                out, err = {"error": str(e).strip("'")}, True
            if u["name"] == "submit_spec" and not err and out.get("accepted"):
                done = {"spec": u["input"]["spec"], "preview": out, "message": str(u["input"].get("summary") or _text(r["content"])), "turns": turn}
            results.append({"type": "tool_result", "tool_use_id": u["id"], "content": json.dumps(out, ensure_ascii=False)[:MAX_RESULT], "is_error": err})
        if done:
            return done
        messages.append({"role": "user", "content": results})
    return {"spec": None, "message": f"Claude chưa nộp bản mô tả sau {MAX_TURNS} lượt.", "turns": MAX_TURNS}


def demo():
    """API giả: lượt 1 gọi preview_spec với bản sai, lượt 2 nộp bản đúng. Kiểm vòng lặp, kết quả lỗi và điều kiện dừng."""
    seen = []

    def fake(body):
        seen.append(body)
        n = len(seen)
        assert body["tools"] == TOOLS and body["messages"][0]["role"] == "user" and body["fallbacks"] == "default"
        if n == 1:
            return {"stop_reason": "tool_use", "content": [{"type": "thinking", "thinking": "", "signature": "s"},
                                                           {"type": "tool_use", "id": "t1", "name": "preview_spec", "input": {"spec": {"objects": [{"label": "unicorn"}]}}}]}
        last = body["messages"][-1]["content"][0]
        assert body["messages"][-2]["content"][0]["type"] == "thinking"   # khối suy nghĩ được trả lại nguyên vẹn
        assert last["type"] == "tool_result" and last["is_error"] and "unicorn" in last["content"]
        return {"stop_reason": "tool_use", "content": [{"type": "text", "text": "Đã sửa."},
                                                       {"type": "tool_use", "id": "t2", "name": "submit_spec", "input": {"spec": {"objects": [{"label": "cow"}]}, "summary": "Bò qua đường."}}]}

    def tool(name, inp):
        if inp["spec"]["objects"][0]["label"] == "unicorn":
            raise ValueError("objects[0].label: 'unicorn' không có")
        return {"accepted": True, "report": {"scenes": 2}}

    res = ask("bò qua đường", "demo", tool, call=fake)
    assert res["spec"] == {"objects": [{"label": "cow"}]} and res["message"] == "Bò qua đường." and res["turns"] == 2
    # trả lời bằng chữ, không nộp: spec None, lời giải thích giữ nguyên
    res = ask("máy bay hạ cánh", "demo", tool, call=lambda b: {"stop_reason": "end_turn", "content": [{"type": "text", "text": "Không có máy bay."}]})
    assert res == {"spec": None, "message": "Không có máy bay.", "turns": 1}
    print("assistant.py: ok")


if __name__ == "__main__":
    demo()
