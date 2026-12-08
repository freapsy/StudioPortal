#!/usr/bin/env python3
"""StudioPortal Zentrale (base): Sync-Hub + Bigki Power/Wake/Sleep CLI.

Wird auf base unter /srv/studioportal/base-hub.py installiert und als
~/.local/bin/studioportal verlinkt, sodass Macs das bestehende Sync-Protokoll
(sync-info, sync-prepare, sync-delete, sync-mark) plus bigki-wake/bigki-sleep/
bigki-power-status/bigki-activity direkt nutzen koennen.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(os.environ.get("STUDIOPORTAL_ROOT", "/srv/studioportal"))
MEDIA = ROOT / "media"
CHATS = ROOT / "chats"
TRASH = ROOT / "trash"
SYNC_DIR = ROOT / "sync"
STATE_DIR = ROOT / "state"
CONFIG_ENV = ROOT / "config.env"
SCRIPTS_DIR = Path(os.environ.get("STUDIOPORTAL_SCRIPTS", "/srv/scripts"))
SSH_DIR = Path(os.environ.get("STUDIOPORTAL_SSH_DIR", str(Path.home() / ".ssh")))

FOLDERS = {
    "image": MEDIA / "image",
    "music": MEDIA / "music",
    "speech": MEDIA / "speech",
    "video": MEDIA / "video",
    "model": MEDIA / "model",
    "chats": CHATS,
}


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
    data = {}
    data.update(load_env(SCRIPTS_DIR / "bigki.env"))
    data.update(load_env(CONFIG_ENV))
    return data


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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


def tcp_open(host: str, port: int = 22, timeout: float = 2.0) -> bool:
    if not host:
        return False
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def query_bigki_machine(timeout: float = 15.0) -> dict | None:
    conf = cfg()
    host = conf.get("BIGKI_HOST", "")
    user = conf.get("BIGKI_USER", "bigki")
    key = SSH_DIR / "studioportal_bigki_ed25519"
    kh = SSH_DIR / "studioportal_bigki_known_hosts"
    if not host or not key.is_file() or not tcp_open(host, 22, timeout=2.0):
        return None
    cmd = [
        "ssh", "-T", "-i", str(key),
        "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
        "-o", "ConnectTimeout=6",
        "-o", f"UserKnownHostsFile={kh}" if kh.is_file() else "StrictHostKeyChecking=accept-new",
        f"{user}@{host}", "studioportal",
    ]
    if kh.is_file():
        cmd[cmd.index(f"{user}@{host}"):cmd.index(f"{user}@{host}")] = ["-o", "StrictHostKeyChecking=yes"]
    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps({"operation": "machine", "origin": "base · Guard"}) + "\n",
            capture_output=True, text=True, timeout=timeout,
        )
    except Exception:
        return None
    for line in proc.stdout.splitlines():
        try:
            ev = json.loads(line)
            if ev.get("type") == "machine":
                return ev
        except Exception:
            continue
    return None


def is_bigki_busy(machine: dict | None) -> tuple[bool, str]:
    if machine is None:
        return True, "Status unbekannt"
    if machine.get("lock") not in (None, "free", "unknown"):
        return True, f"GPU-Sperre aktiv ({machine.get('lock')})"
    if machine.get("queue"):
        return True, f"{len(machine['queue'])} Auftrag/Auftraege in Warteschlange"
    if machine.get("sessions"):
        return True, f"{len(machine['sessions'])} offene Blender-Sitzung(en)"
    for card in machine.get("cards") or []:
        if card.get("job"):
            return True, f"Karte {card.get('index')} rechnet ({card.get('job')})"
        if card.get("foreign"):
            who = ", ".join(card.get("foreign_by") or ["fremder Prozess"])
            return True, f"Karte {card.get('index')} belegt ({who})"
        if (card.get("busy_percent") or 0) > 15:
            return True, f"Karte {card.get('index')} Last {card.get('busy_percent')} %"
        if (card.get("vram_gb") or 0) > 1.0:
            return True, f"Karte {card.get('index')} VRAM {card.get('vram_gb')} GB belegt"
    return False, "frei"


def update_power_state(**updates) -> dict:
    path = STATE_DIR / "bigki-power.json"
    st = read_json(path, {})
    st.update(updates)
    write_json(path, st)
    return st


def cmd_sync_info() -> dict:
    for folder in FOLDERS.values():
        folder.mkdir(parents=True, exist_ok=True)
    deleted = read_json(SYNC_DIR / "geloescht.json", [])
    return {
        "enabled": True,
        "machine": "base (Zentrale)",
        "storiMissing": False,
        "folders": {k: str(v) for k, v in FOLDERS.items()},
        "deleted": deleted,
    }


def cmd_sync_prepare(kind: str) -> dict:
    if kind not in FOLDERS:
        raise ValueError(f"Unbekannter Bereich: {kind}")
    folder = FOLDERS[kind]
    folder.mkdir(parents=True, exist_ok=True)
    return {"folder": str(folder)}


def cmd_sync_delete(raw: str) -> dict:
    records = json.loads(raw or "[]")
    ledger_path = SYNC_DIR / "geloescht.json"
    existing = read_json(ledger_path, [])
    known = {f"{r.get('kind')}/{r.get('path')}" for r in existing}
    trashed = 0
    for rec in records:
        kind = rec.get("kind", "")
        rel = rec.get("path", "")
        if kind not in FOLDERS or not rel or ".." in rel or rel.startswith("/"):
            continue
        target = (FOLDERS[kind] / rel).resolve()
        root_resolved = FOLDERS[kind].resolve()
        if not str(target).startswith(str(root_resolved) + "/"):
            continue
        if target.exists():
            dest = TRASH / kind / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                dest = dest.with_name(f"{dest.name}.{int(time.time())}")
            shutil.move(str(target), str(dest))
            trashed += 1
        key = f"{kind}/{rel}"
        if key not in known:
            existing.append({"kind": kind, "path": rel, "date": rec.get("date") or now_iso()})
            known.add(key)
    if len(existing) > 5000:
        existing = existing[-5000:]
    write_json(ledger_path, existing)
    return {"trashed": trashed}


def cmd_sync_mark(raw: str) -> dict:
    try:
        mark = json.loads(raw or "{}")
    except Exception:
        mark = {"from": "Mac", "date": now_iso()}
    write_json(SYNC_DIR / "letzter-sync.json", mark)
    return {"ok": True}


def cmd_bigki_wake() -> dict:
    conf = cfg()
    host = conf.get("BIGKI_HOST", "")
    already = tcp_open(host, 22, timeout=1.5)
    ts = time.time()
    update_power_state(last_wake=ts, last_activity=ts, free_since=None)
    if already:
        return {"ok": True, "already_awake": True, "host": host}
    wake_script = SCRIPTS_DIR / "bigki-wake.sh"
    res = subprocess.run([str(wake_script)], capture_output=True, text=True, timeout=15)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip() or "Wake-on-LAN fehlgeschlagen")
    return {"ok": True, "already_awake": False, "message": res.stdout.strip(), "host": host}


def cmd_bigki_sleep(force: bool = False) -> dict:
    conf = cfg()
    host = conf.get("BIGKI_HOST", "")
    if not tcp_open(host, 22, timeout=1.5):
        update_power_state(free_since=None)
        return {"ok": True, "already_asleep": True}
    if not force:
        machine = query_bigki_machine(timeout=12.0)
        busy, reason = is_bigki_busy(machine)
        if busy:
            return {"ok": False, "busy": True, "error": f"bigki wird noch genutzt: {reason}"}
    sleep_script = SCRIPTS_DIR / "bigki-sleep.sh"
    res = subprocess.run([str(sleep_script)], capture_output=True, text=True, timeout=20)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip() or "Shutdown fehlgeschlagen")
    update_power_state(last_sleep=time.time(), free_since=None)
    return {"ok": True, "slept": True, "message": res.stdout.strip()}


def cmd_bigki_power_status() -> dict:
    conf = cfg()
    host = conf.get("BIGKI_HOST", "")
    st = read_json(STATE_DIR / "bigki-power.json", {})
    reachable = tcp_open(host, 22, timeout=1.5)
    return {
        "ok": True,
        "bigki_reachable": reachable,
        "auto_sleep": conf.get("AUTO_SLEEP", "1") == "1",
        "idle_minutes": int(conf.get("BIGKI_IDLE_MINUTES", "25")),
        "free_since": st.get("free_since"),
        "last_wake": st.get("last_wake"),
        "last_sleep": st.get("last_sleep"),
        "last_activity": st.get("last_activity"),
    }


def main() -> int:
    if len(sys.argv) < 2:
        print(json.dumps({"error": "Befehl fehlt"}))
        return 1
    cmd = sys.argv[1]
    try:
        if cmd == "sync-info":
            out = cmd_sync_info()
        elif cmd == "sync-prepare":
            out = cmd_sync_prepare(sys.argv[2] if len(sys.argv) > 2 else "")
        elif cmd == "sync-delete":
            out = cmd_sync_delete(sys.stdin.read())
        elif cmd == "sync-mark":
            out = cmd_sync_mark(sys.stdin.read())
        elif cmd == "bigki-wake":
            out = cmd_bigki_wake()
        elif cmd == "bigki-sleep":
            out = cmd_bigki_sleep(force="--force" in sys.argv[2:])
        elif cmd == "bigki-power-status":
            out = cmd_bigki_power_status()
        elif cmd == "bigki-activity":
            update_power_state(last_activity=time.time(), free_since=None)
            out = {"ok": True}
        else:
            print(json.dumps({"error": f"Unbekannter Befehl: {cmd}"}))
            return 1
        print(json.dumps(out, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
