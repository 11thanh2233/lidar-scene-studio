# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp>=2.3,<3"]
# ///
"""mcp_server.py — LiDAR Scene Studio cho Claude Code / Codex qua MCP (stdio).

Tiến trình mỏng: mỗi tool là một lời gọi HTTP tới app.py trên 127.0.0.1:8932. app.py chưa chạy thì tự bật nó lên thành
tiến trình riêng, nên lô vẫn chạy tiếp khi phiên AI đóng và hiện ngay trong màn Kết quả của Studio.
Point cloud không rời máy: AI chỉ nhận số liệu tóm tắt (và ảnh nhìn từ trên xuống nếu tự xin).

  claude mcp add lidar-scene-studio -- uv run /đường/dẫn/A-001/source-tool/lidar-scene-studio/mcp_server.py
  # Codex, ~/.codex/config.toml:
  #   [mcp_servers.lidar-scene-studio]
  #   command = "uv"
  #   args = ["run", "/đường/dẫn/A-001/source-tool/lidar-scene-studio/mcp_server.py"]

Biến môi trường: STUDIO_PYTHON (python có numpy/scipy để chạy app.py, mặc định python3), STUDIO_PORT (mặc định 8932).

Nhật ký: mỗi message từ client (initialize, tools/list, tools/call...) thành một dòng JSON trong runs/mcp_calls.jsonl:
tool nào, tham số, bao lâu, lỗi gì, trả về gì (rút gọn) và các lời gọi HTTP xuống app.py. Xem ở Studio, màn Nhật ký MCP.
"""
from __future__ import annotations

import asyncio
import base64
import contextvars
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from mcp.server.context import CallNext, ServerRequestContext
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

ROOT = Path(__file__).resolve().parent
RUNS = Path(os.environ.get("STUDIO_HOME") or ROOT) / "runs"   # cùng chỗ với app.py
PORT = int(os.environ.get("STUDIO_PORT", "8932"))
BASE = f"http://127.0.0.1:{PORT}/api/"

INSTRUCTIONS = """LiDAR Scene Studio inserts labelled objects (cut from real scans, or ray-cast from 3D models) into existing
LiDAR scenes, optionally adds rain or fog, checks every inserted object, and exports a CVAT package. Everything runs on
the user's machine.

To turn a request such as "make a dataset of cattle crossing the road in the rain" into a dataset:
1. list_datasets, then describe_dataset for the one you will use (classes with donor counts, 3D models, map, ego pose,
   words in scene descriptions). Pick the dataset that can express the request.
2. spec_reference: read the scene-spec vocabulary and the example specs.
3. Optionally find_frames / describe_frame to see what scenes look like (objects, free road ahead, zones).
4. Write a spec. Keep the user's words in "prompt". Use only labels the dataset or 3D models have.
5. preview_spec on a few scenes. Read the rejection reasons; adjust zone, range, count or frame filters; preview again.
6. start_dataset, then get_status with wait_seconds to follow progress; tell the user the stage and percentage.
7. When done, report requested vs obtained scenes, objects per scene, valid rate, rejection reasons and notes, then
   export_dataset and give the file paths.
If part of the request cannot be expressed (no such class or model, no ego pose for motion, weather not supported),
say so plainly instead of dropping it silently."""

# ---------------------------------------------------------------- nhật ký
LOG = RUNS / "mcp_calls.jsonl"
LOG_MAX = 5_000_000   # quá cỡ này thì đổi tên thành .jsonl.1 (đè bản cũ) và ghi file mới
SESSION = time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"   # stdio: một tiến trình là một phiên
CLIENT: dict = {}
HTTP: contextvars.ContextVar[list | None] = contextvars.ContextVar("http", default=None)   # lời gọi HTTP của message đang xử lý
QUIET = {"ping"}


def _clip(v: Any, n: int = 4000) -> Any:
    """Giữ nguyên nếu ngắn; dài quá thì thành chuỗi JSON cắt bớt để một dòng nhật ký không phình."""
    s = json.dumps(v, ensure_ascii=False, default=str)
    return v if len(s) <= n else s[:n] + "…"


