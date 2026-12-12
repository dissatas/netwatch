#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NetWatch - Internet Down Alert Monitor
--------------------------------------
ตรวจสอบการเชื่อมต่ออินเทอร์เน็ตอย่างต่อเนื่อง และแจ้งเตือนทันทีเมื่อใช้งานไม่ได้

- Ping หลายปลายทาง (8.8.8.8, 1.1.1.1, 9.9.9.9 ...) + วัด Latency / Packet Loss
- ตรวจ HTTP/HTTPS, DNS Resolution, Gateway, WAN Interface
- แจ้งเตือนเมื่อล้มเหลวติดกัน N ครั้ง + Recovery Alert พร้อม Downtime
- วิเคราะห์สาเหตุ 5 ขั้น (WAN -> Gateway -> ISP -> DNS -> ปกติ)
- ช่องทาง: Telegram, Email, LINE (Messaging API), Microsoft Teams, Slack, Webhook
- Dashboard บนเว็บ (ไม่ต้องใช้อินเทอร์เน็ตในการเปิด)

ใช้ Python standard library เท่านั้น (ไม่ต้อง pip install อะไร)
"""
import argparse
import base64
import csv
import json
import logging
import os
import platform
import random
import re
import smtplib
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from datetime import datetime
from email.header import Header
from email.mime.text import MIMEText
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from urllib import error as urlerr
from urllib import request as urlreq
from urllib.parse import urlparse, parse_qs

APP_NAME = "NetWatch"
APP_VERSION = "1.0.0"
IS_WIN = os.name == "nt"
FROZEN = getattr(sys, "frozen", False)
BASE_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
RES_DIR = getattr(sys, "_MEIPASS", BASE_DIR)
DATA_DIR = os.environ.get("NETWATCH_DATA", BASE_DIR)
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
LOG_DIR = os.path.join(DATA_DIR, "logs")
EVENTS_PATH = os.path.join(LOG_DIR, "events.csv")
MASK = "********"

DEFAULT_CONFIG = {
    "site_name": "Head Office",
    "interval_sec": 30,
    "fail_threshold": 3,
    "recovery_threshold": 2,
    "ping_count": 3,
    "ping_timeout_ms": 1000,
    "gateway": "auto",
    "check_gateway": True,
    "ping_targets": ["8.8.8.8", "1.1.1.1", "9.9.9.9"],
    "http_targets": ["https://www.google.com", "https://www.cloudflare.com"],
    "http_timeout_sec": 5,
    "http_verify_ssl": True,
    "http_proxy": "",
    "dns_names": ["google.com", "microsoft.com"],
    "dns_servers": ["system", "8.8.8.8", "1.1.1.1"],
    "latency_warn_ms": 150,
    "loss_warn_pct": 20,
    "alert_on_degraded": True,
    "dashboard": {"bind": "127.0.0.1", "port": 8080, "password": ""},
    "channels": {
        "telegram": {"enabled": False, "bot_token": "", "chat_id": ""},
        "email": {"enabled": False, "smtp_host": "", "smtp_port": 587, "security": "starttls",
                  "username": "", "password": "", "from": "", "to": ""},
        "line": {"enabled": False, "channel_access_token": "", "to": ""},
        "teams": {"enabled": False, "webhook_url": ""},
        "slack": {"enabled": False, "webhook_url": ""},
        "webhook": {"enabled": False, "url": "", "auth_header": ""},
    },
}
SECRET_KEYS = {"bot_token", "password", "channel_access_token", "webhook_url", "auth_header"}

log = logging.getLogger(APP_NAME)


# ----------------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------------
def deep_merge(base, override):
    out = json.loads(json.dumps(base))
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


class ConfigStore:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.cfg = self.load()

    def load(self):
        data = {}
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8-sig") as f:
                    data = json.load(f)
            except Exception as e:
                log.error("อ่าน config.json ไม่ได้ (%s) ใช้ค่าเริ่มต้นแทน", e)
        cfg = deep_merge(DEFAULT_CONFIG, data)
        if not os.path.exists(self.path):
            self._write(cfg)
        return cfg

    def _write(self, cfg):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def get(self):
        with self.lock:
            return json.loads(json.dumps(self.cfg))

    def masked(self):
        def m(o):
            if isinstance(o, dict):
                return {k: (MASK if k in SECRET_KEYS and v else m(v)) for k, v in o.items()}
            return o
        return m(self.get())

    def update(self, new):
        """บันทึกค่าใหม่ ถ้าช่องลับยังเป็น ******** ให้ใช้ค่าเดิม"""
        with self.lock:
            old = self.cfg

            def unmask(n, o):
                if isinstance(n, dict):
                    return {k: (o.get(k, "") if (k in SECRET_KEYS and v == MASK) else
                                unmask(v, o.get(k, {}) if isinstance(o, dict) else {}))
                            for k, v in n.items()}
                return n
            merged = deep_merge(DEFAULT_CONFIG, unmask(new, old))
            merged["interval_sec"] = max(5, int(merged["interval_sec"]))
            merged["fail_threshold"] = max(1, int(merged["fail_threshold"]))
            merged["recovery_threshold"] = max(1, int(merged["recovery_threshold"]))
            merged["ping_count"] = min(10, max(1, int(merged["ping_count"])))
            self.cfg = merged
            self._write(merged)
            return merged


# ----------------------------------------------------------------------------
# Low-level checks
# ----------------------------------------------------------------------------
def run_cmd(args, timeout):
    kw = {}
    if IS_WIN:
        kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, **kw)
    return p.returncode, p.stdout.decode("utf-8", errors="ignore")


_RE_TIME = re.compile(r"[=<]\s*([\d.]+)\s*ms", re.I)


def tcp_probe(host, port, timeout):
    t0 = time.perf_counter()
    with socket.create_connection((host, port), timeout=timeout):
        pass
    return (time.perf_counter() - t0) * 1000


def ping(host, count=3, timeout_ms=1000):
    res = {"target": host, "ok": False, "sent": count, "recv": 0, "loss": 100.0,
           "avg_ms": None, "method": "icmp", "error": ""}
    try:
        if IS_WIN:
            args = ["ping", "-n", str(count), "-w", str(timeout_ms), host]
        else:
            args = ["ping", "-c", str(count), "-W", str(max(1, round(timeout_ms / 1000))), "-i", "0.2", host]
        _, out = run_cmd(args, timeout=count * (timeout_ms / 1000 + 1) + 3)
        replies = [l for l in out.splitlines() if "ttl=" in l.lower()]
        times = []
        for l in replies:
            m = _RE_TIME.search(l)
            if m:
                times.append(float(m.group(1)))
        res["recv"] = len(replies)
        if not replies:
            res["error"] = "Request timed out / Unreachable"
    except FileNotFoundError:
        # ไม่มีคำสั่ง ping (บาง container) -> ใช้ TCP แทน
        res["method"] = "tcp"
        times = []
        for _ in range(count):
            for port in (53, 443, 80):
                try:
                    times.append(tcp_probe(host, port, timeout_ms / 1000))
                    break
                except Exception as e:
                    res["error"] = str(e)
        res["recv"] = len(times)
    except subprocess.TimeoutExpired:
        res["error"] = "ping timeout"
        times = []
    except Exception as e:
        res["error"] = str(e)
        times = []
    res["recv"] = min(res["recv"], count)
    if res["recv"]:
        res["error"] = ""
    res["loss"] = round(100.0 * (count - res["recv"]) / count, 1)
    res["ok"] = res["recv"] > 0
    if times:
        res["avg_ms"] = round(sum(times) / len(times), 1)
    return res


def http_check(url, timeout=5, verify=True, proxy=""):
    res = {"target": url, "ok": False, "code": None, "ms": None, "error": ""}
    t0 = time.perf_counter()
    try:
        ctx = ssl.create_default_context()
        if not verify:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        handlers = [urlreq.HTTPSHandler(context=ctx)]
        if proxy:
            handlers.append(urlreq.ProxyHandler({"http": proxy, "https": proxy}))
        opener = urlreq.build_opener(*handlers)
        req = urlreq.Request(url, headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"})
        with opener.open(req, timeout=timeout) as r:
            r.read(2048)
            res["code"] = r.status
    except urlerr.HTTPError as e:
        res["code"] = e.code
    except Exception as e:
        res["error"] = short_err(e)
    res["ms"] = round((time.perf_counter() - t0) * 1000, 1)
    if res["code"] is not None:
        res["ok"] = res["code"] < 500
        if not res["ok"]:
            res["error"] = f"HTTP {res['code']}"
    return res


def short_err(e):
    s = str(getattr(e, "reason", "") or e)
    return s[:160]


def dns_query_udp(server, name, timeout=2.0):
    tid = random.randint(0, 65535)
    header = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(p)]) + p.encode("idna") for p in name.strip(".").split(".")) + b"\x00"
    pkt = header + qname + struct.pack(">HH", 1, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        t0 = time.perf_counter()
        s.sendto(pkt, (server, 53))
        while True:
            data, _ = s.recvfrom(4096)
            if len(data) >= 12 and struct.unpack(">H", data[:2])[0] == tid:
                break
        ms = (time.perf_counter() - t0) * 1000
    finally:
        s.close()
    flags, _, an = struct.unpack(">HHH", data[2:8])
    rcode = flags & 0xF
    if rcode != 0:
        raise RuntimeError({3: "NXDOMAIN", 2: "SERVFAIL", 5: "REFUSED"}.get(rcode, f"RCODE {rcode}"))
    if an == 0:
        raise RuntimeError("no answer")
    return ms


_dns_pool = ThreadPoolExecutor(max_workers=4)


def dns_check(server, name, timeout=3.0):
    res = {"server": server, "name": name, "ok": False, "ms": None, "error": ""}
    try:
        if server == "system":
            t0 = time.perf_counter()
            fut = _dns_pool.submit(socket.getaddrinfo, name, None)
            fut.result(timeout=timeout)
            res["ms"] = round((time.perf_counter() - t0) * 1000, 1)
        else:
            res["ms"] = round(dns_query_udp(server, name, timeout), 1)
        res["ok"] = True
    except FutTimeout:
        res["error"] = "timeout"
    except Exception as e:
        res["error"] = short_err(e) or e.__class__.__name__
    return res


_RE_IP = r"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})"


def detect_gateway():
    try:
        if IS_WIN:
            _, out = run_cmd(["route", "print", "-4", "0.0.0.0"], timeout=10)
            best = None
            for line in out.splitlines():
                m = re.match(r"\s*0\.0\.0\.0\s+0\.0\.0\.0\s+" + _RE_IP + r"\s+" + _RE_IP + r"\s+(\d+)", line)
                if m:
                    metric = int(m.group(3))
                    if best is None or metric < best[1]:
                        best = (m.group(1), metric)
            return best[0] if best else None
        if sys.platform == "darwin":
            _, out = run_cmd(["route", "-n", "get", "default"], timeout=10)
            m = re.search(r"gateway:\s*" + _RE_IP, out)
            return m.group(1) if m else None
        try:
            _, out = run_cmd(["ip", "route", "show", "default"], timeout=10)
            m = re.search(r"default via " + _RE_IP, out)
            if m:
                return m.group(1)
        except FileNotFoundError:
            pass
        with open("/proc/net/route") as f:
            for line in f.readlines()[1:]:
                p = line.split()
                if p[1] == "00000000" and int(p[3], 16) & 2:
                    return socket.inet_ntoa(struct.pack("<L", int(p[2], 16)))
    except Exception as e:
        log.debug("detect_gateway: %s", e)
    return None


def local_ip():
    """หา IP ของเครื่องที่ใช้ออกเน็ต (ไม่ส่งแพ็กเก็ตจริง) ถ้าไม่มี route จะได้ None"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 53))
        ip = s.getsockname()[0]
        return None if ip.startswith("0.") else ip
    except Exception:
        return None
    finally:
        s.close()


