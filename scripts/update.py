#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Daily updater for the Japanese residential ("家宽") subscriptions.

Pipeline:
  1. Fetch candidate nodes from free public sources (VPN Gate CSV + several
     GitHub repos: luban / maryking520 / xiaozeng2515 / Au1rxx / cheshi888 /
     lucas8864 / such757 / marvin2019).
  2. Test every candidate through mihomo, chained behind the 4 hysteria2
     front nodes (dialer-proxy FRONT-AUTO), exactly like the final config.
  3. Query https://my.ippure.com/v1/info through every alive node and keep
     only Japanese residential IPs: country == Japan, isResidential == true,
     isBroadcast == false, fraudScore <= 15.
  4. Write:
       jp-clean.yaml              Clash/mihomo config (<= 30 clean nodes)
       jp-clean-YYYY-MM-DD.yaml   dated snapshot
       jp-shadowrocket.txt        base64 URI subscription (Shadowrocket)
       jp-shadowrocket-uris.txt   plain URI list
       jp-shadowrocket.yaml       Clash-format config for Shadowrocket
       jp-clean-meta.json         run metadata

Never pushes. The GitHub Actions workflow commits the changed files.
"""
import argparse
import base64
import concurrent.futures
import copy
import datetime
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

FRONT_NODES = [
    {"name": "hy2-1", "type": "hysteria2", "server": "cried-denon.tun.ply.gg", "port": 22705,
     "password": "k7Q9m2Xv8Lp4Rz6N", "sni": "sg-sgp02.altare.global", "skip-cert-verify": True, "udp": True},
    {"name": "hy2-2", "type": "hysteria2", "server": "cried-squared.tun.ply.gg", "port": 54295,
     "password": "k7Q9m2Xv8Lp4Rz6N", "sni": "sg-sgp02.altare.global", "skip-cert-verify": True, "udp": True},
    {"name": "hy2-3", "type": "hysteria2", "server": "cried-gilmore.tun.ply.gg", "port": 22721,
     "password": "k7Q9m2Xv8Lp4Rz6N", "sni": "sg-sgp02.altare.global", "skip-cert-verify": True, "udp": True},
    {"name": "hy2-4", "type": "hysteria2", "server": "cried-gamefaqs.tun.ply.gg", "port": 22724,
     "password": "k7Q9m2Xv8Lp4Rz6N", "sni": "sg-sgp02.altare.global", "skip-cert-verify": True, "udp": True},
]

# Known-good non-OpenVPN residential nodes that keep coming back across runs.
STATIC_NODES = [
    {"client-fingerprint": "chrome", "flow": "xtls-rprx-vision",
     "name": "JP-纯净-家宽-KDDI-113.154.67.10", "network": "tcp", "port": 23103,
     "reality-opts": {"public-key": "8DXCULqdASe-VnpQUvrlqiHUg6O272H0Xj3NUxmk1Qw", "short-id": "68fe8b46be07cec2"},
     "server": "216.144.233.50", "servername": "www.bing.com", "tls": True,
     "type": "vless", "udp": True, "uuid": "1b777abb-e104-408e-b2a0-db3a38f433e4"},
    {"client-fingerprint": "firefox", "flow": "xtls-rprx-vision",
     "name": "JP-纯净-家宽-SoftBank", "network": "tcp", "port": 443,
     "reality-opts": {"public-key": "xQ7dFzeZdkQcWLK9OOB-ukBxAyC188NknK2-V2aM0Ag", "short-id": "0d05a12379880183"},
     "server": "jp10.mtf.llc", "servername": "www.softbank.jp", "tls": True,
     "type": "vless", "udp": True, "uuid": "8d351be1-e2af-4d0d-84d2-0238b5c3382b"},
    {"name": "JP-纯净-家宽-SoftBank-xiaohe", "server": "126.25.69.241", "port": 2082,
     "udp": True, "type": "vmess", "uuid": "3b819471-cb38-41a8-ad11-81325bc16ee3",
     "alterId": 0, "cipher": "auto", "network": "ws",
     "ws-opts": {"path": "/3b819471-cb38-41a8-ad11-81325bc16ee3-vm", "headers": {"Host": "www.bing.com"}}},
]

OPENVPN_SOURCES = [
    ("https://cdn.jsdelivr.net/gh/xxl115/luban@main/vpngate-jp.yaml", 60),
    ("https://cdn.jsdelivr.net/gh/xxl115/luban@main/vpngate-jp-pool/config/jp-home-merge.yaml", 30),
    ("https://cdn.jsdelivr.net/gh/maryking520/vpngate-jp-sub@main/out/vpngate-jp.yaml", 60),
    ("https://cdn.jsdelivr.net/gh/xiaozeng2515/vpngate-jp-sub@main/sub.yaml", 60),
]

NONOVPN_SOURCES = [
    # (url, jp_only, prio, cap)
    ("https://cdn.jsdelivr.net/gh/cheshi888/freesub-v2@main/output/residential-by-country/clash-JP.yaml", True, 0, 40),
    ("https://cdn.jsdelivr.net/gh/lucas8864/freesub@main/output/residential-by-country/clash-JP.yaml", True, 0, 40),
    ("https://cdn.jsdelivr.net/gh/such757/freeip@main/output/residential-by-country/clash-JP.yaml", True, 0, 40),
    ("https://cdn.jsdelivr.net/gh/marvin2019/residential-sub@main/residential-clash.yaml", False, 0, 20),
    ("https://cdn.jsdelivr.net/gh/Au1rxx/free-vpn-subscriptions@main/output/by-country/clash-JP.yaml", True, 1, 90),
    ("https://cdn.jsdelivr.net/gh/cheshi888/freesub-v2@main/output/by-country/clash-JP.yaml", True, 1, 90),
    ("https://cdn.jsdelivr.net/gh/lucas8864/freesub@main/output/by-country/clash-JP.yaml", True, 1, 90),
    ("https://cdn.jsdelivr.net/gh/such757/freeip@main/output/by-country/clash-JP.yaml", True, 1, 90),
]

SR_TYPES = {"vmess", "vless", "trojan", "hysteria2", "anytls", "ss", "ssr", "tuic"}
JP_HINT = re.compile(r"(?:^|[^a-z0-9])(?:jp|jpn|japan)(?:[^a-z0-9]|$)|日本|东京|東京|tokyo|大阪|osaka|埼玉|saitama|🇯🇵", re.I)
RES_HINT = re.compile(r"家宽|家寬|住宅|residential|home|原生", re.I)
GENERATE_204 = "https://www.gstatic.com/generate_204"
ISP_MAP = [
    ("SoftBank", "SoftBank"), ("BIGLOBE", "BIGLOBE"), ("OCN", "OCN"), ("NTT", "NTT"),
    ("KDDI", "KDDI"), ("DOCOMO", "DOCOMO"), ("OPTAGE", "OPTAGE"), ("JCOM", "JCOM"),
    ("InfoSphere", "NTTPC"), ("Chubu", "Chubu"), ("AITAI", "AITAI"), ("Himawari", "Himawari"),
    ("DION", "DION"), ("NURO", "NURO"), ("Sony", "Sony"), ("Joetsu", "Joetsu"),
    ("ARTERIA", "ARTERIA"), ("Bibai", "Bibai"), ("TOKAI", "TOKAI"), ("USEN", "USEN"),
]


def log(msg):
    print(msg, flush=True)


def http_get(url, timeout=60, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (jp-clean-updater)"})
            with OPENER.open(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError("fetch failed: %s: %s" % (url, last))


def load_proxies(data, source):
    try:
        d = yaml.safe_load(data.decode("utf-8", "ignore"))
    except Exception as e:  # noqa: BLE001
        log("WARN yaml parse %s: %s" % (source, e))
        return []
    if not isinstance(d, dict):
        return []
    ps = d.get("proxies") or []
    return [p for p in ps if isinstance(p, dict)]


def proxy_key(p):
    t = str(p.get("type", "")).lower()
    if t == "openvpn":
        return (t, str(p.get("server")), int(p.get("port") or 0), str(p.get("proto", "")))
    return (t, str(p.get("server")), int(p.get("port") or 0),
            str(p.get("uuid") or p.get("password") or p.get("psk") or p.get("username") or ""))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Mihomo:
    def __init__(self, binary, workdir, cfg):
        self.binary = binary
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.cfg = cfg
        self.proc = None
        self.ctl = cfg["external-controller"]

    def _write(self):
        (self.workdir / "config.yaml").write_text(
            yaml.safe_dump(self.cfg, allow_unicode=True, sort_keys=False, width=100000), encoding="utf-8")

    def start(self):
        self._write()
        logf = open(self.workdir / "mihomo.log", "wb")
        self.proc = subprocess.Popen(
            [self.binary, "-d", str(self.workdir), "-f", str(self.workdir / "config.yaml")],
            stdout=logf, stderr=subprocess.STDOUT)
        deadline = time.time() + 30
        while time.time() < deadline:
            if self.proc.poll() is not None:
                txt = (self.workdir / "mihomo.log").read_text("utf-8", "ignore")[-3000:]
                raise RuntimeError("mihomo exited early: %s" % txt)
            try:
                urllib.request.urlopen("http://%s/proxies" % self.ctl, timeout=2).read()
                return
            except Exception:  # noqa: BLE001
                time.sleep(0.5)
        raise RuntimeError("mihomo API not ready")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def delay(self, name, timeout_ms=12000):
        url = ("http://%s/proxies/%s/delay?timeout=%d&url=%s" %
               (self.ctl, urllib.parse.quote(name, safe=""), timeout_ms,
                urllib.parse.quote(GENERATE_204, safe="")))
        try:
            with urllib.request.urlopen(url, timeout=timeout_ms / 1000.0 + 10) as r:
                return json.loads(r.read()).get("delay")
        except Exception:  # noqa: BLE001
            return None


def patch_front_dns(cfg):
    cfg["dns"] = {"enable": True, "nameserver": ["1.1.1.1", "8.8.8.8"],
                  "default-nameserver": ["1.1.1.1", "8.8.8.8"],
                  "proxy-server-nameserver": ["1.1.1.1", "8.8.8.8"]}


def test_fronts(mihomo_bin, workdir):
    ctl = free_port()
    mixed = free_port()
    cfg = {"mixed-port": mixed, "allow-lan": False, "mode": "rule", "log-level": "warning",
           "external-controller": "127.0.0.1:%d" % ctl,
           "proxies": [copy.deepcopy(f) for f in FRONT_NODES],
           "rules": ["MATCH,DIRECT"]}
    patch_front_dns(cfg)
    m = Mihomo(mihomo_bin, workdir, cfg)
    alive = {}
    try:
        m.start()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(m.delay, f["name"], 8000): f["name"] for f in FRONT_NODES}
            for fut in concurrent.futures.as_completed(futs):
                n = futs[fut]
                try:
                    d = fut.result()
                except Exception:  # noqa: BLE001
                    d = None
                log("FRONT %s delay=%s" % (n, d))
                if d:
                    alive[n] = d
    finally:
        m.stop()
    return alive


def test_candidates(mihomo_bin, workdir, cands, chain, delay_threads, purity_threads):
    ctl = free_port()
    mixed = free_port()
    proxies = [copy.deepcopy(f) for f in FRONT_NODES]
    listeners = []
    pmap = {}
    for i, c in enumerate(cands):
        p = copy.deepcopy(c["proxy"])
        p.pop("dialer-proxy", None)
        name = "T%04d" % i
        p["name"] = name
        c["testname"] = name
        if chain:
            p["dialer-proxy"] = "FRONT-AUTO"
        proxies.append(p)
        port = free_port()
        c["port"] = port
        pmap[port] = c
        listeners.append({"name": "in%d" % i, "type": "mixed", "port": port,
                          "listen": "127.0.0.1", "proxy": name})
    cfg = {"mixed-port": mixed, "allow-lan": False, "mode": "rule", "log-level": "warning",
           "external-controller": "127.0.0.1:%d" % ctl,
           "proxies": proxies,
           "proxy-groups": [{"name": "FRONT-AUTO", "type": "url-test",
                             "proxies": [f["name"] for f in FRONT_NODES],
                             "url": GENERATE_204, "interval": 60, "timeout": 5000}],
           "listeners": listeners,
           "rules": ["MATCH,DIRECT"]}
    patch_front_dns(cfg)
    m = Mihomo(mihomo_bin, workdir, cfg)
    results = {}

    def purity(c):
        px = "http://127.0.0.1:%d" % c["port"]
        op = urllib.request.build_opener(urllib.request.ProxyHandler({"http": px, "https": px}))
        last = None
        for attempt in range(3):
            try:
                req = urllib.request.Request("https://my.ippure.com/v1/info",
                                             headers={"User-Agent": "Mozilla/5.0"})
                with op.open(req, timeout=30) as r:
                    j = json.loads(r.read().decode("utf-8", "ignore"))
                if j.get("ip"):
                    return {"ip": j.get("ip"), "country": j.get("country"),
                            "as": j.get("asOrganization"), "res": j.get("isResidential"),
                            "broadcast": j.get("isBroadcast"), "fraud": j.get("fraudScore")}
                last = "no ip in response"
            except Exception as e:  # noqa: BLE001
                last = str(e)[:120]
            time.sleep(2 + attempt * 2)
        return {"error": last}

    try:
        m.start()
        alive = {}
        log("delay testing %d candidates (chain=%s, threads=%d)" % (len(cands), chain, delay_threads))
        with concurrent.futures.ThreadPoolExecutor(max_workers=delay_threads) as ex:
            futs = {ex.submit(m.delay, c["testname"], 12000): c for c in cands}
            for fut in concurrent.futures.as_completed(futs):
                c = futs[fut]
                try:
                    d = fut.result()
                except Exception:  # noqa: BLE001
                    d = None
                if d:
                    alive[c["testname"]] = (c, d)
        log("alive after delay: %d / %d" % (len(alive), len(cands)))
        log("purity testing %d alive nodes (threads=%d)" % (len(alive), purity_threads))
        with concurrent.futures.ThreadPoolExecutor(max_workers=purity_threads) as ex:
            futs = {ex.submit(purity, c): (c, d) for (c, d) in alive.values()}
            for fut in concurrent.futures.as_completed(futs):
                c, d = futs[fut]
                try:
                    pr = fut.result()
                except Exception as e:  # noqa: BLE001
                    pr = {"error": str(e)[:120]}
                r = {"delay": d}
                r.update(pr)
                results[c["testname"]] = r
                log("PURITY %-6s delay=%-5s %s" % (
                    c["testname"], d,
                    json.dumps(pr, ensure_ascii=False)))
    finally:
        m.stop()
    # attach results back to candidates
    for c in cands:
        r = results.get(c.get("testname"))
        c["result"] = r
    return results


def clean_result(r):
    if not r:
        return False
    return (r.get("country") == "Japan" and r.get("res") is True and
            r.get("broadcast") is False and isinstance(r.get("fraud"), (int, float)) and
            r["fraud"] <= 15 and r.get("ip"))


def isp_short(asorg):
    if not asorg:
        return "ISP"
    s = str(asorg)
    for k, v in ISP_MAP:
        if k.lower() in s.lower():
            return v
    m = re.match(r"[A-Za-z0-9]+", s)
    return m.group(0)[:14] if m else "ISP"


def fmt_name(prefix, idx, r):
    return "%s-%02d-%s-%s" % (prefix, idx, isp_short(r.get("as")), r.get("ip"))


def build_clean_outputs(clean, fronts, chain, date_str, outdir, meta_extra, sr_extra):
    """clean: list of dicts {proxy, result, testname, source} sorted; writes files."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    front_alive_names = [f["name"] for f in FRONT_NODES if f["name"] in fronts]

    # ---- jp-clean.yaml (Clash / mihomo) ----
    selected = []
    seen_ip = set()
    for item in clean:
        r = item["result"]
        if r.get("ip") in seen_ip:
            continue
        seen_ip.add(r.get("ip"))
        selected.append(item)
        if len(selected) >= 30:
            break
    jp_nodes = []
    for i, item in enumerate(selected, 1):
        p = copy.deepcopy(item["proxy"])
        p.pop("dialer-proxy", None)
        nm = fmt_name("JP-家宽", i, item["result"])
        p["name"] = nm
        if chain:
            p["dialer-proxy"] = "FRONT-AUTO"
        item["clash_name"] = nm
        jp_nodes.append(p)
    front_proxies = [copy.deepcopy(f) for f in FRONT_NODES]
    jp_names = [p["name"] for p in jp_nodes]
    fast_names = [p["name"] for p in jp_nodes]
    fast_names.sort(key=lambda n: next(
        (x["result"].get("delay") or 99999) for x in selected if x.get("clash_name") == n), reverse=False)
    del fast_names[12:]
    dns = {"enable": True, "nameserver": ["223.5.5.5", "119.29.29.29"],
           "default-nameserver": ["223.5.5.5", "119.29.29.29"],
           "enhanced-mode": "fake-ip", "fake-ip-range": "198.18.0.1/16"}
    groups = [
        {"name": "JP-Select", "type": "select", "proxies": ["JP-家宽-Auto", "JP-快速-Auto", "FRONT-AUTO", "DIRECT"] + jp_names},
        {"name": "JP-家宽-Auto", "type": "url-test", "proxies": jp_names, "url": GENERATE_204,
         "interval": 300, "timeout": 12000, "tolerance": 100, "lazy": False},
        {"name": "JP-快速-Auto", "type": "url-test", "proxies": fast_names, "url": GENERATE_204,
         "interval": 300, "timeout": 12000, "tolerance": 100, "lazy": False},
        {"name": "FRONT-AUTO", "type": "url-test", "proxies": [f["name"] for f in FRONT_NODES],
         "url": GENERATE_204, "interval": 120, "timeout": 5000, "tolerance": 100, "lazy": False},
    ]
    clash = {"mixed-port": 7890, "allow-lan": False, "mode": "rule", "log-level": "info",
             "ipv6": False, "dns": dns, "proxies": front_proxies + jp_nodes,
             "proxy-groups": groups,
             "rules": ["DOMAIN-SUFFIX,cn,DIRECT", "MATCH,JP-Select"]}
    save_yaml(outdir / "jp-clean.yaml", clash)
    save_yaml(outdir / ("jp-clean-%s.yaml" % date_str), clash)

    # ---- Shadowrocket: non-OpenVPN clean nodes + fast fallbacks ----
    sr_clean = [x for x in clean if str(x["proxy"].get("type", "")).lower() in SR_TYPES]
    sr_sel = []
    seen = set()
    for item in sr_clean:
        ip = item["result"].get("ip")
        if ip in seen:
            continue
        seen.add(ip)
        sr_sel.append(item)
        if len(sr_sel) >= 12:
            break
    sr_fast = []
    if len(sr_sel) < 3:
        for item in sr_extra:
            if str(item["proxy"].get("type", "")).lower() not in SR_TYPES:
                continue
            ip = item["result"].get("ip")
            if ip in seen:
                continue
            seen.add(ip)
            sr_fast.append(item)
            if len(sr_fast) >= 8:
                break
    sr_nodes = []
    proxies = []
    for i, item in enumerate(sr_sel, 1):
        r = item["result"]
        p = copy.deepcopy(item["proxy"])
        p.pop("dialer-proxy", None)
        nm = fmt_name("JP-SR-家宽", i, r)
        p["name"] = nm
        if chain:
            p["dialer-proxy"] = "FRONT-AUTO"
        item["sr_name"] = nm
        sr_nodes.append({"name": nm, "proxy": p, "result": r, "kind": "res"})
        proxies.append(p)
    for i, item in enumerate(sr_fast, 1):
        r = item["result"]
        p = copy.deepcopy(item["proxy"])
        p.pop("dialer-proxy", None)
        nm = fmt_name("JP-SR-备", i, r)
        p["name"] = nm
        if chain:
            p["dialer-proxy"] = "FRONT-AUTO"
        item["sr_name"] = nm
        sr_nodes.append({"name": nm, "proxy": p, "result": r, "kind": "fast"})
        proxies.append(p)
    res_names = [x["name"] for x in sr_nodes if x["kind"] == "res"]
    fast_sr_names = [x["name"] for x in sr_nodes if x["kind"] == "fast"]
    sr_groups = []
    sr_sel_members = []
    if res_names:
        sr_groups.append({"name": "SR-家宽-Auto", "type": "url-test", "proxies": res_names,
                          "url": GENERATE_204, "interval": 300, "timeout": 12000, "tolerance": 100, "lazy": False})
        sr_sel_members.append("SR-家宽-Auto")
    if fast_sr_names:
        sr_groups.append({"name": "SR-快速-Auto", "type": "url-test", "proxies": fast_sr_names,
                          "url": GENERATE_204, "interval": 300, "timeout": 12000, "tolerance": 100, "lazy": False})
        sr_sel_members.append("SR-快速-Auto")
    sr_sel_members += ["FRONT-AUTO", "DIRECT"] + [x["name"] for x in sr_nodes]
    sr_groups.insert(0, {"name": "SR-选择", "type": "select", "proxies": sr_sel_members})
    sr_groups.append({"name": "FRONT-AUTO", "type": "url-test", "proxies": [f["name"] for f in FRONT_NODES],
                      "url": GENERATE_204, "interval": 120, "timeout": 5000, "tolerance": 100, "lazy": False})
    sr_yaml = {"mixed-port": 7890, "allow-lan": False, "mode": "rule", "log-level": "info",
               "ipv6": False, "dns": dns, "proxies": front_proxies + proxies,
               "proxy-groups": sr_groups,
               "rules": ["DOMAIN-SUFFIX,cn,DIRECT", "MATCH,SR-选择"]}
    save_yaml(outdir / "jp-shadowrocket.yaml", sr_yaml)

    # ---- Shadowrocket URI list ----
    uris = []
    front_sr = [copy.deepcopy(f) for f in FRONT_NODES]
    for i, f in enumerate(front_sr, 1):
        f["name"] = "FRONT-hy2-%d" % i
        u = to_uri(f)
        if u:
            uris.append(u)
    for x in sr_nodes:
        x["proxy"]["name"] = x["name"]
        u = to_uri(x["proxy"])
        if u:
            uris.append(u)
    plain = "\n".join(uris) + ("\n" if uris else "")
    (outdir / "jp-shadowrocket-uris.txt").write_text(plain, encoding="utf-8")
    (outdir / "jp-shadowrocket.txt").write_text(
        base64.b64encode(plain.encode("utf-8")).decode() + "\n", encoding="utf-8")

    # ---- meta ----
    meta = {
        "generated_at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "date_shanghai": date_str,
        "chain_mode": chain,
        "fronts_alive": sorted(fronts.keys()),
        "counts": {"clean_total": len(clean), "clash_published": len(jp_nodes),
                   "sr_residential": len(sr_sel), "sr_fast": len(sr_fast)},
        "clash_nodes": [{"name": it["clash_name"], "ip": it["result"].get("ip"),
                         "isp": it["result"].get("as"), "fraud": it["result"].get("fraud"),
                         "delay": it["result"].get("delay"),
                         "type": it["proxy"].get("type")} for it in selected[:30]],
        "sr_nodes": [{"name": x["name"], "ip": x["result"].get("ip"),
                      "isp": x["result"].get("as"), "fraud": x["result"].get("fraud"),
                      "delay": x["result"].get("delay"), "kind": x["kind"]} for x in sr_nodes],
        "extra": meta_extra or {},
    }
    (outdir / "jp-clean-meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def save_yaml(path, obj):
    Path(path).write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False, width=100000), encoding="utf-8")