def _summary(r: Any) -> dict:
    """r là kết quả đã ở dạng gửi đi (dict: content, isError), vì SDK tuần tự hoá ngay trong chuỗi middleware."""
    r = r if isinstance(r, dict) else {}
    content = r.get("content") or []
    text = "".join(c.get("text", "") for c in content if c.get("type") == "text")
    return {"is_error": bool(r.get("isError")), "bytes": len(text.encode()),
            "images": sum(c.get("type") == "image" for c in content), "preview": text[:1500]}


def _write(rec: dict) -> None:
    try:
        LOG.parent.mkdir(exist_ok=True)
        if LOG.exists() and LOG.stat().st_size > LOG_MAX:
            LOG.replace(LOG.with_suffix(".jsonl.1"))
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    except OSError:   # nhật ký hỏng không được làm hỏng lời gọi tool
        pass


class CallLog:
    """Middleware của SDK: bọc mọi message vào, kể cả lỗi tham số và tool không tồn tại, nên không phải sửa từng tool."""

    async def __call__(self, ctx: ServerRequestContext, call_next: CallNext):
        if ctx.method in QUIET:
            return await call_next(ctx)
        p = dict(ctx.params or {})
        if ctx.method == "initialize":
            CLIENT.update(p.get("clientInfo") or {})
        rec: dict = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "session": SESSION,
                     "client": " ".join(str(CLIENT[k]) for k in ("name", "version") if CLIENT.get(k)) or None,
                     "method": ctx.method, "id": ctx.request_id}
        if ctx.method == "tools/call":
            rec.update(tool=p.get("name"), args=_clip(p.get("arguments") or {}))
        elif ctx.method == "initialize":
            rec["args"] = {"client": p.get("clientInfo"), "protocol": p.get("protocolVersion")}
        calls: list = []
        token, t0 = HTTP.set(calls), time.monotonic()
        try:
            r = await call_next(ctx)
            rec["ok"] = True
            if ctx.method == "tools/call":
                rec["result"] = _summary(r)
                rec["ok"] = not rec["result"]["is_error"]
                if not rec["ok"]:
                    rec["error"] = rec["result"]["preview"][:1000]
            return r
        except BaseException as e:   # CancelledError cũng ghi, rồi ném tiếp
            rec.update(ok=False, error=f"{type(e).__name__}: {e}"[:1000])
            raise
        finally:
            HTTP.reset(token)
            rec.update(ms=round(1000 * (time.monotonic() - t0)), http=calls)
            _write(rec)


mcp = MCPServer("lidar-scene-studio", instructions=INSTRUCTIONS, middleware=[CallLog()])


# ---------------------------------------------------------------- HTTP tới app.py
def _up() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.5):
            return True
    except OSError:
        return False


def studio_python() -> str:
    """Python để chạy app.py: cần numpy và scipy. `uv run` đặt python của môi trường MCP (không có hai thư viện đó) lên
    đầu PATH, nên bỏ các thư mục của môi trường này khỏi PATH trước khi tìm python3."""
    if os.environ.get("STUDIO_PYTHON"):
        return os.environ["STUDIO_PYTHON"]
    mine = {str(Path(sys.prefix).resolve()), str(Path(sys.base_prefix).resolve())}
    path = os.pathsep.join(d for d in os.environ.get("PATH", "").split(os.pathsep)
                           if d and not any(str(Path(d).resolve()).startswith(m) for m in mine) and ".venv" not in d)
    found = [shutil.which(n, path=path) for n in ("python3", "python")]
    for base in ("/opt/homebrew", "/usr/local"):   # Homebrew: python3 nằm trong libexec của từng phiên bản
        found += sorted(map(str, Path(base).glob("opt/python@3.*/libexec/bin/python3")), reverse=True) + [f"{base}/bin/python3"]
    for exe in [*found, "/usr/bin/python3"]:
        if exe and Path(exe).exists() and subprocess.run([exe, "-c", "import numpy, scipy"], capture_output=True).returncode == 0:
            return exe
    raise ToolError("No Python with numpy and scipy found to run app.py. Set STUDIO_PYTHON to one, e.g. STUDIO_PYTHON=/opt/homebrew/bin/python3.")