# ----------------------------------------------------------------------------
# One monitoring cycle + diagnosis
# ----------------------------------------------------------------------------
STAGES = {
    1: "WAN Interface Down",
    2: "Gateway ไม่ตอบสนอง",
    3: "Ping ไม่ได้ แต่ Gateway ปกติ",
    4: "DNS / Web ใช้งานไม่ได้",
    5: "Internet ปกติ",
}


def run_cycle(cfg):
    t_start = time.time()
    gw = cfg["gateway"] if cfg.get("gateway") and cfg["gateway"] != "auto" else detect_gateway()
    lip = local_ip()
    pc, pt = int(cfg["ping_count"]), int(cfg["ping_timeout_ms"])
    with ThreadPoolExecutor(max_workers=24) as ex:
        f_gw = ex.submit(ping, gw, pc, pt) if (gw and cfg.get("check_gateway", True)) else None
        f_ping = [ex.submit(ping, t, pc, pt) for t in cfg["ping_targets"] if t.strip()]
        f_http = [ex.submit(http_check, u, cfg["http_timeout_sec"],
                            cfg.get("http_verify_ssl", True), cfg.get("http_proxy", "")) for u in cfg["http_targets"] if u.strip()]
        f_dns = [ex.submit(dns_check, s, n) for s in cfg["dns_servers"] if s.strip()
                 for n in cfg["dns_names"] if n.strip()]
        gw_res = f_gw.result() if f_gw else None
        pings = [f.result() for f in f_ping]
        https = [f.result() for f in f_http]
        dnss = [f.result() for f in f_dns]

    ping_ok = [p for p in pings if p["ok"]]
    http_ok = [h for h in https if h["ok"]]
    dns_ok = [d for d in dnss if d["ok"]]
    lat = [p["avg_ms"] for p in ping_ok if p["avg_ms"] is not None]
    avg_lat = round(sum(lat) / len(lat), 1) if lat else None
    avg_loss = round(sum(p["loss"] for p in pings) / len(pings), 1) if pings else None
    internet_ok = bool(ping_ok or http_ok)
    link_ok = bool(lip and gw)
    gw_ok = None if gw_res is None else gw_res["ok"]
    warnings = []

    if not link_ok and not internet_ok:
        status, stage = "DOWN", 1
        title = "WAN Interface Down"
        detail = "ไม่พบ IP หรือ Default Gateway — ตรวจสอบสาย LAN / พอร์ต / การ์ดแลน / Wi-Fi"
    elif not internet_ok and gw_ok is False:
        status, stage = "DOWN", 2
        title = "Gateway ไม่ตอบสนอง"
        detail = f"Ping Gateway {gw} ไม่ได้ — ปัญหาอุปกรณ์ภายใน (Router/Firewall)"
    elif not internet_ok:
        status, stage = "DOWN", 3
        title = "Internet Down (ISP / เส้นทางภายนอก)"
        detail = (f"Gateway {gw} ปกติ แต่ออกอินเทอร์เน็ตไม่ได้ — ตรวจสอบ ISP / Firewall"
                  if gw_ok else "ออกอินเทอร์เน็ตไม่ได้ — ตรวจสอบ ISP / Firewall")
    elif dnss and not dns_ok:
        status, stage = "DEGRADED", 4
        title = "DNS Resolve ไม่ได้"
        detail = "Ping ได้ แต่แปลงชื่อโดเมนไม่ได้ — ตรวจสอบ DNS Server / Firewall port 53"
    elif https and not http_ok:
        status, stage = "DEGRADED", 4
        title = "เข้าเว็บ (HTTP/HTTPS) ไม่ได้"
        detail = "Ping ได้ แต่เปิดเว็บไม่ได้ — ตรวจสอบ Proxy / Web Filter / Firewall"
    else:
        status, stage = "OK", 5
        title = "Internet ปกติ"
        detail = "ใช้งานได้ตามปกติ"
        if avg_lat is not None and avg_lat > cfg["latency_warn_ms"]:
            warnings.append(f"Latency สูง {avg_lat} ms (เกณฑ์ {cfg['latency_warn_ms']} ms)")
        if avg_loss is not None and avg_loss > cfg["loss_warn_pct"]:
            warnings.append(f"Packet Loss {avg_loss}% (เกณฑ์ {cfg['loss_warn_pct']}%)")
        if warnings:
            status = "DEGRADED"
            title = "คุณภาพอินเทอร์เน็ตต่ำ"
            detail = " / ".join(warnings)
    # ปลายทางบางตัวล่ม (แต่ภาพรวมยังใช้ได้)
    partial = [p["target"] for p in pings if not p["ok"]] + [h["target"] for h in https if not h["ok"]]

    return {
        "time": t_start,
        "time_str": datetime.fromtimestamp(t_start).strftime("%Y-%m-%d %H:%M:%S"),
        "duration_ms": round((time.time() - t_start) * 1000),
        "status": status, "stage": stage, "title": title, "detail": detail,
        "local_ip": lip, "gateway": gw, "gateway_result": gw_res,
        "pings": pings, "https": https, "dns": dnss,
        "avg_latency_ms": avg_lat, "avg_loss_pct": avg_loss,
        "partial_fail": partial,
        "summary": {"ping": f"{len(ping_ok)}/{len(pings)}", "http": f"{len(http_ok)}/{len(https)}",
                    "dns": f"{len(dns_ok)}/{len(dnss)}"},
    }


