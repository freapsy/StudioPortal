#!/usr/bin/env python3
"""StudioPortal 24/7 Gateway & Bigki Auto-Sleep Guard fuer base (Geekom A6).

Laeuft leichtgewichtig (~35 MB RAM, mem_limit 256m) im Docker-Stack /srv/stacks/studioportal
und stellt das iPhone-Gateway auf Port 8791 (Tailscale-only + Loopback) bereit.
Weckt bigki bei Bedarf automatisch per Wake-on-LAN und faehrt bigki nach konfigurierbarem
Leerlauf (Standard 25 min, strikt nur bei komplett freien GPUs & ohne Blender-Sitzungen)
leise ueber id_bigki_power wieder herunter.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import ipaddress
import json
import mimetypes
import os
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

ROOT = Path(os.environ.get("STUDIOPORTAL_ROOT", "/srv/studioportal"))
MEDIA = ROOT / "media"
CHATS = ROOT / "chats"
UPLOADS = ROOT / "uploads"
STATE_DIR = ROOT / "state"
GW_DIR = ROOT / "gateway"
THUMB_CACHE = STATE_DIR / "thumbs"
SCRIPTS_DIR = Path(os.environ.get("STUDIOPORTAL_SCRIPTS", "/srv/scripts"))
SSH_DIR = Path(os.environ.get("STUDIOPORTAL_SSH_DIR", "/home/base/.ssh"))
PORT = int(os.environ.get("STUDIOPORTAL_GATEWAY_PORT", "8791"))
BIND = os.environ.get("STUDIOPORTAL_GATEWAY_BIND", "0.0.0.0")

ALLOWED_NETS = [
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fd7a:115c:a1e0::/48"),
]

EXT_MAP = {
    "image": {".png", ".jpg", ".jpeg", ".webp"},
    "music": {".mp3", ".wav"},
    "speech": {".wav", ".mp3", ".m4a"},
    "video": {".mp4", ".mov"},
    "model": {".blend", ".glb", ".gltf", ".obj", ".stl"},
}

JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()
WAKE_LOCK = threading.Lock()


def load_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def cfg() -> dict[str, str]:
    out = {}
    out.update(load_env(SCRIPTS_DIR / "bigki.env"))
    out.update(load_env(ROOT / "config.env"))
    return out


def read_token() -> str:
    return (GW_DIR / "token").read_text(encoding="utf-8").strip()


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def update_power_state(**updates) -> dict:
    path = STATE_DIR / "bigki-power.json"
    st = read_json(path, {})
    st.update(updates)
    write_json(path, st)
    return st


def client_allowed(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return any(ip in net for net in ALLOWED_NETS)
    except ValueError:
        return False


def tcp_open(host: str, port: int = 22, timeout: float = 2.0) -> bool:
    if not host:
        return False
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def send_wol(mac: str, broadcast: str = "") -> None:
    hex_mac = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(hex_mac) != 12:
        raise RuntimeError(f"Ungueltige MAC-Adresse: {mac}")
    packet = b"\xff" * 6 + bytes.fromhex(hex_mac) * 16
    targets = [t for t in (broadcast, "255.255.255.255") if t]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for addr in targets:
            try:
                s.sendto(packet, (addr, 9))
            except OSError:
                pass


def wake_bigki(progress=None, cancel_event: threading.Event | None = None, wait_seconds: int = 120) -> None:
    conf = cfg()
    host = conf.get("BIGKI_HOST", "")
    mac = conf.get("BIGKI_MAC", "")
    broadcast = conf.get("BIGKI_BROADCAST", "")
    ts = time.time()
    update_power_state(last_wake=ts, last_activity=ts, free_since=None)
    if tcp_open(host, 22, timeout=1.5):
        return
    with WAKE_LOCK:
        if tcp_open(host, 22, timeout=1.5):
            return
        if not mac:
            raise RuntimeError("BIGKI_MAC fehlt in /srv/scripts/bigki.env.")
        send_wol(mac, broadcast)
    start = time.time()
    while time.time() - start < wait_seconds:
        if cancel_event and cancel_event.is_set():
            raise RuntimeError("Abgebrochen.")
        if tcp_open(host, 22, timeout=2.0):
            # Kurze Atempause bis sshd + Tailscale komplett bereit sind
            time.sleep(2.0)
            update_power_state(last_activity=time.time(), free_since=None)
            return
        elapsed = int(time.time() - start)
        if progress:
            progress(f"Wecke bigki ueber Zentrale ({elapsed} s) ...")
        time.sleep(3.0)
    raise RuntimeError("bigki hat nach Wake-on-LAN nicht rechtzeitig geantwortet.")


def sleep_bigki_cmd() -> str:
    conf = cfg()
    host = conf.get("BIGKI_HOST", "")
    user = conf.get("BIGKI_USER", "bigki")
    fallback = conf.get("BIGKI_LAN_FALLBACK", "")
    key = SSH_DIR / "id_bigki_power"
    kh = SSH_DIR / "known_hosts"
    if not key.is_file():
        raise RuntimeError("Poweroff-Key id_bigki_power fehlt.")
    for target in (host, fallback):
        if not target:
            continue
        cmd = [
            "ssh", "-i", str(key), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
            "-o", "ConnectTimeout=6",
            f"{user}@{target}",
        ]
        if kh.is_file():
            cmd = [
                "ssh", "-i", str(key), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
                "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={kh}",
                "-o", "ConnectTimeout=6",
                f"{user}@{target}",
            ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if res.returncode in (0, 255):
            update_power_state(last_sleep=time.time(), free_since=None)
            return "Shutdown-Befehl an bigki gesendet."
    raise RuntimeError("Shutdown-Befehl an bigki fehlgeschlagen.")


def bigki_ssh_cmd() -> list[str]:
    conf = cfg()
    host = conf.get("BIGKI_HOST", "")
    user = conf.get("BIGKI_USER", "bigki")
    key = SSH_DIR / "studioportal_bigki_ed25519"
    kh = SSH_DIR / "studioportal_bigki_known_hosts"
    if not host or not key.is_file():
        raise RuntimeError("bigki-Worker-Zugang auf base ist noch nicht eingerichtet.")
    args = [
        "ssh", "-T", "-i", str(key),
        "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
        "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=8",
        "-o", "ClearAllForwardings=yes",
    ]
    if kh.is_file():
        args += ["-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={kh}", "-o", "GlobalKnownHostsFile=/dev/null"]
    else:
        args += ["-o", "StrictHostKeyChecking=accept-new"]
    args += [f"{user}@{host}", "studioportal"]
    return args


def run_worker(request: dict, on_event, cancel_event: threading.Event | None = None,
               auto_wake: bool = True, progress=None) -> None:
    req = dict(request)
    req.setdefault("origin", "iPhone · Zentrale")
    if auto_wake:
        wake_bigki(progress=progress, cancel_event=cancel_event)
        update_power_state(last_activity=time.time(), free_since=None)
    cmd = bigki_ssh_cmd()
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    assert proc.stdin and proc.stdout and proc.stderr
    proc.stdin.write(json.dumps(req) + "\n")
    proc.stdin.flush()

    def watch_cancel():
        while proc.poll() is None:
            if cancel_event and cancel_event.is_set():
                try:
                    proc.stdin.write("abbrechen\n")
                    proc.stdin.flush()
                    proc.stdin.close()
                except Exception:
                    pass
                time.sleep(3)
                if proc.poll() is None:
                    proc.terminate()
                return
            time.sleep(0.5)

    if cancel_event:
        threading.Thread(target=watch_cancel, daemon=True).start()

    for line in proc.stdout:
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        on_event(ev)

    proc.wait()
    stderr_text = proc.stderr.read().strip()
    if cancel_event and cancel_event.is_set():
        raise RuntimeError("Abgebrochen.")
    if proc.returncode == 255:
        raise RuntimeError(f"bigki nicht erreichbar. {stderr_text[:200]}")


def fetch_machine(timeout: float = 10.0) -> dict | None:
    conf = cfg()
    host = conf.get("BIGKI_HOST", "")
    if not tcp_open(host, 22, timeout=1.5):
        return None
    result = {}
    try:
        def on_ev(ev):
            if ev.get("type") == "machine":
                result.update(ev)
        run_worker({"operation": "machine", "origin": "base · Status"}, on_ev, auto_wake=False)
    except Exception:
        return None
    return result or None


def is_bigki_busy(machine: dict | None) -> tuple[bool, str]:
    if machine is None:
        return True, "Status unbekannt"
    if machine.get("lock") not in (None, "free", "unknown"):
        return True, f"Sperre {machine.get('lock')}"
    if machine.get("queue"):
        return True, "Warteschlange aktiv"
    if machine.get("sessions"):
        return True, "Blender-Sitzung offen"
    for card in machine.get("cards") or []:
        if card.get("job") or card.get("foreign"):
            return True, f"Karte {card.get('index')} belegt"
        if (card.get("busy_percent") or 0) > 15 or (card.get("vram_gb") or 0) > 1.0:
            return True, f"Karte {card.get('index')} aktiv"
    return False, "frei"


def idle_guard_loop() -> None:
    """Prueft alle 120 s ob bigki komplett leer laeuft und faehrt es nach BIGKI_IDLE_MINUTES leise herunter."""
    while True:
        time.sleep(120)
        try:
            conf = cfg()
            if conf.get("AUTO_SLEEP", "1") != "1":
                continue
            idle_min = max(5, int(conf.get("BIGKI_IDLE_MINUTES", "25")))
            host = conf.get("BIGKI_HOST", "")
            if not tcp_open(host, 22, timeout=2.0):
                update_power_state(free_since=None)
                continue
            with JOBS_LOCK:
                running_local = any(j["state"] == "läuft" for j in JOBS.values())
            if running_local:
                update_power_state(last_activity=time.time(), free_since=None)
                continue
            machine = fetch_machine()
            busy, reason = is_bigki_busy(machine)
            now = time.time()
            st = read_json(STATE_DIR / "bigki-power.json", {})
            if busy:
                update_power_state(last_activity=now, free_since=None)
                continue
            free_since = st.get("free_since") or now
            if not st.get("free_since"):
                update_power_state(free_since=free_since)
            last_act = max(st.get("last_activity") or 0, st.get("last_wake") or 0)
            quiet_s = min(now - free_since, now - last_act) if last_act else (now - free_since)
            if quiet_s >= idle_min * 60:
                print(f"[idle-guard] bigki seit {int(quiet_s // 60)} min komplett frei ({reason}) -> fahre leise herunter", flush=True)
                sleep_bigki_cmd()
        except Exception as exc:
            print(f"[idle-guard] Warnung: {exc}", flush=True)


def library_items(kind_filter: str | None, search: str, limit: int) -> list[dict]:
    items = []
    q = search.strip().lower()
    kinds = [kind_filter] if kind_filter in EXT_MAP else list(EXT_MAP.keys())
    for kind in kinds:
        folder = MEDIA / kind
        if not folder.is_dir():
            continue
        exts = EXT_MAP[kind]
        for entry in folder.rglob("*"):
            if not entry.is_file() or entry.name.startswith("."):
                continue
            if entry.suffix.lower() not in exts:
                continue
            stat = entry.stat()
            sidecar = entry.with_suffix(".json")
            meta = read_json(sidecar, {}) if sidecar.is_file() else {}
            title = (meta.get("prompt") or meta.get("title") or entry.stem)[:120]
            detail = meta.get("preset") or meta.get("style") or ""
            origin = meta.get("origin") or ""
            if q and q not in title.lower() and q not in entry.name.lower() and q not in detail.lower():
                continue
            preview = str(entry) if kind == "image" else None
            if kind == "video":
                poster = entry.with_suffix(".jpg")
                if poster.is_file():
                    preview = str(poster)
            elif kind == "model":
                for suf in (".preview.png", ".png", ".jpg"):
                    p = entry.with_suffix(suf)
                    if p.is_file():
                        preview = str(p)
                        break
            row = {
                "kind": kind,
                "file": str(entry),
                "title": title,
                "detail": detail,
                "origin": origin,
                "bytes": stat.st_size,
                "date": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            if preview:
                row["preview"] = preview
            items.append((stat.st_mtime, row))
    items.sort(key=lambda x: x[0], reverse=True)
    return [row for _, row in items[:max(1, min(limit, 500))]]


def safe_library_path(raw: str) -> Path:
    if not raw:
        raise ValueError("path fehlt.")
    p = Path(raw).resolve()
    allowed_roots = [MEDIA.resolve(), UPLOADS.resolve()]
    if not any(str(p).startswith(str(r) + "/") for r in allowed_roots) or not p.is_file():
        raise ValueError("Datei liegt nicht in der Bibliothek.")
    return p


def forward_to_mac_mini(method: str, path_and_query: str, body: bytes | None, content_type: str | None, token: str):
    base_url = cfg().get("MAC_MINI_GATEWAY_URL", "").rstrip("/")
    if not base_url:
        raise RuntimeError("Fuer diese macOS-Funktion (PhotoCraft/Diktat) muss der Mac mini eingeschaltet sein.")
    req = urllib.request.Request(
        base_url + path_and_query,
        data=body,
        method=method,
        headers={"Authorization": f"Bearer {token}", **({"Content-Type": content_type} if content_type else {})},
    )
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=180, context=ctx) as resp:
            return resp.status, resp.headers.get("Content-Type", "application/json"), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", "application/json"), e.read()
    except Exception:
        raise RuntimeError("Der Mac mini ist gerade nicht erreichbar (wird nur fuer PhotoCraft/Diktat benoetigt).")


def execute_job(job: dict, tool: str, args: dict) -> None:
    cancel_ev: threading.Event = job["cancel"]
    def set_progress(text: str):
        with JOBS_LOCK:
            job["progress"] = text

    try:
        if tool in ("llm_chat", "llm"):
            action = args.get("action") or ("chat" if ("prompt" in args or "messages" in args) else "status")
            req = {"operation": "llm", "action": action, "origin": "iPhone · App"}
            if action == "chat":
                msgs = args.get("messages") or []
                if not msgs and args.get("prompt"):
                    msgs = [{"role": "user", "content": args["prompt"]}]
                effort = str(args.get("reasoning_effort") or args.get("thinking") or "none").lower()
                if effort in ("true", "1"):
                    effort = "medium"
                elif effort in ("false", "0", "off", "aus"):
                    effort = "none"
                req["messages"] = msgs
                req["thinking"] = effort != "none"
                req["reasoning_effort"] = effort
                if "max_tokens" in args:
                    req["max_tokens"] = args["max_tokens"]
            elif action == "stop":
                req["force"] = bool(args.get("force", False))
            res_holder = {}
            err_holder = []

            def on_ev(ev):
                t = ev.get("type")
                if t == "token":
                    with JOBS_LOCK:
                        job["partial"] += ev.get("text", "")
                elif t in ("status", "waiting"):
                    set_progress(ev.get("message", ""))
                elif t == "result":
                    res_holder.update(ev.get("result") or {})
                elif t == "error":
                    err_holder.append(ev.get("message") or "Fehler auf bigki")

            run_worker(req, on_ev, cancel_event=cancel_ev, auto_wake=(action != "status"), progress=set_progress)
            if err_holder:
                raise RuntimeError(err_holder[0])
            result = res_holder

        elif tool == "create_image":
            prompt = str(args.get("prompt", "")).strip()
            if not prompt:
                raise RuntimeError("prompt fehlt.")
            preset = str(args.get("preset", "foto"))
            count = max(1, min(int(args.get("count", 1)), 4))
            wh_map = {"1:1": (2048, 2048), "3:4": (1728, 2304), "4:3": (2304, 1728), "16:9": (2688, 1536), "9:16": (1536, 2688)}
            w, h = wh_map.get(str(args.get("aspect", "1:1")), (2048, 2048))
            steps = 2 if preset == "entwurf" else 6
            worker_args = ["--width", str(w), "--height", str(h), "--steps", str(steps), "--cfg-scale", "1", "--rng", "cpu"]
            if preset == "entwurf":
                worker_args += ["--sampling-method", "euler", "--scheduler", "simple", "--flow-shift", "12"]
            elif preset == "portraet":
                worker_args += ["--sampling-method", "lcm", "--sigmas", "minimax-h3-image", "--extra-sample-args", "noise_scale_start=1.0,noise_scale_end=0.86,noise_clip_std=0"]
            else:
                worker_args += ["--sampling-method", "euler", "--sigmas", "minimax-h3-image"]
            refs_b64 = []
            for rp in (args.get("references") or []):
                p = safe_library_path(str(rp))
                refs_b64.append(base64.b64encode(p.read_bytes()).decode("ascii"))
            req = {"operation": "h3", "prompt": prompt, "args": worker_args, "count": count, "vaeTiling": False, "references": refs_b64, "origin": "iPhone · App"}
            saved = []
            cur = {"fh": None, "path": None, "hash": None}
            err_holder = []
            (MEDIA / "image").mkdir(parents=True, exist_ok=True)

            def on_ev(ev):
                t = ev.get("type")
                if t == "log":
                    set_progress(ev.get("line", "")[:120])
                elif t in ("status", "waiting"):
                    set_progress(ev.get("message", ""))
                elif t == "begin":
                    name = Path(ev["name"]).name
                    dst = MEDIA / "image" / name
                    cur["fh"] = open(dst, "wb")
                    cur["path"] = dst
                    cur["hash"] = hashlib.sha256()
                elif t == "data" and cur["fh"]:
                    chunk = base64.b64decode(ev["data"])
                    cur["fh"].write(chunk)
                    cur["hash"].update(chunk)
                elif t == "filedone" and cur["fh"]:
                    cur["fh"].close()
                    cur["fh"] = None
                    if cur["hash"].hexdigest() != ev.get("sha256"):
                        raise RuntimeError("Pruefsummenfehler beim Bilddownload.")
                    sidecar = cur["path"].with_suffix(".json")
                    write_json(sidecar, {"prompt": prompt, "preset": preset, "origin": "iPhone · App", "date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
                    saved.append(str(cur["path"]))
                elif t == "error":
                    err_holder.append(ev.get("message") or "Bildfehler")

            run_worker(req, on_ev, cancel_event=cancel_ev, auto_wake=True, progress=set_progress)
            if err_holder:
                raise RuntimeError(err_holder[0])
            result = {"files": saved}

        elif tool in ("llm_pi", "compare_images", "import_model", "image_to_3d", "create_music", "render_music_full", "create_video", "figure_3d", "blender_mobile"):
            # Fuer komplexe Preset-/macOS-Workflows sauber an den Mac mini delegieren, falls erreichbar
            tok = read_token()
            code, _, raw = forward_to_mac_mini("POST", "/api/run", json.dumps({"tool": tool, "args": args}).encode(), "application/json", tok)
            if code != 200:
                msg = json.loads(raw.decode() or "{}").get("error", f"Mac mini HTTP {code}")
                raise RuntimeError(msg)
            remote_id = json.loads(raw.decode())["job_id"]
            while True:
                if cancel_ev.is_set():
                    try:
                        forward_to_mac_mini("POST", f"/api/job/{remote_id}/cancel", b"", "application/json", tok)
                    except Exception:
                        pass
                    raise RuntimeError("Abgebrochen.")
                c2, _, r2 = forward_to_mac_mini("GET", f"/api/job/{remote_id}", None, None, tok)
                st = json.loads(r2.decode())
                with JOBS_LOCK:
                    job["progress"] = st.get("progress") or ""
                    job["partial"] = st.get("partial") or ""
                if st.get("state") == "fertig":
                    result = st.get("result") or {}
                    break
                if st.get("state") in ("fehlgeschlagen", "abgebrochen"):
                    raise RuntimeError(st.get("error") or "Fehlgeschlagen.")
                time.sleep(1.5)
        else:
            raise RuntimeError(f"Unbekanntes Werkzeug: {tool}")

        with JOBS_LOCK:
            job["result"] = result
            job["state"] = "fertig"
    except Exception as exc:
        with JOBS_LOCK:
            job["error"] = str(exc)
            job["state"] = "fehlgeschlagen"


class GatewayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, status: int, body: bytes, ctype: str = "application/json", extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, obj, status: int = 200):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _auth_ok(self, query: dict[str, list[str]]) -> bool:
        if not client_allowed(self.client_address[0]):
            return False
        expected = read_token()
        auth = self.headers.get("Authorization", "")
        given = auth[7:].strip() if auth.startswith("Bearer ") else (query.get("token", [""])[0])
        return hmac.compare_digest(given, expected)

    def _handle(self, method: str):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        if not self._auth_ok(query):
            self._json({"error": "Falscher oder fehlender Schluessel."}, 401)
            return
        parts = [p for p in parsed.path.split("/") if p]
        length = int(self.headers.get("Content-Length") or "0")
        body = self.rfile.read(length) if length > 0 else b""
        try:
            if method == "GET" and parts == ["api", "ping"]:
                self._json({"ok": True, "mac": "base (Zentrale)", "version": "1.2-base"})
            elif method == "GET" and parts == ["api", "status"]:
                machine = fetch_machine()
                conf = cfg()
                st = read_json(STATE_DIR / "bigki-power.json", {})
                if machine is None:
                    self._json({
                        "reachable": False,
                        "summary": "schlaeft (Auto-Wake aktiv)",
                        "lock": "sleep",
                        "cards": [],
                        "queue": [],
                        "blender_sessions": [],
                        "power": {"auto_sleep": conf.get("AUTO_SLEEP", "1") == "1", "idle_minutes": int(conf.get("BIGKI_IDLE_MINUTES", "25")), "last_sleep": st.get("last_sleep")},
                    })
                else:
                    busy, reason = is_bigki_busy(machine)
                    self._json({
                        "reachable": True,
                        "summary": "frei" if not busy else reason,
                        "lock": machine.get("lock", "unknown"),
                        "cards": machine.get("cards", []),
                        "queue": machine.get("queue", []),
                        "blender_sessions": machine.get("sessions", []),
                        "cpu": machine.get("cpu"),
                        "power": {"auto_sleep": conf.get("AUTO_SLEEP", "1") == "1", "idle_minutes": int(conf.get("BIGKI_IDLE_MINUTES", "25")), "free_since": st.get("free_since")},
                    })
            elif method == "POST" and parts == ["api", "wake"]:
                conf = cfg()
                send_wol(conf.get("BIGKI_MAC", ""), conf.get("BIGKI_BROADCAST", ""))
                update_power_state(last_wake=time.time(), last_activity=time.time(), free_since=None)
                self._json({"ok": True, "message": "Magic Packet an bigki gesendet."})
            elif method == "POST" and parts == ["api", "sleep"]:
                machine = fetch_machine()
                if machine is not None:
                    busy, reason = is_bigki_busy(machine)
                    if busy:
                        self._json({"ok": False, "error": f"bigki wird noch genutzt: {reason}"}, 409)
                        return
                msg = sleep_bigki_cmd()
                self._json({"ok": True, "message": msg})
            elif method == "GET" and parts == ["api", "presets"]:
                self._json(read_json(GW_DIR / "presets.json", {"image": [], "music": [], "video": []}))
            elif method == "GET" and parts == ["api", "library"]:
                kind = query.get("kind", [None])[0]
                search = query.get("search", [""])[0]
                limit = int(query.get("limit", ["60"])[0])
                self._json({"items": library_items(kind, search, limit)})
            elif method == "GET" and parts == ["api", "chats"]:
                rows = []
                if CHATS.is_dir():
                    for d in CHATS.iterdir():
                        cj = d / "chat.json"
                        if not cj.is_file():
                            continue
                        data = read_json(cj, None)
                        if not data:
                            continue
                        first_user = next((m.get("text", "") for m in data.get("messages", []) if m.get("role") == "user"), "Chat")
                        rows.append((data.get("savedAt", 0), {
                            "id": data.get("id", d.name),
                            "title": first_user[:60],
                            "photoCraft": bool(data.get("photoCraftEnabled")),
                        }))
                rows.sort(key=lambda x: x[0], reverse=True)
                self._json({"chats": [r for _, r in rows[:100]]})
            elif method == "GET" and len(parts) == 3 and parts[:2] == ["api", "chats"]:
                cid = parts[2]
                cj = CHATS / cid / "chat.json"
                if not cj.is_file():
                    self._json({"error": "Chat nicht gefunden."}, 404)
                    return
                data = read_json(cj, {})
                msgs = []
                for m in data.get("messages", []):
                    row = {"role": m.get("role", "user"), "text": m.get("text", "")}
                    if m.get("reasoning"):
                        row["reasoning"] = m["reasoning"]
                    if m.get("info"):
                        row["info"] = m["info"]
                    msgs.append(row)
                self._json({"messages": msgs})
            elif method == "POST" and parts == ["api", "chats"]:
                payload = json.loads(body.decode("utf-8"))
                rows = payload.get("messages") or []
                if not (1 <= len(rows) <= 500):
                    raise ValueError("Ungueltiger Chat.")
                cid = str(uuid.uuid4()).upper()
                snap = str(uuid.uuid4()).upper()
                cdir = CHATS / cid
                (cdir / snap).mkdir(parents=True, exist_ok=True)
                # Apple ReferenceDate (seconds since 2001-01-01) fuer volle Swift-Codable-Kompatibilitaet
                apple_ts = time.time() - 978307200.0
                record = {
                    "id": cid,
                    "savedAt": apple_ts,
                    "messages": [{"id": str(uuid.uuid4()).upper(), "role": r.get("role", "user"), "text": r.get("text", ""),
                                  **({"reasoning": r["reasoning"]} if r.get("reasoning") else {}),
                                  **({"info": r["info"]} if r.get("info") else {})} for r in rows],
                    "photoCraftEnabled": False,
                    "photoCraftEffort": "medium",
                    "snapshot": snap,
                }
                write_json(cdir / "chat.json", record)
                self._json({"id": cid})
            elif method == "POST" and parts == ["api", "upload"]:
                if not body or len(body) > 25 * 1024 * 1024:
                    raise ValueError("Kein Bild oder groesser als 25 MB.")
                UPLOADS.mkdir(parents=True, exist_ok=True)
                img = Image.open(io.BytesIO(body))
                dst = UPLOADS / f"iphone-{uuid.uuid4().hex[:8]}.png"
                img.save(dst, format="PNG")
                self._json({"path": str(dst)})
            elif method == "POST" and parts == ["api", "dictation"]:
                code, ctype, raw = forward_to_mac_mini("POST", "/api/dictation", body, self.headers.get("Content-Type"), read_token())
                self._send(code, raw, ctype)
            elif method == "POST" and parts == ["api", "run"]:
                payload = json.loads(body.decode("utf-8"))
                tool = str(payload.get("tool", ""))
                args = payload.get("args") or {}
                jid = uuid.uuid4().hex[:8]
                job = {"id": jid, "tool": tool, "started": time.time(), "state": "läuft", "progress": "", "partial": "",
                       "result": None, "error": None, "cancel": threading.Event()}
                with JOBS_LOCK:
                    cutoff = time.time() - 6 * 3600
                    for old in [k for k, v in JOBS.items() if v["started"] < cutoff]:
                        JOBS.pop(old, None)
                    JOBS[jid] = job
                threading.Thread(target=execute_job, args=(job, tool, args), daemon=True).start()
                self._json({"job_id": jid})
            elif method == "GET" and len(parts) == 3 and parts[:2] == ["api", "job"]:
                with JOBS_LOCK:
                    job = JOBS.get(parts[2])
                    if not job:
                        self._json({"error": "Unbekannter Auftrag."}, 404)
                        return
                    snap = {
                        "id": job["id"], "tool": job["tool"], "state": job["state"],
                        "progress": job["progress"], "partial": job["partial"],
                        "seconds": int(time.time() - job["started"]),
                        "result": job["result"], "error": job["error"],
                    }
                self._json(snap)
            elif method == "POST" and len(parts) == 4 and parts[:2] == ["api", "job"] and parts[3] == "cancel":
                with JOBS_LOCK:
                    job = JOBS.get(parts[2])
                    if job:
                        job["cancel"].set()
                self._json({"ok": job is not None})
            elif method == "GET" and parts == ["api", "file"]:
                p = safe_library_path(query.get("path", [""])[0])
                size = p.stat().st_size
                ctype = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
                rng = self.headers.get("Range", "")
                if rng.startswith("bytes="):
                    lo_s, _, hi_s = rng[6:].partition("-")
                    lo = int(lo_s) if lo_s else 0
                    hi = min(int(hi_s) if hi_s else size - 1, size - 1)
                    if lo < 0 or lo >= size or hi < lo:
                        self._send(416, b"", extra={"Content-Range": f"bytes */{size}"})
                        return
                    with open(p, "rb") as fh:
                        fh.seek(lo)
                        chunk = fh.read(hi - lo + 1)
                    self._send(206, chunk, ctype, {"Accept-Ranges": "bytes", "Content-Range": f"bytes {lo}-{hi}/{size}"})
                else:
                    self._send(200, p.read_bytes(), ctype, {"Accept-Ranges": "bytes"})
            elif method == "GET" and parts == ["api", "thumb"]:
                p = safe_library_path(query.get("path", [""])[0])
                size = max(64, min(int(float(query.get("size", ["400"])[0])), 1600))
                THUMB_CACHE.mkdir(parents=True, exist_ok=True)
                key = hashlib.sha256(f"{p}:{p.stat().st_mtime}:{size}".encode()).hexdigest()[:24]
                cached = THUMB_CACHE / f"{key}.jpg"
                if not cached.is_file():
                    with Image.open(p) as im:
                        im = im.convert("RGB")
                        im.thumbnail((size, size))
                        im.save(cached, format="JPEG", quality=80)
                self._send(200, cached.read_bytes(), "image/jpeg", {"Cache-Control": "max-age=86400"})
            else:
                self._json({"error": "Unbekannter Pfad."}, 404)
        except Exception as exc:
            self._json({"error": str(exc)}, 400)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def main() -> None:
    for d in (MEDIA, CHATS, UPLOADS, STATE_DIR, GW_DIR):
        d.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=idle_guard_loop, daemon=True).start()
    server = ThreadingHTTPServer((BIND, PORT), GatewayHandler)
    print(f"StudioPortal-Zentrale Gateway aktiv auf {BIND}:{PORT} (Tailscale-only)", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