def ensure_app() -> None:
    """Bật app.py nếu chưa chạy. Nó sống tách khỏi tiến trình này (start_new_session) để lô chạy tiếp sau khi phiên AI đóng."""
    if _up():
        return
    RUNS.mkdir(parents=True, exist_ok=True)
    log = (RUNS / "app.log").open("ab")
    t0 = time.monotonic()
    subprocess.Popen([studio_python(), "-I", str(ROOT / "app.py")], cwd=ROOT,
                     stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    for _ in range(60):
        if _up():
            if (calls := HTTP.get()) is not None:
                calls.append({"m": "START", "path": "app.py", "status": "ok", "ms": round(1000 * (time.monotonic() - t0))})
            return
        time.sleep(0.5)
    raise ToolError(f"Could not start LiDAR Scene Studio (app.py) on port {PORT}. See {ROOT / 'runs' / 'app.log'}.")


def _call(method: str, path: str, body: dict | None = None, timeout: float = 600) -> Any:
    ensure_app()
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data is not None else {})
    t0, status, size = time.monotonic(), None, 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            status, size = r.status, len(raw)
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        status = e.code
        try:
            msg = json.loads(e.read()).get("error", "")
        except ValueError:
            msg = ""
        raise ToolError(f"Studio refused the request ({e.code}): {msg or e.reason}") from None
    finally:
        if (calls := HTTP.get()) is not None:   # to_thread chép context, nên đây vẫn là danh sách của message đang chạy
            calls.append({"m": method, "path": path.split("?")[0], "status": status, "bytes": size,
                          "ms": round(1000 * (time.monotonic() - t0))})


async def call(method: str, path: str, body: dict | None = None, timeout: float = 600) -> Any:
    return await asyncio.to_thread(_call, method, path, body, timeout)


def q(**kw) -> str:
    return urllib.parse.urlencode({k: v for k, v in kw.items() if v is not None})


def _files(run_id: str, names) -> list[str]:
    return [str(RUNS / run_id / n) for n in names]


# ---------------------------------------------------------------- tool
@mcp.tool()
async def list_datasets() -> list[dict]:
    """List the datasets available on this machine: frames, scenes, labels, classes, whether a road map and per-point
    segmentation exist. Use describe_dataset for donor counts, 3D models and ego pose before writing a spec."""
    return await call("GET", "datasets")


@mcp.tool()
async def describe_dataset(dataset: str) -> dict:
    """Everything needed to write a scene spec for one dataset: donor objects per class (what can be inserted from real
    scans), 3D model names (insertable without donors), has_pose (needed for multi-frame scenes and motion), has_map,
    locations, and the most common words of the scene descriptions (usable in frames.where.desc_any). The first call
    builds the donor bank and can take about 15 seconds."""
    return await call("GET", "datasets/brief?" + q(dataset=dataset))


@mcp.tool()
async def spec_reference() -> dict:
    """The scene-spec vocabulary (zones, headings, motion, groups, weather, rejection reasons) and the example specs
    shipped with the tool. Read this before writing a spec."""
    return await call("GET", "spec/reference")


@mcp.tool()
async def find_frames(dataset: str, where: dict | None = None, length: int = 1, limit: int = 20) -> dict:
    """Scenes matching a frames.where filter (desc_any, desc_all, location, max_objects, has_labels), cut into runs of
    `length` consecutive frames. Returns how many match and the first frame of up to `limit` of them."""
    return await call("POST", "frames/find", {"dataset": dataset, "where": where or {}, "length": length, "limit": limit})


@mcp.tool()
async def describe_frame(dataset: str, frame: str, image: bool = False) -> list:
    """One frame in numbers: scene description, existing objects (ahead/left of the ego vehicle, distance, heading,
    moving), drivable area and free area in 9 cells ahead of the ego vehicle, and how many cells each zone offers.
    image=True also returns a top-down picture of the frame (the points stay on this machine; only the picture is sent)."""
    r = await call("GET", "frames/describe?" + q(dataset=dataset, frame=frame, image=int(image)))
    png = r.pop("image_png", None)
    out: list = [json.dumps(r, ensure_ascii=False)]
    if png:
        out.append(Image(data=base64.b64decode(png), format="png"))
    return out