# ----------------------------------------------------------------------------
# Notifications
# ----------------------------------------------------------------------------
def http_post_json(url, payload, headers=None, timeout=10):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    h = {"Content-Type": "application/json; charset=utf-8", "User-Agent": f"{APP_NAME}/{APP_VERSION}"}
    h.update(headers or {})
    req = urlreq.Request(url, data=data, headers=h, method="POST")
    try:
        with urlreq.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
            return r.status
    except urlerr.HTTPError as e:
        body = e.read()[:300].decode("utf-8", errors="ignore")
        raise RuntimeError(f"HTTP {e.code}: {body}")


def send_telegram(c, msg):
    if not c["bot_token"] or not c["chat_id"]:
        raise ValueError("ยังไม่ได้ใส่ bot_token / chat_id")
    http_post_json(f"https://api.telegram.org/bot{c['bot_token']}/sendMessage",
                   {"chat_id": c["chat_id"], "text": msg["text"], "disable_web_page_preview": True})


def send_email(c, msg):
    if not c["smtp_host"] or not c["to"]:
        raise ValueError("ยังไม่ได้ใส่ smtp_host / to")
    to = [x.strip() for x in re.split(r"[;,]", c["to"]) if x.strip()]
    sender = c.get("from") or c.get("username")
    m = MIMEText(msg["text"], "plain", "utf-8")
    m["Subject"] = Header(msg["subject"], "utf-8")
    m["From"] = sender
    m["To"] = ", ".join(to)
    port = int(c.get("smtp_port") or 587)
    sec = (c.get("security") or "starttls").lower()
    if sec == "ssl":
        s = smtplib.SMTP_SSL(c["smtp_host"], port, timeout=20, context=ssl.create_default_context())
    else:
        s = smtplib.SMTP(c["smtp_host"], port, timeout=20)
        if sec == "starttls":
            s.starttls(context=ssl.create_default_context())
    try:
        if c.get("username"):
            s.login(c["username"], c.get("password", ""))
        s.sendmail(sender, to, m.as_string())
    finally:
        try:
            s.quit()
        except Exception:
            pass