# ---------------- URI builders (Shadowrocket-compatible) ----------------

def q(s):
    return urllib.parse.quote(str(s), safe="")


def qname(s):
    return urllib.parse.quote(str(s), safe="")


def to_uri(p):
    t = str(p.get("type", "")).lower()
    name = p.get("name") or "node"
    try:
        if t == "vless":
            return uri_vless(p, name)
        if t == "vmess":
            return uri_vmess(p, name)
        if t == "trojan":
            return uri_trojan(p, name)
        if t == "hysteria2":
            return uri_hy2(p, name)
        if t == "anytls":
            return uri_anytls(p, name)
        if t == "ss":
            return uri_ss(p, name)
    except Exception as e:  # noqa: BLE001
        log("WARN uri %s %s: %s" % (t, name, e))
    return None


def uri_vless(p, name):
    params = [("encryption", "none")]
    net = p.get("network") or "tcp"
    if p.get("flow"):
        params.append(("flow", p["flow"]))
    ro = p.get("reality-opts") or {}
    tls = bool(p.get("tls"))
    if ro:
        sec = "reality"
    elif tls:
        sec = "tls"
    else:
        sec = "none"
    params.append(("security", sec))
    sni = p.get("servername") or p.get("sni") or p.get("server")
    if sec in ("tls", "reality") and sni:
        params.append(("sni", sni))
    if p.get("client-fingerprint"):
        params.append(("fp", p["client-fingerprint"]))
    if ro:
        if ro.get("public-key"):
            params.append(("pbk", ro["public-key"]))
        if ro.get("short-id"):
            params.append(("sid", ro["short-id"]))
    params.append(("type", net))
    if net == "ws":
        wo = p.get("ws-opts") or {}
        if wo.get("path"):
            params.append(("path", wo["path"]))
        host = (wo.get("headers") or {}).get("Host")
        if host:
            params.append(("host", host))
    elif net == "grpc":
        go = p.get("grpc-opts") or {}
        if go.get("grpc-service-name"):
            params.append(("serviceName", go["grpc-service-name"]))
    elif net == "httpupgrade":
        wo = p.get("ws-opts") or {}
        if wo.get("path"):
            params.append(("path", wo["path"]))
        host = (wo.get("headers") or {}).get("Host")
        if host:
            params.append(("host", host))
    if p.get("alpn"):
        params.append(("alpn", ",".join(p["alpn"])))
    if p.get("skip-cert-verify"):
        params.append(("allowInsecure", "1"))
    if p.get("packet-encoding"):
        params.append(("packetEncoding", p["packet-encoding"]))
    qs = "&".join("%s=%s" % (k, q(v)) for k, v in params)
    return "vless://%s@%s:%s?%s#%s" % (q(p["uuid"]), p["server"], p["port"], qs, qname(name))


