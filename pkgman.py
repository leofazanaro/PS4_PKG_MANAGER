#!/usr/bin/env python3
"""PKG Manager: interface web para organizar pacotes .pkg de PS4 entre uma pasta do
computador e um HD externo, e acompanhar o que já está instalado no console
(via FTP do GoldHEN). Só usa a biblioteca padrão do Python 3.8+.
Funciona em Linux, Windows e macOS.

Uso: python3 pkgman.py [--open] [--port 8800] [--password SENHA]
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures
import ftplib
import hmac
import io
import ipaddress
import json
import os
import platform
import plistlib
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import qr

__version__ = "1.0.0"

SYSTEM = platform.system()  # "Linux", "Windows" ou "Darwin"
STATIC = Path(__file__).parent / "static"
CHUNK = 8 * 1024 * 1024
ROOTS: list[str] = []
SERVER = {"password": None, "host": "0.0.0.0", "port": 8800}


def default_data_dir() -> Path:
    if SYSTEM == "Windows":
        return Path(os.environ.get("APPDATA") or Path.home()) / "pkgman"
    if SYSTEM == "Darwin":
        return Path.home() / "Library/Application Support/pkgman"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "pkgman"


DATA_DIR = default_data_dir()


def run(cmd, **kw):
    """subprocess.run que não abre janela de console no Windows."""
    if SYSTEM == "Windows":
        kw.setdefault("creationflags", 0x08000000)  # CREATE_NO_WINDOW
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


# ---------- caminhos ----------

class BadPath(Exception):
    pass


def _inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(path), os.path.normcase(root)]) == os.path.normcase(root)
    except ValueError:  # discos diferentes no Windows
        return False


def safe_dir(path: str) -> str:
    """Resolve um diretório e garante que está dentro de uma das pastas permitidas."""
    real = os.path.realpath(path or "")
    if not any(_inside(real, r) for r in ROOTS):
        raise BadPath(f"fora das pastas permitidas: {real}")
    if not os.path.isdir(real):
        raise BadPath(f"pasta não encontrada: {real}")
    return real


def safe_name(name: str) -> str:
    if not name or "/" in name or "\\" in name or name in (".", "..") or (SYSTEM == "Windows" and ":" in name):
        raise BadPath(f"nome inválido: {name!r}")
    return name


def parent_of(d: str):
    """Pasta acima, ou None quando d já é uma das pastas permitidas."""
    if any(os.path.normcase(d) == os.path.normcase(r) for r in ROOTS):
        return None
    up = os.path.dirname(d)
    return up if up != d and any(_inside(up, r) for r in ROOTS) else None


# ---------- leitura do cabeçalho .pkg ----------

PKG_MAGIC = b"\x7fCNT"
SFO_ENTRY_ID = 0x1000
ICON_ENTRY_ID = 0x1200  # icon0.png, a capa do jogo
_pkg_cache: dict = {}


def parse_sfo(data: bytes) -> dict:
    if data[:4] != b"\x00PSF":
        return {}
    key_start, data_start, count = struct.unpack_from("<III", data, 8)
    out = {}
    for i in range(count):
        key_off, fmt, length, _max, data_off = struct.unpack_from("<HHIII", data, 20 + i * 16)
        k_end = data.index(b"\x00", key_start + key_off)
        key = data[key_start + key_off:k_end].decode("utf-8", "replace")
        raw = data[data_start + data_off:data_start + data_off + length]
        if fmt == 0x0404:
            out[key] = struct.unpack("<I", raw[:4])[0]
        else:
            out[key] = raw.rstrip(b"\x00").decode("utf-8", "replace")
    return out


def pkg_info(path: str, st: os.stat_result):
    key = (path, st.st_size, st.st_mtime)
    if key in _pkg_cache:
        return _pkg_cache[key]
    info = None
    try:
        with open(path, "rb") as f:
            head = f.read(0x80)
            if head[:4] == PKG_MAGIC:
                entry_count = struct.unpack_from(">I", head, 0x10)[0]
                table_off = struct.unpack_from(">I", head, 0x18)[0]
                content_id = head[0x40:0x64].decode("ascii", "replace").rstrip("\x00")
                content_type = struct.unpack_from(">I", head, 0x74)[0]
                flags = struct.unpack_from(">I", head, 0x78)[0]
                info = {"content_id": content_id, "title_id": content_id[7:16] if len(content_id) >= 16 else ""}
                if content_type == 0x1B:
                    info["kind"] = "dlc"
                elif flags & 0x40000000 or flags & 0x00100000:
                    info["kind"] = "update"
                else:
                    info["kind"] = "game"
                # procura param.sfo (título e versão) e icon0.png na tabela de entradas
                f.seek(table_off)
                table = f.read(min(entry_count, 4096) * 32)
                entries = [struct.unpack_from(">IIIIII", table, i * 32) for i in range(len(table) // 32)]
                for eid, _fn, _f1, _f2, off, size in entries:
                    if eid == ICON_ENTRY_ID and 0 < size < 8 * 1024 * 1024:
                        info["icon"] = (off, size)
                for eid, _fn, _f1, _f2, off, size in entries:
                    if eid == SFO_ENTRY_ID and 0 < size < 1024 * 1024:
                        f.seek(off)
                        sfo = parse_sfo(f.read(size))
                        info["title"] = sfo.get("TITLE", "")
                        info["version"] = sfo.get("APP_VER") or sfo.get("VERSION", "")
                        cat = sfo.get("CATEGORY", "")
                        if cat == "gp":
                            info["kind"] = "update"
                        elif cat == "ac":
                            info["kind"] = "dlc"
                        elif cat.startswith("gd"):
                            info["kind"] = "game"
                        break
    except (OSError, struct.error, ValueError):
        info = None
    _pkg_cache[key] = info
    return info


def pkg_icon(path, name):
    p = os.path.join(safe_dir(path), safe_name(name))
    info = pkg_info(p, os.stat(p))
    if not info or "icon" not in info:
        raise BadPath("pkg sem capa")
    off, size = info["icon"]
    with open(p, "rb") as f:
        f.seek(off)
        data = f.read(size)
    if data[:4] != b"\x89PNG":
        raise BadPath("capa ilegível (pkg criptografado?)")
    return data


# ---------- fila de cópias ----------

class Jobs:
    def __init__(self):
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.items: list = []
        threading.Thread(target=self._worker, daemon=True).start()

    def add(self, op, src_dir, dst_dir, names):
        with self.lock:
            for name in names:
                src = os.path.join(src_dir, name)
                if not os.path.isfile(src):
                    continue
                self.items.append({
                    "id": uuid.uuid4().hex[:8], "op": op, "name": name,
                    "src": src, "dst": os.path.join(dst_dir, name),
                    "size": os.path.getsize(src), "done": 0, "speed": 0,
                    "status": "queued", "error": "", "cancel": False,
                })
            self.cond.notify()

    def snapshot(self):
        with self.lock:
            return [{k: v for k, v in j.items() if k != "cancel"} for j in self.items]

    def busy(self):
        return any(j["status"] in ("queued", "running") for j in self.snapshot())

    def cancel(self, job_id):
        with self.lock:
            for j in self.items:
                if j["id"] == job_id and j["status"] in ("queued", "running"):
                    j["cancel"] = True
                    if j["status"] == "queued":
                        j["status"] = "canceled"

    def clear_finished(self):
        with self.lock:
            self.items = [j for j in self.items if j["status"] in ("queued", "running")]

    def _next(self):
        with self.lock:
            while True:
                for j in self.items:
                    if j["status"] == "queued":
                        j["status"] = "running"
                        return j
                self.cond.wait()

    def _worker(self):
        while True:
            job = self._next()
            try:
                self._run(job)
            except Exception as e:  # noqa: BLE001 - reporta qualquer falha na interface
                job["status"], job["error"] = "error", str(e)

    def _run(self, job):
        try:
            self._copy(job)
        except Exception:
            try:
                os.remove(job["dst"] + ".part")
            except OSError:
                pass
            raise

    def _copy(self, job):
        src, dst, size = job["src"], job["dst"], job["size"]
        if os.path.isfile(dst) and os.path.getsize(dst) == size:
            job["done"] = size
            job["status"] = "skipped"
        else:
            part = dst + ".part"
            start = last_t = time.monotonic()
            last_done = 0
            with open(src, "rb") as fi, open(part, "wb") as fo:
                while True:
                    chunk = fi.read(CHUNK)
                    if not chunk or job["cancel"]:
                        break
                    fo.write(chunk)
                    job["done"] += len(chunk)
                    now = time.monotonic()
                    if now - last_t >= 1:
                        job["speed"] = (job["done"] - last_done) / (now - last_t)
                        last_t, last_done = now, job["done"]
                if not job["cancel"]:
                    fo.flush()
                    os.fsync(fo.fileno())
            if job["cancel"]:
                os.remove(part)
                job["status"] = "canceled"
                return
            if os.path.getsize(part) != size:
                os.remove(part)
                raise OSError("tamanho final não confere")
            os.replace(part, dst)
            job["speed"] = size / max(time.monotonic() - start, 0.001)
            job["status"] = "done"
        if job["op"] == "move":
            os.remove(src)


JOBS = Jobs()


# ---------- arquivos ----------

HIDDEN = {"$RECYCLE.BIN", "System Volume Information", "lost+found", "Thumbs.db", "desktop.ini"}


def list_dir(path):
    d = safe_dir(path)
    files, dirs = [], []
    with os.scandir(d) as it:
        for e in it:
            # .part e .renaming são arquivos temporários de cópia e renomeação em andamento
            if e.name.startswith(".") or e.name in HIDDEN or e.name.endswith((".part", ".renaming")):
                continue
            try:
                st = e.stat()
                is_dir = e.is_dir()
            except OSError:
                continue
            if is_dir:
                dirs.append({"name": e.name, "path": e.path})
            elif e.is_file():
                item = {"name": e.name, "size": st.st_size, "mtime": st.st_mtime}
                if e.name.lower().endswith(".pkg"):
                    info = pkg_info(e.path, st)
                    item["pkg"] = info and {**{k: v for k, v in info.items() if k != "icon"}, "has_icon": "icon" in info}
                files.append(item)
    du = shutil.disk_usage(d)
    drive = drive_for(d)
    return {
        "path": d, "name": os.path.basename(d.rstrip("\\/")) or d, "parent": parent_of(d),
        "dirs": sorted(dirs, key=lambda x: x["name"].lower()),
        "files": sorted(files, key=lambda f: f["name"].lower()),
        "disk": {"total": du.total, "used": du.used, "free": du.free},
        "removable": drive is not None, "drive": drive,
    }


def browse(path):
    if not path:
        return {"path": "", "parent": None, "dirs": [{"name": r, "path": r} for r in ROOTS]}
    d = safe_dir(path)
    with os.scandir(d) as it:
        dirs = sorted(({"name": e.name, "path": e.path} for e in it
                       if not e.name.startswith(".") and e.name not in HIDDEN and e.is_dir()),
                      key=lambda x: x["name"].lower())
    return {"path": d, "parent": parent_of(d) or "", "dirs": dirs}


def delete(path, names):
    d = safe_dir(path)
    for n in names:
        p = os.path.join(d, safe_name(n))
        if os.path.isfile(p):
            os.remove(p)


def rename(path, renames):
    """Renomeia vários arquivos de uma pasta. Feito em duas etapas (nome temporário) para
    permitir trocas de número entre arquivos sem sobrescrever nada."""
    d = safe_dir(path)
    busy = {j["dst"] for j in JOBS.snapshot() if j["status"] in ("queued", "running")}
    pairs = []
    for old, new in renames:
        src, dst = os.path.join(d, safe_name(old)), os.path.join(d, safe_name(new))
        if old == new:
            continue
        if src in busy or dst in busy:
            raise BadPath(f"arquivo em cópia: {old}")
        if not os.path.isfile(src):
            raise BadPath(f"arquivo não existe: {old}")
        pairs.append((src, dst))
    sources = {os.path.normcase(s) for s, _ in pairs}
    for _, dst in pairs:
        if os.path.exists(dst) and os.path.normcase(dst) not in sources:
            raise BadPath(f"já existe: {os.path.basename(dst)}")
    tmp = [(s, s + ".renaming", t) for s, t in pairs]
    for s, m, _ in tmp:
        os.rename(s, m)
    for _, m, t in tmp:
        os.rename(m, t)
    return {"renamed": len(pairs)}


# ---------- discos externos (por sistema) ----------

def list_drives():
    """Discos externos/removíveis com sistema de arquivos: device, label, fstype, size, model, mountpoint."""
    try:
        if SYSTEM == "Windows":
            return _drives_windows()
        if SYSTEM == "Darwin":
            return _drives_macos()
        return _drives_linux()
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def _drives_linux():
    out = run(["lsblk", "-J", "-b", "-o", "NAME,PATH,SIZE,TYPE,TRAN,HOTPLUG,FSTYPE,LABEL,MOUNTPOINTS,MODEL"], check=True).stdout
    drives = []
    for disk in json.loads(out)["blockdevices"]:
        if disk["type"] != "disk" or not (disk.get("tran") == "usb" or disk.get("hotplug")):
            continue
        for part in disk.get("children") or [disk]:
            if not part.get("fstype"):
                continue
            mounts = [m for m in (part.get("mountpoints") or []) if m]
            drives.append({
                "device": part["path"], "label": part.get("label") or "", "fstype": part["fstype"],
                "size": int(part["size"]), "model": (disk.get("model") or "").strip(),
                # prefere o ponto de montagem que a interface pode acessar
                "mountpoint": next((m for m in mounts if any(_inside(m, r) for r in ROOTS)), mounts[0] if mounts else ""),
            })
    return drives


def _drives_windows():
    import ctypes
    k32 = ctypes.windll.kernel32
    system_drive = (os.environ.get("SystemDrive") or "C:").upper()
    mask, drives = k32.GetLogicalDrives(), []
    for i in range(26):
        if not mask & (1 << i):
            continue
        letter = f"{chr(65 + i)}:"
        root = letter + "\\"
        kind = k32.GetDriveTypeW(root)  # 2 = removível, 3 = fixo (HD USB costuma aparecer como fixo)
        if letter == system_drive or kind not in (2, 3):
            continue
        label, fs = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
        if not k32.GetVolumeInformationW(root, label, 261, None, None, None, fs, 261):
            continue
        try:
            size = shutil.disk_usage(root).total
        except OSError:
            continue
        drives.append({"device": letter, "label": label.value, "fstype": fs.value, "size": size,
                       "model": "removível" if kind == 2 else "", "mountpoint": root})
    return drives


def _drives_macos():
    drives = []
    for name in sorted(os.listdir("/Volumes")):
        mp = os.path.join("/Volumes", name)
        if os.path.realpath(mp) == "/":
            continue  # disco do sistema
        r = run(["diskutil", "info", "-plist", mp])
        if r.returncode:
            continue
        info = plistlib.loads(r.stdout.encode())
        if info.get("Internal") and not info.get("Ejectable") and not info.get("RemovableMedia"):
            continue
        drives.append({"device": info.get("DeviceNode", mp), "label": info.get("VolumeName") or name,
                       "fstype": info.get("FilesystemName") or info.get("FilesystemType", ""),
                       "size": int(info.get("TotalSize") or info.get("Size") or 0),
                       "model": info.get("MediaName", ""), "mountpoint": mp})
    return drives


def drive_for(path):
    """Disco externo onde a pasta está, ou None."""
    for d in list_drives():
        if d["mountpoint"] and _inside(path, d["mountpoint"]):
            return {k: d[k] for k in ("device", "label", "model", "fstype", "mountpoint")}
    return None


def mount(device):
    drive = next((d for d in list_drives() if d["device"] == device), None)
    if not drive:
        raise BadPath(f"disco não encontrado: {device}")
    if drive["mountpoint"]:
        return drive
    if SYSTEM != "Linux":
        raise BadPath("neste sistema o disco é montado pelo próprio sistema operacional")
    try:
        r = run(["udisksctl", "mount", "--no-user-interaction", "-b", device])
    except FileNotFoundError:
        raise OSError("udisksctl não encontrado (instale o pacote udisks2)") from None
    if r.returncode:
        raise OSError(r.stderr.strip() or "falha ao montar")
    return next(d for d in list_drives() if d["device"] == device)


def eject(path):
    d = safe_dir(path)
    drive = drive_for(d)
    if drive is None:
        raise BadPath("esta pasta não está num disco externo")
    if JOBS.busy():
        raise BadPath("há cópias em andamento")
    dev, mp = drive["device"], drive["mountpoint"]
    if SYSTEM == "Windows":
        ps = f"(New-Object -ComObject Shell.Application).Namespace(17).ParseName('{dev}').InvokeVerb('Eject')"
        r = run(["powershell", "-NoProfile", "-Command", ps])
    elif SYSTEM == "Darwin":
        r = run(["diskutil", "eject", mp])
    else:
        run(["sync"])
        r = run(["udisksctl", "unmount", "--no-user-interaction", "-b", dev])
        if not r.returncode:
            # desliga o disco para ele poder ser tirado e a montagem automática não remontá-lo
            disk = run(["lsblk", "-no", "PKNAME", dev]).stdout.strip()
            if disk:
                run(["udisksctl", "power-off", "--no-user-interaction", "-b", "/dev/" + disk])
    if r.returncode:
        raise OSError(r.stderr.strip() or "falha ao ejetar")
    return {"device": dev}


def automount_loop():
    """Linux: monta sozinho cada partição USB que aparecer desmontada (uma tentativa por vez que o disco é plugado)."""
    tried = set()
    while True:
        try:
            drives = list_drives()
            tried &= {d["device"] for d in drives}
            for d in drives:
                if not d["mountpoint"] and d["device"] not in tried:
                    tried.add(d["device"])
                    try:
                        m = mount(d["device"])
                        print(f"Disco montado: {d['device']} em {m['mountpoint']}", flush=True)
                    except (OSError, BadPath) as e:
                        print(f"Falha ao montar {d['device']}: {e}", flush=True)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        time.sleep(3)


# ---------- configurações ----------

_settings_lock = threading.Lock()


def settings_file():
    return DATA_DIR / "settings.json"


def load_settings():
    try:
        return json.loads(settings_file().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def save_settings(body):
    """Salva pasta de PKGs, disco externo e IP do PS4 escolhidos na tela de configuração."""
    with _settings_lock:
        s = load_settings()
        if "pkg_dir" in body:
            s["pkg_dir"] = safe_dir(body["pkg_dir"]) if body["pkg_dir"] else ""
        if "drive" in body:
            d = body["drive"] or None
            if d:
                d = {"label": d.get("label", ""), "path": safe_dir(d.get("path", ""))}
            s["drive"] = d
        if "ps4" in body:
            host = (body["ps4"] or "").strip()
            if host:
                ipaddress.ip_address(host)
            s["ps4"] = host
            PS4["host"] = host or None
        write_json(settings_file(), s)
    return public_settings()


def resolve_drive_path(drive):
    """Caminho atual do HD escolhido. Se ele voltou com outro ponto de montagem (ou outra letra
    no Windows), encontra pelo rótulo."""
    if not drive:
        return ""
    if drive.get("path") and os.path.isdir(drive["path"]):
        return drive["path"]
    for d in list_drives():
        if d["label"] and d["label"] == drive.get("label") and d["mountpoint"]:
            return d["mountpoint"]
    return drive.get("path", "")


def public_settings():
    s = load_settings()
    return {"pkg_dir": s.get("pkg_dir", ""), "drive": s.get("drive"),
            "drive_path": resolve_drive_path(s.get("drive")), "ps4": PS4["host"] or "",
            "configured": bool(s.get("pkg_dir"))}


# ---------- jogos instalados no PS4 ----------

PS4 = {"host": None, "port": 2121}
_installed_lock = threading.Lock()


def installed_file():
    return DATA_DIR / "installed.json"


def load_installed():
    try:
        data = json.loads(installed_file().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {"checked_at": None, "titles": {}}
    data["ps4"] = PS4["host"]
    return data


def save_installed(data):
    write_json(installed_file(), data)


def ftp_ls(ftp, path):
    try:
        return [x.rsplit("/", 1)[-1] for x in ftp.nlst(path)]
    except ftplib.error_perm:
        return []


def local_ips():
    """IPs IPv4 privados deste computador (ignora loopback, docker e VPN)."""
    ips = []
    try:
        out = run(["ip", "-4", "-o", "addr", "show"]).stdout
    except (FileNotFoundError, OSError):
        out = ""
    for line in out.splitlines():
        parts = line.split()
        iface, cidr = parts[1], parts[3]
        if iface == "lo" or iface.startswith(("docker", "br-", "veth", "tailscale", "virbr", "tun", "wg")):
            continue
        ip = ipaddress.ip_interface(cidr).ip
        if ip.is_private:
            ips.append(str(ip))
    if not ips:
        # sem o comando ip (Windows/macOS): IP da rota padrão (não envia nenhum pacote)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("10.255.255.255", 1))
                ip = s.getsockname()[0]
                if ipaddress.ip_address(ip).is_private:
                    ips.append(ip)
        except OSError:
            pass
    return list(dict.fromkeys(ips))


def ftp_banner(host, port, timeout=0.6):
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.settimeout(timeout * 2)
            return s.recv(200).decode("latin-1", "replace").strip()
    except OSError:
        return None


def discover_ps4():
    """Procura na rede local (/24 de cada IP deste computador) um FTP na porta do GoldHEN."""
    nets = dict.fromkeys(ipaddress.ip_network(f"{ip}/24", strict=False) for ip in local_ips())
    hosts = [str(h) for net in nets for h in net.hosts()]
    found = []
    with concurrent.futures.ThreadPoolExecutor(128) as ex:
        for host, banner in zip(hosts, ex.map(lambda h: ftp_banner(h, PS4["port"]), hosts)):
            if banner and banner.startswith("220"):
                found.append({"host": host, "banner": banner})
    found.sort(key=lambda f: "goldhen" not in f["banner"].lower())
    if found:
        save_settings({"ps4": found[0]["host"]})
    return {"found": found, "host": PS4["host"]}


def scan_ps4():
    """Lê pelo FTP do GoldHEN o que está instalado: /user/app (jogos), /user/patch
    (atualizações), /user/addcont (DLC) e o param.sfo de cada jogo em appmeta.
    Se o PS4 não responder no IP conhecido (ex.: o roteador trocou o IP), procura na rede."""
    if not PS4["host"] or not ftp_banner(PS4["host"], PS4["port"], timeout=2):
        if not discover_ps4()["found"]:
            raise OSError("nenhum PS4 com FTP do GoldHEN encontrado na rede")
    titles = {}
    with ftplib.FTP() as ftp:
        ftp.connect(PS4["host"], PS4["port"], timeout=10)
        ftp.login()
        patches = set(ftp_ls(ftp, "/user/patch"))
        addcont = set(ftp_ls(ftp, "/user/addcont"))
        for tid in ftp_ls(ftp, "/user/app"):
            try:
                app_size = ftp.size(f"/user/app/{tid}/app.pkg")
            except ftplib.error_perm:
                continue
            buf = io.BytesIO()
            try:
                ftp.retrbinary(f"RETR /system_data/priv/appmeta/{tid}/param.sfo", buf.write)
                sfo = parse_sfo(buf.getvalue())
            except (ftplib.error_perm, struct.error, ValueError):
                sfo = {}
            titles[tid] = {
                "title": sfo.get("TITLE", tid), "content_id": sfo.get("CONTENT_ID", ""),
                "category": sfo.get("CATEGORY", ""), "version": sfo.get("APP_VER", ""),
                "app_size": app_size, "patch": tid in patches,
                "dlc": ftp_ls(ftp, f"/user/addcont/{tid}") if tid in addcont else [],
                "source": "ps4",
            }
        # Atualizações transferidas mas ainda não aplicadas ficam na fila de instalação do sistema
        # (/user/bgft/task/N/patch.pkg). A tarefa não diz o jogo; a interface casa pelo tamanho do .pkg.
        queue = []
        for task in ftp_ls(ftp, "/user/bgft/task"):
            try:
                queue.append({"task": task, "kind": "update", "size": ftp.size(f"/user/bgft/task/{task}/patch.pkg")})
            except ftplib.error_perm:
                pass
    with _installed_lock:
        data = load_installed()
        # marcações manuais de jogos que o PS4 não listou continuam valendo
        for tid, t in data["titles"].items():
            if t.get("source") == "manual" and tid not in titles:
                titles[tid] = t
        data = {"checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "titles": titles, "queue": queue}
        save_installed(data)
    return load_installed()


# ---------- fila de instalação do PS4 ----------

_queue_lock = threading.Lock()
_task_meta: dict = {}   # tarefa -> dados fixos lidos do d0.pdb
_task_icons: dict = {}  # tarefa -> icon.png
CID_RE = re.compile(rb"[A-Z]{2}\d{4}-[A-Z]{4}\d{5}_\d\d-[A-Z0-9]{16}")
PIECES_RE = re.compile(rb'\{"numberOfSplitFiles".*?\]\}')
DEST_RE = re.compile(rb"/user/bgft/task/[0-9a-fA-F]+/(\w+)\.pkg")


def _ftp():
    ftp = ftplib.FTP()
    ftp.connect(PS4["host"], PS4["port"], timeout=10)
    ftp.login()
    return ftp


def _task_info(ftp, task):
    """Lê o d0.pdb da tarefa: Content ID, arquivo de origem, tamanho total e destino."""
    if task in _task_meta:
        return _task_meta[task]
    buf = io.BytesIO()
    try:
        ftp.retrbinary(f"RETR /user/bgft/task/{task}/d0.pdb", buf.write)
    except ftplib.error_perm:
        return None
    raw = buf.getvalue()
    cid = CID_RE.search(raw)
    pieces = PIECES_RE.search(raw)
    dest = DEST_RE.search(raw)
    if not (cid and pieces and dest):
        return None
    try:
        p = json.loads(pieces.group(0))["pieces"]
    except (ValueError, KeyError):
        return None
    name = dest.group(1).decode()
    info = {
        "task": task, "content_id": cid.group(0).decode(), "title_id": cid.group(0).decode()[7:16],
        "kind": {"app": "game", "patch": "update", "ac": "dlc"}.get(name, name),
        "total": sum(x.get("fileSize", 0) for x in p),
        "source": p[0].get("url", "").replace("\\/", "/") if p else "",
        "dest": dest.group(0).decode(),
    }
    _task_meta[task] = info
    return info


def ps4_queue():
    """Estado atual da fila de instalação do PS4 (pacotes sendo copiados ou esperando aplicar)."""
    if not PS4["host"]:
        raise BadPath("PS4 não configurado")
    installed = load_installed().get("titles", {})
    with _queue_lock, _ftp() as ftp:
        apps = set(ftp_ls(ftp, "/user/app"))
        patches = set(ftp_ls(ftp, "/user/patch"))
        items = []
        for task in sorted(ftp_ls(ftp, "/user/bgft/task")):
            info = _task_info(ftp, task)
            if not info:
                continue
            item = dict(info, title=(installed.get(info["title_id"]) or {}).get("title", ""), current=None)
            try:
                item["current"] = ftp.size(info["dest"])
            except ftplib.error_perm:
                pass
            tid = info["title_id"]
            if item["current"] is not None:
                item["status"] = "copying" if item["current"] < info["total"] else "waiting_apply"
            elif (info["kind"] == "game" and tid in apps) or (info["kind"] == "update" and tid in patches):
                item["status"] = "done"
            else:
                item["status"] = "waiting"
            items.append(item)
    return {"host": PS4["host"], "time": time.time(), "items": items}


def ps4_queue_safe():
    try:
        return ps4_queue()
    except (OSError, ftplib.Error) as e:
        # PS4 desligado ou sem FTP: resposta normal para a tela, sem poluir o log
        raise BadPath(f"o PS4 não respondeu ({e})") from None


def ps4_task_icon(task):
    if not re.fullmatch(r"[0-9a-fA-F]{1,16}", task or ""):
        raise BadPath("tarefa inválida")
    if task not in _task_icons:
        buf = io.BytesIO()
        with _queue_lock, _ftp() as ftp:
            ftp.retrbinary(f"RETR /user/bgft/task/{task}/icon.png", buf.write)
        _task_icons[task] = buf.getvalue()
    return _task_icons[task]


def mark_installed(body):
    tid = body.get("title_id") or ""
    if not tid.isalnum() or len(tid) != 9:
        raise BadPath("ID de jogo inválido")
    kind, on = body.get("kind"), bool(body.get("on"))
    with _installed_lock:
        data = load_installed()
        t = data["titles"].get(tid)
        if kind == "game" and not on:
            data["titles"].pop(tid, None)
        elif on and t is None:
            t = data["titles"][tid] = {"title": body.get("title") or tid, "content_id": body.get("content_id", ""),
                                       "version": "01.00", "patch": False, "dlc": [], "source": "manual"}
        if t is not None and kind == "update":
            t["version"] = body.get("version", "") if on else "01.00"
            t["patch"] = on
        if t is not None and kind == "dlc":
            label = (body.get("content_id") or "")[-16:]
            t["dlc"] = sorted((set(t["dlc"]) | {label}) if on else (set(t["dlc"]) - {label}))
        data.pop("ps4", None)
        save_installed(data)
    return load_installed()


# ---------- HTTP ----------

def lan_urls():
    if SERVER["host"] not in ("0.0.0.0", "", "::"):
        return [] if SERVER["host"] in ("127.0.0.1", "localhost") else [f"http://{SERVER['host']}:{SERVER['port']}"]
    return [f"http://{ip}:{SERVER['port']}" for ip in local_ips()]


def app_config():
    """Dados iniciais da interface."""
    s = public_settings()
    return {"version": __version__, "system": SYSTEM, "roots": ROOTS, "settings": s,
            "defaults": [s["pkg_dir"], s["drive_path"]],
            "lan_urls": lan_urls(), "local_url": f"http://localhost:{SERVER['port']}",
            "password": bool(SERVER["password"])}


class Handler(BaseHTTPRequestHandler):
    server_version = f"pkgman/{__version__}"

    def log_message(self, fmt, *args):
        pass

    def _authorized(self):
        if not SERVER["password"]:
            return True
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Basic "):
            try:
                _user, _, pw = base64.b64decode(auth[6:]).decode().partition(":")
            except (ValueError, UnicodeDecodeError):
                pw = None
            if pw is not None and hmac.compare_digest(pw.encode(), SERVER["password"].encode()):
                return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="PKG Manager"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def _same_origin(self):
        """Bloqueia POSTs vindos de outros sites abertos no navegador (CSRF)."""
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            return False
        return (self.headers.get("Content-Type") or "").startswith("application/json")

    def _send(self, code, body, ctype="application/json", cache="no-store"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _handle(self, fn):
        try:
            self._send(200, fn() or {"ok": True})
        except (BadPath, ValueError) as e:
            self._send(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            print(f"erro em {self.path}: {e!r}", file=sys.stderr, flush=True)
            self._send(500, {"error": str(e)})

    def _page(self, name):
        return self._send(200, (STATIC / name).read_bytes(), "text/html; charset=utf-8")

    def do_GET(self):
        if not self._authorized():
            return
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        routes = {
            "/api/config": app_config,
            "/api/list": lambda: list_dir(q.get("path", "")),
            "/api/browse": lambda: browse(q.get("path", "")),
            "/api/jobs": lambda: {"jobs": JOBS.snapshot()},
            "/api/installed": load_installed,
            "/api/drives": lambda: {"drives": list_drives()},
            "/api/settings": public_settings,
            "/api/ps4/queue": ps4_queue_safe,
        }
        if u.path == "/":
            return self._page("index.html")
        if u.path in ("/inicio", "/start"):
            return self._page("start.html")
        if u.path in routes:
            return self._handle(routes[u.path])
        if u.path == "/api/qr.svg":
            try:
                svg = qr.svg(q.get("data", ""))
            except ValueError as e:
                return self._send(400, {"error": str(e)})
            return self._send(200, svg.encode(), "image/svg+xml", cache="max-age=3600")
        if u.path == "/api/ps4/task-icon":
            try:
                data = ps4_task_icon(q.get("task", ""))
            except (BadPath, OSError, ftplib.Error) as e:
                return self._send(404, {"error": str(e)})
            return self._send(200, data, "image/png", cache="max-age=86400")
        if u.path == "/api/icon":
            try:
                data = pkg_icon(q.get("path", ""), q.get("name", ""))
            except (BadPath, OSError) as e:
                return self._send(404, {"error": str(e)})
            return self._send(200, data, "image/png", cache="max-age=86400")
        self._send(404, {"error": "não encontrado"})

    def do_POST(self):
        if not self._authorized():
            return
        if not self._same_origin():
            return self._send(403, {"error": "requisição recusada"})
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, {"error": "json inválido"})

        def transfer():
            op = body.get("op")
            if op not in ("copy", "move"):
                raise BadPath("operação inválida")
            src, dst = safe_dir(body.get("src")), safe_dir(body.get("dst"))
            if os.path.normcase(src) == os.path.normcase(dst):
                raise BadPath("origem e destino são a mesma pasta")
            JOBS.add(op, src, dst, [safe_name(n) for n in body.get("names", [])])

        def scan():
            try:
                return scan_ps4()
            except (OSError, ftplib.Error) as e:
                raise BadPath(f"não consegui conectar no PS4: {e}. Ele está ligado, na mesma rede "
                              "e com o FTP do GoldHEN ativo?") from e

        routes = {
            "/api/transfer": transfer,
            "/api/delete": lambda: delete(body.get("path"), body.get("names", [])),
            "/api/rename": lambda: rename(body.get("path"), body.get("renames", [])),
            "/api/mount": lambda: mount(body.get("device")),
            "/api/eject": lambda: eject(body.get("path")),
            "/api/settings": lambda: save_settings(body),
            "/api/ps4/scan": scan,
            "/api/ps4/discover": discover_ps4,
            "/api/installed": lambda: mark_installed(body),
            "/api/jobs/cancel": lambda: JOBS.cancel(body.get("id")),
            "/api/jobs/clear": JOBS.clear_finished,
        }
        p = urlparse(self.path).path
        if p in routes:
            return self._handle(routes[p])
        self._send(404, {"error": "não encontrado"})


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # navegadores fecham conexões o tempo todo (aba fechada, celular bloqueado): não é erro
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def default_roots():
    home = str(Path.home())
    if SYSTEM == "Windows":
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        return [f"{chr(65 + i)}:\\" for i in range(26) if mask & (1 << i) and os.path.isdir(f"{chr(65 + i)}:\\")]
    if SYSTEM == "Darwin":
        candidates = [home, "/Volumes"]
    else:
        user = os.environ.get("USER") or Path.home().name
        candidates = [home, f"/media/{user}", f"/run/media/{user}", "/mnt"]
    return [c for c in candidates if os.path.isdir(c)]


def main():
    global DATA_DIR
    ap = argparse.ArgumentParser(description="PKG Manager: organiza .pkg de PS4 entre o computador, um HD externo e o console.")
    ap.add_argument("--open", action="store_true", help="abre a página inicial no navegador ao iniciar")
    ap.add_argument("--host", default="0.0.0.0", help="endereço de escuta (padrão: 0.0.0.0, toda a rede local; 127.0.0.1 = só este computador)")
    ap.add_argument("--port", type=int, default=8800, help="porta (padrão: 8800)")
    ap.add_argument("--root", action="append", metavar="PASTA",
                    help="pasta que a interface pode acessar (pode repetir; padrão: sua pasta pessoal e os locais de discos externos)")
    ap.add_argument("--password", default=os.environ.get("PKGMAN_PASSWORD"),
                    help="exige esta senha para abrir a interface (ou variável PKGMAN_PASSWORD)")
    ap.add_argument("--ps4", help="IP do PS4 (sem isso usa o configurado ou procura na rede)")
    ap.add_argument("--ps4-port", type=int, default=PS4["port"], help="porta do FTP do GoldHEN (padrão: 2121)")
    ap.add_argument("--data-dir", help=f"onde salvar configurações e dados (padrão: {DATA_DIR})")
    ap.add_argument("--no-automount", action="store_true", help="Linux: não montar discos USB automaticamente")
    ap.add_argument("--version", action="version", version=f"pkgman {__version__}")
    a = ap.parse_args()

    if a.data_dir:
        DATA_DIR = Path(a.data_dir).expanduser()
    legacy = Path(__file__).parent / "installed.json"
    if legacy.exists() and not installed_file().exists():
        installed_file().parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(legacy), installed_file())

    SERVER.update(password=a.password, host=a.host, port=a.port)
    ROOTS.extend(dict.fromkeys(os.path.realpath(os.path.expanduser(r)) for r in (a.root or default_roots())))
    if not ROOTS:
        sys.exit("Nenhuma pasta disponível: use --root PASTA")

    # IP do PS4: argumento > configurações > dados antigos
    old = {}
    try:
        old = json.loads(installed_file().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        pass
    PS4.update(host=a.ps4 or load_settings().get("ps4") or old.get("ps4"), port=a.ps4_port)

    if SYSTEM == "Linux" and not a.no_automount:
        threading.Thread(target=automount_loop, daemon=True).start()

    try:
        server = Server((a.host, a.port), Handler)
    except OSError as e:
        sys.exit(f"Não consegui usar a porta {a.port} ({e}). O PKG Manager já está aberto? Tente --port 8801.")
    local = f"http://localhost:{a.port}"
    print(f"PKG Manager {__version__} rodando.", flush=True)
    print(f"  Neste computador:  {local}", flush=True)
    for url in lan_urls():
        print(f"  Na rede (celular): {url}", flush=True)
    print(f"  Dados: {DATA_DIR}", flush=True)
    if a.host in ("0.0.0.0", "", "::") and not a.password:
        print("  Aviso: sem senha, qualquer pessoa na sua rede pode copiar e apagar arquivos (use --password).", flush=True)
    print("  Para encerrar, feche esta janela ou aperte Ctrl+C.", flush=True)
    if a.open:
        threading.Timer(0.8, lambda: webbrowser.open(local + "/inicio")).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nEncerrado.")


if __name__ == "__main__":
    main()