def send_line(c, msg):
    if not c["channel_access_token"] or not c["to"]:
        raise ValueError("ยังไม่ได้ใส่ channel_access_token / to")
    http_post_json("https://api.line.me/v2/bot/message/push",
                   {"to": c["to"], "messages": [{"type": "text", "text": msg["text"][:4900]}]},
                   headers={"Authorization": f"Bearer {c['channel_access_token']}"})


def send_teams(c, msg):
    if not c["webhook_url"]:
        raise ValueError("ยังไม่ได้ใส่ webhook_url")
    color = {"ALERT": "Attention", "WARNING": "Warning", "RECOVERY": "Good"}.get(msg["kind"], "Default")
    lines = msg["text"].split("\n")
    body = [{"type": "TextBlock", "text": lines[0], "weight": "Bolder", "size": "Medium", "color": color, "wrap": True}]
    body += [{"type": "TextBlock", "text": l, "wrap": True, "spacing": "None"} for l in lines[1:] if l.strip()]
    http_post_json(c["webhook_url"], {
        "type": "message",
        "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": {
            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "type": "AdaptiveCard", "version": "1.4", "body": body}}]})


def send_slack(c, msg):
    if not c["webhook_url"]:
        raise ValueError("ยังไม่ได้ใส่ webhook_url")
    http_post_json(c["webhook_url"], {"text": msg["text"]})