def uri_vmess(p, name):
    wo = p.get("ws-opts") or {}
    host = (wo.get("headers") or {}).get("Host") or ""
    path = wo.get("path") or ""
    net = p.get("network") or "tcp"
    go = p.get("grpc-opts") or {}
    obj = {
        "v": "2", "ps": name, "add": p["server"], "port": str(p["port"]),
        "id": p["uuid"], "aid": str(p.get("alterId", 0)), "scy": p.get("cipher") or "auto",
        "net": net, "type": "none", "host": host,
        "path": (go.get("grpc-service-name") if net == "grpc" else path) or "",
        "tls": "tls" if p.get("tls") else "", "sni": p.get("servername") or p.get("sni") or "",
        "alpn": ",".join(p.get("alpn") or []), "fp": p.get("client-fingerprint") or "",
    }
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return "vmess://" + base64.b64encode(raw.encode("utf-8")).decode()


def uri_trojan(p, name):
    params = []
    if p.get("sni") or p.get("servername"):
        params.append(("sni", p.get("sni") or p.get("servername")))
    if p.get("alpn"):
        params.append(("alpn", ",".join(p["alpn"])))
    if p.get("skip-cert-verify"):
        params.append(("allowInsecure", "1"))
    if p.get("client-fingerprint"):
        params.append(("fp", p["client-fingerprint"]))
    params.append(("type", p.get("network") or "tcp"))
    if p.get("network") == "ws":
        wo = p.get("ws-opts") or {}
        if wo.get("path"):
            params.append(("path", wo["path"]))
        host = (wo.get("headers") or {}).get("Host")
        if host:
            params.append(("host", host))
    qs = "&".join("%s=%s" % (k, q(v)) for k, v in params)
    return "trojan://%s@%s:%s?%s#%s" % (q(p["password"]), p["server"], p["port"], qs, qname(name))