@mcp.tool()
async def preview_spec(dataset: str, spec: dict, scenes: int = 3) -> dict:
    """Compile the spec on its first few scenes without writing anything. Returns spec errors (fix them first), or the
    placements per frame and a report: scenes obtained, objects per scene, rejection reasons, dropped scenes with why,
    notes. Use it to tune the spec before start_dataset."""
    r = await call("POST", "spec/preview", {"dataset": dataset, "spec": spec, "scenes": scenes})
    if r.get("manual"):
        r["placements"] = {fid: v for fid, v in list(r.pop("manual").items())[:16]}
    return r


@mcp.tool()
async def start_dataset(dataset: str, spec: dict, name: str | None = None) -> dict:
    """Start building the dataset described by the spec, in the background. Returns the run id. Only one run can be
    in progress at a time. The run also appears in the Studio window (http://localhost:8932, Results screen).
    Follow it with get_status."""
    m = await call("POST", "runs", {"dataset": dataset, "spec": spec, "name": name})
    return {"run_id": m["id"], "name": m["name"], "status": m["status"], "frames_max": m["params"]["targets"],
            "studio": f"http://localhost:{PORT}"}


def _status(m: dict, job: dict) -> dict:
    out = {"run_id": m["id"], "name": m["name"], "status": m["status"], "dataset": m["dataset"]}
    if m["status"] == "running" and job.get("id") == m["id"]:
        tot = job.get("total") or 0
        out.update(stage=job.get("stage"), done=job.get("done"), total=tot,
                   percent=round(100 * job["done"] / tot) if tot else None)
    if m.get("error"):
        out["error"] = m["error"]
    for k in ("spec_report", "summary", "insert", "weather_stats", "seconds", "prompt"):
        if m.get(k) is not None:
            out[k] = m[k]
    if m["status"] == "done":
        out["folder"] = str(RUNS / m["id"])
        out["files"] = _files(m["id"], m.get("files", []))
    return out


@mcp.tool()
async def get_status(run_id: str, wait_seconds: int = 0, ctx: Context | None = None) -> dict:
    """Progress of a run: stage, done/total and percent while running; when finished, the report (requested vs obtained
    scenes, objects per scene, rejection reasons, notes), the checker summary (valid rate, error codes) and file paths.
    wait_seconds (max 50) waits for the run to finish, sending progress updates meanwhile, instead of returning at once."""
    end = time.monotonic() + max(0, min(int(wait_seconds), 50))
    while True:
        m, job = await call("GET", f"runs/{run_id}"), await call("GET", "job")
        st = _status(m, job)
        if ctx is not None and st.get("total"):
            await ctx.report_progress(st["done"], st["total"], st.get("stage"))
        if m["status"] != "running" or time.monotonic() >= end:
            return st
        await asyncio.sleep(1.0)


@mcp.tool()
async def list_runs(limit: int = 10) -> list[dict]:
    """The most recent runs (any origin: this tool, the Studio window), newest first, with status and valid rate."""
    runs = await call("GET", "runs")
    return [{"run_id": m["id"], "name": m["name"], "dataset": m["dataset"], "status": m["status"], "created": m["created"],
             "prompt": m.get("prompt"), "valid": (m.get("summary") or {}).get("valid_extended_txt")} for m in runs[:limit]]


@mcp.tool()
async def export_dataset(run_id: str) -> dict:
    """Export a finished run as a CVAT 3D package (task.zip with point clouds and camera images, annotations.zip in
    Datumaro 3D 1.0) plus a Markdown report. Returns absolute paths on this machine, including dataset_card.md."""
    cv = await call("POST", f"runs/{run_id}/export", {"kind": "cvat"})
    rp = await call("POST", f"runs/{run_id}/export", {"kind": "report"})
    m = await call("GET", f"runs/{run_id}")
    return {"message": cv["message"], "files": _files(run_id, sorted(set(cv["files"] + rp["files"] + m.get("files", []))))}


if __name__ == "__main__":
    mcp.run("stdio")