def send_webhook(c, msg):
    if not c["url"]:
        raise ValueError("ยังไม่ได้ใส่ url")
    headers = {}
    if c.get("auth_header"):
        k, _, v = c["auth_header"].partition(":")
        headers[k.strip()] = v.strip()
    http_post_json(c["url"], {k: v for k, v in msg.items() if k != "subject"}, headers=headers)


SENDERS = {"telegram": send_telegram, "email": send_email, "line": send_line,
           "teams": send_teams, "slack": send_slack, "webhook": send_webhook}


class Notifier:
    """คิวส่งแจ้งเตือนพร้อม retry — ถ้าเน็ตล่มตอนส่ง จะส่งซ้ำเมื่อเน็ตกลับมา"""
    MAX_AGE = 24 * 3600

    def __init__(self, store):
        self.store = store
        self.pending = []
        self.lock = threading.Lock()
        self.wake = threading.Event()
        threading.Thread(target=self._loop, daemon=True, name="notifier").start()

    def enabled(self):
        return {k: v for k, v in self.store.get()["channels"].items() if v.get("enabled")}

    def notify(self, msg):
        ch = self.enabled()
        if not ch:
            log.warning("ไม่มีช่องทางแจ้งเตือนที่เปิดใช้งาน: %s", msg["subject"])
            return
        with self.lock:
            for name in ch:
                self.pending.append({"channel": name, "msg": msg, "created": time.time(), "tries": 0})
        self.wake.set()

    def send_now(self, name, msg):
        c = self.store.get()["channels"][name]
        SENDERS[name](c, msg)

    def _loop(self):
        while True:
            self.wake.wait(20)
            self.wake.clear()
            with self.lock:
                items = list(self.pending)
            for it in items:
                msg = dict(it["msg"])
                delay = time.time() - it["created"]
                if delay > 120:
                    msg["text"] += f"\n(ส่งล่าช้า — เหตุการณ์เกิดเมื่อ {msg['time']})"
                try:
                    self.send_now(it["channel"], msg)
                    log.info("ส่งแจ้งเตือน %s ทาง %s สำเร็จ", msg["kind"], it["channel"])
                    with self.lock:
                        self.pending.remove(it)
                except Exception as e:
                    it["tries"] += 1
                    if it["tries"] in (1, 5) or it["tries"] % 20 == 0:
                        log.warning("ส่งทาง %s ไม่สำเร็จ (ครั้งที่ %d): %s", it["channel"], it["tries"], e)
                    if delay > self.MAX_AGE:
                        with self.lock:
                            self.pending.remove(it)