def uri_hy2(p, name):
    params = []
    sni = p.get("sni") or p.get("servername")
    if sni:
        params.append(("sni", sni))
    if p.get("skip-cert-verify"):
        params.append(("insecure", "1"))
    if p.get("alpn"):
        params.append(("alpn", ",".join(p["alpn"])))
    if p.get("obfs"):
        params.append(("obfs", p["obfs"]))
        if p.get("obfs-password"):
            params.append(("obfs-password", p["obfs-password"]))
    if p.get("up"):
        params.append(("up", p["up"]))
    if p.get("down"):
        params.append(("down", p["down"]))
    qs = "&".join("%s=%s" % (k, q(v)) for k, v in params)
    return "hysteria2://%s@%s:%s?%s#%s" % (q(p.get("password", "")), p["server"], p["port"], qs, qname(name))


def uri_anytls(p, name):
    params = []
    sni = p.get("sni") or p.get("servername")
    if sni:
        params.append(("sni", sni))
    if p.get("skip-cert-verify"):
        params.append(("insecure", "1"))
    if p.get("alpn"):
        params.append(("alpn", ",".join(p["alpn"])))
    if p.get("client-fingerprint"):
        params.append(("fp", p["client-fingerprint"]))
    qs = "&".join("%s=%s" % (k, q(v)) for k, v in params)
    return "anytls://%s@%s:%s?%s#%s" % (q(p.get("password", "")), p["server"], p["port"], qs, qname(name))