def fmt_duration(sec):
    sec = int(sec)
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    out = []
    if h:
        out.append(f"{h} ชั่วโมง")
    if m:
        out.append(f"{m} นาที")
    if s or not out:
        out.append(f"{s} วินาที")
    return " ".join(out)


def build_message(kind, site, r, downtime=None, since=None):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    host = socket.gethostname()
    if kind == "ALERT":
        failed = [p["target"] for p in r["pings"] if not p["ok"]] + [h["target"] for h in r["https"] if not h["ok"]]
        head = "🔴 ALERT: Internet Down"
        lines = [head, f"Site : {site}", f"Time : {now}", f"ปัญหา : {r['title']}",
                 f"รายละเอียด : {r['detail']}",
                 f"Target : {', '.join(failed[:5]) or '-'}", "Status : Unreachable",
                 f"Gateway : {r['gateway'] or 'ไม่พบ'}  |  Ping {r['summary']['ping']}  HTTP {r['summary']['http']}  DNS {r['summary']['dns']}",
                 "Please check ISP or Firewall.", f"Monitor : {host}"]
    elif kind == "WARNING":
        head = "🟠 WARNING: Internet Degraded"
        lines = [head, f"Site : {site}", f"Time : {now}", f"ปัญหา : {r['title']}",
                 f"รายละเอียด : {r['detail']}",
                 f"Latency : {r['avg_latency_ms'] if r['avg_latency_ms'] is not None else '-'} ms  |  Loss : {r['avg_loss_pct']}%",
                 f"Monitor : {host}"]
    else:
        head = "🟢 RECOVERY: Internet Restored"
        lines = [head, f"Site : {site}", f"Time : {now}",
                 f"เริ่มมีปัญหา : {since or '-'}", f"Downtime : {fmt_duration(downtime or 0)}",
                 f"Latency ปัจจุบัน : {r['avg_latency_ms'] if r['avg_latency_ms'] is not None else '-'} ms",
                 f"Monitor : {host}"]
    return {"kind": kind, "event": kind.lower(), "site": site, "time": now, "status": r["status"],
            "title": r["title"], "detail": r["detail"], "subject": f"[{APP_NAME}] {head[2:]} - {site}",
            "downtime_sec": int(downtime) if downtime else None, "text": "\n".join(lines)}


# ----------------------------------------------------------------------------
# Monitor (state machine)
# ----------------------------------------------------------------------------
class Monitor:
    def __init__(self, store, notifier):
        self.store = store
        self.notifier = notifier
        self.history = deque(maxlen=2880)  # ~24 ชม. ที่ 30 วินาที
        self.last = None
        self.bad_streak = 0
        self.ok_streak = 0
        self.alerted = None          # None / "DOWN" / "DEGRADED"
        self.incident_start = None
        self.started = time.time()
        self.next_check = time.time()
        self.check_now = threading.Event()
        self.lock = threading.Lock()

    def record_event(self, kind, r, downtime=None):
        os.makedirs(LOG_DIR, exist_ok=True)
        new = not os.path.exists(EVENTS_PATH)
        with open(EVENTS_PATH, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["time", "event", "status", "title", "detail", "downtime_sec"])
            w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M:%S"), kind, r["status"], r["title"],
                        r["detail"], int(downtime) if downtime else ""])

    def process(self, r):
        cfg = self.store.get()
        site = cfg["site_name"]
        if r["status"] == "OK":
            self.ok_streak += 1
            self.bad_streak = 0
            if self.alerted and self.ok_streak >= cfg["recovery_threshold"]:
                downtime = time.time() - self.incident_start
                since = datetime.fromtimestamp(self.incident_start).strftime("%Y-%m-%d %H:%M:%S")
                log.info("RECOVERY: downtime %s", fmt_duration(downtime))
                self.notifier.notify(build_message("RECOVERY", site, r, downtime, since))
                self.record_event("RECOVERY", r, downtime)
                self.alerted = None
                self.incident_start = None
            elif not self.alerted:
                self.incident_start = None
        else:
            self.bad_streak += 1
            self.ok_streak = 0
            if self.incident_start is None:
                self.incident_start = r["time"]
            log.info("ตรวจพบปัญหา (%d/%d): %s - %s", self.bad_streak, cfg["fail_threshold"], r["title"], r["detail"])
            if self.bad_streak >= cfg["fail_threshold"]:
                if r["status"] == "DOWN" and self.alerted != "DOWN":
                    log.warning("ALERT: %s", r["title"])
                    self.notifier.notify(build_message("ALERT", site, r))
                    self.record_event("ALERT", r)
                    self.alerted = "DOWN"
                elif r["status"] == "DEGRADED" and self.alerted is None and cfg.get("alert_on_degraded", True):
                    log.warning("WARNING: %s", r["title"])
                    self.notifier.notify(build_message("WARNING", site, r))
                    self.record_event("WARNING", r)
                    self.alerted = "DEGRADED"

    def loop(self):
        log.info("%s %s เริ่มทำงาน (data: %s)", APP_NAME, APP_VERSION, DATA_DIR)
        while True:
            cfg = self.store.get()
            try:
                r = run_cycle(cfg)
                with self.lock:
                    self.last = r
                    self.history.append({"t": r["time"], "s": r["status"], "lat": r["avg_latency_ms"],
                                         "loss": r["avg_loss_pct"]})
                    self.process(r)
            except Exception:
                log.exception("เกิดข้อผิดพลาดระหว่างตรวจสอบ")
            self.next_check = time.time() + cfg["interval_sec"]
            self.check_now.wait(cfg["interval_sec"])
            self.check_now.clear()

    def snapshot(self):
        with self.lock:
            cfg = self.store.get()
            return {"app": APP_NAME, "version": APP_VERSION, "host": socket.gethostname(),
                    "site": cfg["site_name"], "uptime_sec": int(time.time() - self.started),
                    "next_check_in": max(0, int(self.next_check - time.time())),
                    "interval_sec": cfg["interval_sec"], "fail_threshold": cfg["fail_threshold"],
                    "bad_streak": self.bad_streak, "alerted": self.alerted,
                    "incident_start": datetime.fromtimestamp(self.incident_start).strftime("%Y-%m-%d %H:%M:%S")
                    if self.incident_start else None,
                    "pending_alerts": len(self.notifier.pending),
                    "channels": [k for k, v in cfg["channels"].items() if v.get("enabled")],
                    "last": self.last}