def uri_ss(p, name):
    method = p.get("cipher") or p.get("method")
    userinfo = base64.b64encode(("%s:%s" % (method, p.get("password", ""))).encode()).decode()
    s = "ss://%s@%s:%s" % (userinfo, p["server"], p["port"])
    plugin = p.get("plugin")
    if plugin:
        opts = p.get("plugin-opts") or {}
        parts = [plugin]
        for k, v in opts.items():
            if isinstance(v, bool):
                if v:
                    parts.append(k)
            else:
                parts.append("%s=%s" % (k, v))
        s += "/?plugin=%s" % q(";".join(parts))
    return s + "#" + qname(name)


# ---------------- main ----------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default=str(ROOT))
    ap.add_argument("--mihomo", default=os.environ.get("MIHOMO_BIN", str(ROOT / "bin" / "mihomo")))
    ap.add_argument("--max-openvpn", type=int, default=120)
    ap.add_argument("--max-sr", type=int, default=160)
    ap.add_argument("--delay-threads", type=int, default=10)
    ap.add_argument("--purity-threads", type=int, default=8)
    ap.add_argument("--min-clean", type=int, default=5)
    ap.add_argument("--skip-vpngate", action="store_true")
    args = ap.parse_args()

    date_str = (datetime.datetime.utcnow() + datetime.timedelta(hours=8)).strftime("%Y-%m-%d")
    BUILD.mkdir(exist_ok=True)
    meta_extra = {"errors": []}

    # 1) collect candidates
    openvpn_items = []
    nonovpn_items = []
    seen = set()

    def add_item(p, source, prio, kind):
        if not isinstance(p, dict):
            return
        t = str(p.get("type", "")).lower()
        if not p.get("server") or not p.get("port"):
            return
        k = proxy_key(p)
        if k in seen:
            return
        seen.add(k)
        item = {"proxy": copy.deepcopy(p), "source": source, "prio": prio}
        if kind == "openvpn" or t == "openvpn":
            if t == "openvpn":
                openvpn_items.append(item)
        elif t in SR_TYPES:
            nonovpn_items.append(item)

    for p in STATIC_NODES:
        add_item(p, "static", 0, "sr")

    # 1a) VPN Gate CSV -> builder
    if not args.skip_vpngate:
        try:
            csv_bytes = http_get("https://www.vpngate.net/api/iphone/", timeout=40, retries=3)
            csvp = BUILD / "vpngate.csv"
            csvp.write_bytes(csv_bytes)
            out = BUILD / "vpngate-jp.yaml"
            env = os.environ.copy()
            env["VPNGATE_IP_CHECK"] = "0"  # purity is tested later through mihomo
            r = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "vpngate_build.py"),
                 "--csv", str(csvp), "--country", "JP", "--top-n", "80",
                 "--min-main", "1", "--tcp-only", "--no-ur", "--out", str(out)],
                capture_output=True, text=True, timeout=240, env=env)
            if r.returncode != 0:
                log("WARN vpngate builder rc=%s: %s" % (r.returncode, r.stderr[-400:]))
            else:
                for p in load_proxies(out.read_bytes(), "vpngate"):
                    add_item(p, "vpngate", 0, "openvpn")
                log("vpngate builder ok: %d candidates" % len(openvpn_items))
        except Exception as e:  # noqa: BLE001
            log("WARN vpngate csv/builder: %s" % e)
            meta_extra["errors"].append("vpngate: %s" % str(e)[:150])

    # 1b) openvpn yaml sources
    for idx, (url, cap) in enumerate(OPENVPN_SOURCES, 1):
        try:
            data = http_get(url, timeout=60)
            n = 0
            for p in load_proxies(data, url):
                if str(p.get("type", "")).lower() != "openvpn":
                    continue
                before = len(openvpn_items)
                add_item(p, url.split("/gh/")[-1].split("@")[0], idx, "openvpn")
                if len(openvpn_items) > before:
                    n += 1
                if n >= cap:
                    break
            log("openvpn source %d: +%d" % (idx, n))
        except Exception as e:  # noqa: BLE001
            log("WARN openvpn source %s: %s" % (url, e))
            meta_extra["errors"].append(url[-60:])

    # 1c) non-openvpn yaml sources
    for url, jp_only, prio, cap in NONOVPN_SOURCES:
        try:
            data = http_get(url, timeout=60)
            n = 0
            for p in load_proxies(data, url):
                t = str(p.get("type", "")).lower()
                if t not in SR_TYPES:
                    continue
                name = str(p.get("name") or "")
                if not jp_only and not JP_HINT.search(name):
                    continue
                before = len(nonovpn_items)
                add_item(p, url.split("/gh/")[-1].split("@")[0], prio, "sr")
                if len(nonovpn_items) > before:
                    n += 1
                if n >= cap:
                    break
            log("sr source +%d: %s" % (n, url[-70:]))
        except Exception as e:  # noqa: BLE001
            log("WARN sr source %s: %s" % (url, e))
            meta_extra["errors"].append(url[-60:])

    openvpn_items.sort(key=lambda x: x["prio"])
    nonovpn_items.sort(key=lambda x: (x["prio"], 0 if RES_HINT.search(str(x["proxy"].get("name") or "")) else 1))

    but_not_sr = []
    # include remaining openvpn candidates in matching limits
    openvpn_items = openvpn_items[:args.max_openvpn]
    nonovpn_items = nonovpn_items[:args.max_sr]
    cands = []
    for it in openvpn_items:
        it["kind"] = "openvpn"
        cands.append(it)
    for it in nonovpn_items:
        it["kind"] = "sr"
        cands.append(it)
    log("candidates: openvpn=%d sr=%d total=%d" % (len(openvpn_items), len(nonovpn_items), len(cands)))
    if not cands:
        log("ERROR no candidates")
        return 2

    mihomo = args.mihomo
    if not Path(mihomo).exists():
        log("ERROR mihomo not found: %s" % mihomo)
        return 2

    # 2) fronts
    fronts = test_fronts(mihomo, BUILD / "mihomo-fronts")
    chain = bool(fronts)
    log("fronts alive: %s chain=%s" % (sorted(fronts.keys()), chain))

    # 3) test candidates
    work = BUILD / "mihomo-test"
    if work.exists():
        for f in work.glob("*"):
            try:
                f.unlink()
            except Exception:  # noqa: BLE001
                pass
    test_candidates(mihomo, work, cands, chain, args.delay_threads, args.purity_threads)

    # 4) evaluate
    clean = [c for c in cands if clean_result(c.get("result"))]
    clean.sort(key=lambda c: (c["result"].get("fraud", 99), c["result"].get("delay") or 99999))
    extra = []
    for c in cands:
        r = c.get("result") or {}
        if (not clean_result(r) and r.get("country") == "Japan" and
                str(c["proxy"].get("type", "")).lower() in SR_TYPES and
                isinstance(r.get("fraud"), (int, float)) and r.get("ip")):
            extra.append(c)
    extra.sort(key=lambda c: (c["result"].get("fraud", 99), c["result"].get("delay") or 99999))

    log("clean=%d fast=%d" % (len(clean), len(extra)))
    for c in clean:
        r = c["result"]
        log("CLEAN %-9s %-12s %-24s fraud=%-3s delay=%-5s %s" % (
            str(c["proxy"].get("type")), r.get("ip"), str(r.get("as"))[:24], r.get("fraud"),
            r.get("delay"), str(c["proxy"].get("name"))[:40]))

    if len(clean) < args.min_clean:
        log("ERROR not enough clean nodes (%d < %d); keeping previous files" % (len(clean), args.min_clean))
        return 3

    meta = build_clean_outputs(clean, fronts, chain, date_str, args.outdir, meta_extra, extra)
    log("DONE clean=%d clash=%d sr=%d fast=%d" % (
        meta["counts"]["clean_total"], meta["counts"]["clash_published"],
        meta["counts"]["sr_residential"], meta["counts"]["sr_fast"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