# ----------------------------------------------------------------------------
# Dashboard web server
# ----------------------------------------------------------------------------
def read_events(n=200):
    if not os.path.exists(EVENTS_PATH):
        return []
    with open(EVENTS_PATH, "r", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    return rows[-n:][::-1]


def make_handler(store, monitor, notifier):
    class H(BaseHTTPRequestHandler):
        server_version = f"{APP_NAME}/{APP_VERSION}"

        def log_message(self, *a):
            pass

        def _auth(self):
            pw = store.get()["dashboard"].get("password")
            if not pw:
                return True
            hdr = self.headers.get("Authorization", "")
            if hdr.startswith("Basic "):
                try:
                    _, _, p = base64.b64decode(hdr[6:]).decode().partition(":")
                    if p == pw:
                        return True
                except Exception:
                    pass
            self.send_response(401)
            self.send_header("WWW-Authenticate", f'Basic realm="{APP_NAME}"')
            self.end_headers()
            return False

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            if not isinstance(body, (bytes, bytearray)):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get("Content-Length", 0) or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self):
            if not self._auth():
                return
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                with open(os.path.join(RES_DIR, "web", "index.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if u.path == "/api/status":
                return self._send(200, monitor.snapshot())
            if u.path == "/api/history":
                n = int(parse_qs(u.query).get("n", ["720"])[0])
                with monitor.lock:
                    return self._send(200, list(monitor.history)[-n:])
            if u.path == "/api/events":
                return self._send(200, read_events())
            if u.path == "/api/config":
                return self._send(200, store.masked())
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._auth():
                return
            u = urlparse(self.path)
            try:
                if u.path == "/api/config":
                    store.update(self._body())
                    log.info("บันทึกการตั้งค่าใหม่จาก Dashboard")
                    monitor.check_now.set()
                    return self._send(200, {"ok": True, "config": store.masked()})
                if u.path == "/api/check-now":
                    monitor.check_now.set()
                    return self._send(200, {"ok": True})
                if u.path == "/api/test-alert":
                    body = self._body()
                    names = [body["channel"]] if body.get("channel") else list(notifier.enabled())
                    if not names:
                        return self._send(200, {"results": {}, "note": "ยังไม่ได้เปิดใช้งานช่องทางใดเลย"})
                    r = monitor.last or run_cycle(store.get())
                    msg = build_message("ALERT", store.get()["site_name"], r)
                    msg["text"] = "🧪 ทดสอบการแจ้งเตือน (TEST)\n" + msg["text"]
                    msg["subject"] = "[TEST] " + msg["subject"]
                    results = {}
                    for n in names:
                        try:
                            notifier.send_now(n, msg)
                            results[n] = "สำเร็จ"
                        except Exception as e:
                            results[n] = f"ล้มเหลว: {e}"
                    return self._send(200, {"results": results})
            except Exception as e:
                log.exception("API error")
                return self._send(400, {"error": str(e)})
            self._send(404, {"error": "not found"})

    return H


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
def setup_logging(console):
    os.makedirs(LOG_DIR, exist_ok=True)
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = RotatingFileHandler(os.path.join(LOG_DIR, "netwatch.log"), maxBytes=2_000_000, backupCount=5,
                             encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    if console and sys.stdout:
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        log.addHandler(sh)


def main():
    ap = argparse.ArgumentParser(description="NetWatch - Internet Down Alert Monitor")
    ap.add_argument("--once", action="store_true", help="ตรวจ 1 รอบแล้วแสดงผล JSON")
    ap.add_argument("--test-alert", action="store_true", help="ส่งข้อความทดสอบไปทุกช่องทางที่เปิดใช้")
    ap.add_argument("--port", type=int, help="เปลี่ยนพอร์ต Dashboard ชั่วคราว")
    args = ap.parse_args()
    # คอนโซล Windows (cp874/cp1252) แสดงภาษาไทย/อีโมจิไม่ได้ -> บังคับ UTF-8
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    setup_logging(console=sys.stdout is not None and sys.stdout.isatty() or args.once)
    store = ConfigStore(CONFIG_PATH)

    if args.once:
        print(json.dumps(run_cycle(store.get()), ensure_ascii=False, indent=2))
        return
    notifier = Notifier(store)
    if args.test_alert:
        r = run_cycle(store.get())
        msg = build_message("ALERT", store.get()["site_name"], r)
        msg["text"] = "🧪 ทดสอบการแจ้งเตือน (TEST)\n" + msg["text"]
        for n in notifier.enabled() or {}:
            try:
                notifier.send_now(n, msg)
                print(f"{n}: สำเร็จ")
            except Exception as e:
                print(f"{n}: ล้มเหลว - {e}")
        if not notifier.enabled():
            print("ยังไม่ได้เปิดใช้งานช่องทางแจ้งเตือนใน config.json")
        return

    monitor = Monitor(store, notifier)
    threading.Thread(target=monitor.loop, daemon=True, name="monitor").start()
    d = store.get()["dashboard"]
    port = args.port or int(d.get("port", 8080))
    bind = d.get("bind", "127.0.0.1")
    try:
        srv = ThreadingHTTPServer((bind, port), make_handler(store, monitor, notifier))
    except OSError as e:
        log.error("เปิด Dashboard ที่ %s:%s ไม่ได้ (%s) — ตัวตรวจสอบยังทำงานต่อ", bind, port, e)
        while True:
            time.sleep(3600)
    log.info("Dashboard: http://%s:%s/", "127.0.0.1" if bind in ("0.0.0.0", "") else bind, port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log.info("หยุดการทำงาน")


if __name__ == "__main__":
    main()
