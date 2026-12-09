# -*- coding: utf-8 -*-
"""
Campus auto connect - Emergency Management University / Unicom / Windows
Default WiFi: 10010-8C-317 | Account: phone number + password
Password is never hardcoded; user types it locally, DPAPI-encrypted.
Stdlib only, Python 3.8+
"""
import os, sys, json, time, re, threading, subprocess
import urllib.request, urllib.parse, urllib.error
import http.cookiejar
from html.parser import HTMLParser

DEFAULT_SSID = "10010-8C-317"
APP_NAME = "CampusAutoConnect"
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
CHECK_URLS = [
    "http://connect.rom.miui.com/generate_204",
    "http://www.msftconnecttest.com/connecttest.txt",
    "http://connectivitycheck.gstatic.com/generate_204",
]

def dpapi_encrypt(text):
    if not text:
        return ""
    try:
        import ctypes, ctypes.wintypes, base64
        class BLOB(ctypes.Structure):
            _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
        data = text.encode("utf-8")
        buf = ctypes.create_string_buffer(data, len(data))
        inb = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        outb = BLOB()
        if ctypes.windll.crypt32.CryptProtectData(ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(outb)):
            out = ctypes.string_at(outb.pbData, outb.cbData)
            ctypes.windll.kernel32.LocalFree(outb.pbData)
            return "dpapi:" + base64.b64encode(out).decode()
    except Exception:
        pass
    import base64
    return "b64:" + base64.b64encode(text.encode("utf-8")).decode()

def dpapi_decrypt(token):
    if not token:
        return ""
    try:
        import base64
        if token.startswith("dpapi:"):
            import ctypes, ctypes.wintypes
            class BLOB(ctypes.Structure):
                _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
            raw = base64.b64decode(token[6:])
            buf = ctypes.create_string_buffer(raw, len(raw))
            inb = BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
            outb = BLOB()
            if ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(outb)):
                out = ctypes.string_at(outb.pbData, outb.cbData)
                ctypes.windll.kernel32.LocalFree(outb.pbData)
                return out.decode("utf-8", "ignore")
            return ""
        if token.startswith("b64:"):
            return base64.b64decode(token[4:]).decode("utf-8", "ignore")
    except Exception:
        return ""
    return token

def load_config():
    cfg = {"ssid": DEFAULT_SSID, "phone": "", "password_enc": "", "operator": "unicom", "portal_url": "", "check_interval": 20, "auto_start": False}
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    return cfg

def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

def run_cmd(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        return None

def current_ssid():
    r = run_cmd(["netsh", "wlan", "show", "interfaces"])
    if r and r.stdout:
        m = re.search(r"^\s*SSID\s*:\s*(.+)$", r.stdout, re.M)
        if m:
            return m.group(1).strip()
    return ""

def connect_wifi(ssid, log):
    if current_ssid() == ssid:
        log("已连接 WiFi：" + ssid)
        return True
    log("正在连接 WiFi：" + ssid)
    run_cmd(["netsh", "wlan", "connect", "name=" + ssid, "ssid=" + ssid])
    time.sleep(4)
    if current_ssid() == ssid:
        log("WiFi 连接成功")
        return True
    log("提示：第一次请先在 Windows 里手动连一次这个 WiFi 并勾选自动连接，之后才能自动重连。")
    return False

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def check_internet(log):
    for url in CHECK_URLS:
        try:
            opener = urllib.request.build_opener(NoRedirect)
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            try:
                resp = opener.open(req, timeout=6)
                body = resp.read().decode("utf-8", "ignore")
                if resp.status == 204 or "Microsoft Connect Test" in body:
                    return True, ""
            except urllib.error.HTTPError as e:
                if e.code in (301, 302, 303, 307, 308):
                    loc = e.headers.get("Location", "")
                    if loc:
                        return False, loc
            except Exception:
                continue
        except Exception:
            continue
    return False, ""

class FormParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms = []
        self._cur = None
    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == "form":
            self._cur = {"action": d.get("action", ""), "method": d.get("method", "post").lower(), "fields": {}, "types": {}}
        elif tag in ("input", "select", "textarea") and self._cur is not None:
            name = d.get("name") or d.get("id") or ""
            if name:
                self._cur["fields"][name] = d.get("value", "") or ""
                self._cur["types"][name] = d.get("type", tag)
    def handle_endtag(self, tag):
        if tag == "form" and self._cur:
            self.forms.append(self._cur)
            self._cur = None

OPERATOR_VALUES = {
    "中国联通": ["unicom", "中国联通", "liantong"],
    "中国移动": ["mobile", "中国移动", "cmcc"],
    "中国电信": ["telecom", "中国电信", "ct"],
    "校园网": ["campus", "校园网", "school"],
}

def try_eportal_login(portal_url, phone, password, operator, log):
    if "eportal" not in portal_url.lower():
        return False
    parsed = urllib.parse.urlparse(portal_url)
    prefix = portal_url.split("eportal")[0] + "eportal"
    api = prefix.rstrip("/") + "/InterFace.do?method=login"
    vals = OPERATOR_VALUES.get(operator, [])
    data = {"userId": phone, "password": password, "service": vals[0] if vals else "", "queryString": parsed.query, "operatorPwd": "", "operatorUserId": "", "validcode": "", "passwordEncrypt": "false"}
    try:
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        req = urllib.request.Request(api, data=urllib.parse.urlencode(data).encode(), headers={"User-Agent": "Mozilla/5.0", "Referer": portal_url})
        txt = opener.open(req, timeout=10).read().decode("utf-8", "ignore")
        log("ePortal 返回：" + txt[:200])
        return "success" in txt.lower()
    except Exception as e:
        log("ePortal 登录失败：" + str(e))
        return False

def try_form_login(portal_url, phone, password, operator, log):
    try:
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        req = urllib.request.Request(portal_url, headers={"User-Agent": "Mozilla/5.0"})
        html = opener.open(req, timeout=10).read().decode("utf-8", "ignore")
    except Exception as e:
        log("打不开认证页：" + str(e))
        return False
    parser = FormParser()
    try:
        parser.feed(html)
    except Exception:
        pass
    if not parser.forms:
        log("认证页里没找到登录表单，可能是 JS 页面。请把浏览器登录页地址填到软件里再试。")
        return False
    form = None
    for f in parser.forms:
        if any(t == "password" for t in f.get("types", {}).values()):
            form = f
            break
    form = form or parser.forms[0]
    fields = dict(form["fields"])
    types = form.get("types", {})
    user_key = None
    pwd_key = None
    for k, t in types.items():
        lk = k.lower()
        if t == "password":
            pwd_key = k
        elif any(x in lk for x in ("user", "account", "phone", "mobile", "username", "userid", "name", "tel")):
            if user_key is None:
                user_key = k
    if user_key is None and fields:
        user_key = list(fields.keys())[0]
    if user_key:
        fields[user_key] = phone
    if pwd_key:
        fields[pwd_key] = password
    else:
        fields["password"] = password
    for k in list(fields.keys()):
        if any(x in k.lower() for x in ("service", "operator", "isp", "domain", "carrier")):
            vals = OPERATOR_VALUES.get(operator, [])
            if vals:
                fields[k] = vals[0]
    action = urllib.parse.urljoin(portal_url, form["action"] or portal_url)
    try:
        data = urllib.parse.urlencode(fields).encode()
        if form["method"] == "get":
            action = action + ("&" if "?" in action else "?") + data.decode()
            r = opener.open(urllib.request.Request(action, headers={"User-Agent": "Mozilla/5.0"}), timeout=10)
        else:
            r = opener.open(urllib.request.Request(action, data=data, headers={"User-Agent": "Mozilla/5.0", "Referer": portal_url}), timeout=10)
        txt = r.read().decode("utf-8", "ignore")
        log("表单登录已提交，返回：" + txt[:200])
        return True
    except Exception as e:
        log("表单登录失败：" + str(e))
        return False

def do_login(cfg, log):
    phone = cfg.get("phone", "").strip()
    password = dpapi_decrypt(cfg.get("password_enc", ""))
    if not phone or not password:
        log("还没填手机号/密码，请在软件里填好并点保存设置。")
        return False
    online, portal = check_internet(log)
    if online:
        log("已经能上网，无需登录。")
        return True
    portal = cfg.get("portal_url", "").strip() or portal
    if not portal:
        log("没有发现认证页跳转。连上 WiFi 后先用浏览器打开一次登录页，把地址复制到软件的认证页地址里保存，再点立即登录。")
        return False
    log("认证页：" + portal)
    if not try_eportal_login(portal, phone, password, cfg.get("operator_label", "中国联通"), log):
        try_form_login(portal, phone, password, cfg.get("operator_label", "中国联通"), log)
    time.sleep(3)
    online, _ = check_internet(log)
    log("登录后检测：已能上网" if online else "登录后检测：还不能上网，请看上方返回信息。")
    return online

def set_autostart(enable):
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
        if enable:
            if getattr(sys, "frozen", False):
                cmd = '"' + sys.executable + '" --minimized'
            else:
                cmd = '"' + sys.executable + '" "' + os.path.abspath(__file__) + '" --minimized'
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass
        winreg.CloseKey(key)
        return True
    except Exception:
        return False

class Guard:
    def __init__(self, cfg, log):
        self.cfg = cfg
        self.log = log
        self.stop_event = threading.Event()
        self.thread = None
    def loop(self):
        while not self.stop_event.is_set():
            try:
                connect_wifi(self.cfg.get("ssid", DEFAULT_SSID), self.log)
                online, portal = check_internet(self.log)
                if online:
                    self.log("状态：已联网")
                else:
                    self.log("状态：未联网，尝试自动登录...")
                    do_login(self.cfg, self.log)
            except Exception as e:
                self.log("守护出错：" + str(e))
            self.stop_event.wait(int(self.cfg.get("check_interval", 20)))
    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()
    def stop(self):
        self.stop_event.set()

def main():
    import tkinter as tk
    from tkinter import ttk, messagebox
    cfg = load_config()
    root = tk.Tk()
    root.title("校园网自动连接 - 应急管理大学·联通")
    root.geometry("560x620")
    frm = ttk.Frame(root, padding=12)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text="校园网自动连接", font=("Microsoft YaHei", 15, "bold")).pack(anchor="w")
    ttk.Label(frm, text="应急管理大学 · 中国联通 · Windows").pack(anchor="w", pady=(0, 8))
    def row(label):
        f = ttk.Frame(frm)
        f.pack(fill="x", pady=3)
        ttk.Label(f, text=label, width=14).pack(side="left")
        return f
    ssid_v = tk.StringVar(value=cfg.get("ssid", DEFAULT_SSID))
    ttk.Entry(row("WiFi 名称:"), textvariable=ssid_v).pack(side="left", fill="x", expand=True)
    phone_v = tk.StringVar(value=cfg.get("phone", ""))
    ttk.Entry(row("手机号(账号):"), textvariable=phone_v).pack(side="left", fill="x", expand=True)
    pwd_v = tk.StringVar(value=dpapi_decrypt(cfg.get("password_enc", "")))
    ttk.Entry(row("密码:"), textvariable=pwd_v, show="*").pack(side="left", fill="x", expand=True)
    op_v = tk.StringVar(value=cfg.get("operator_label", "中国联通"))
    ttk.Combobox(row("运营商:"), textvariable=op_v, values=list(OPERATOR_VALUES.keys()), state="readonly").pack(side="left", fill="x", expand=True)
    portal_v = tk.StringVar(value=cfg.get("portal_url", ""))
    ttk.Entry(row("认证页地址:"), textvariable=portal_v).pack(side="left", fill="x", expand=True)
    ttk.Label(frm, text="认证页地址可留空（自动发现）。连不上时：浏览器手动打开一次登录页，把地址栏网址粘到这里。", wraplength=520, foreground="#666").pack(anchor="w", pady=2)
    auto_v = tk.BooleanVar(value=cfg.get("auto_start", False))
    ttk.Checkbutton(frm, text="开机自动启动本软件", variable=auto_v).pack(anchor="w", pady=4)
    log_box = tk.Text(frm, height=13, wrap="word")
    log_box.pack(fill="both", expand=True, pady=6)
    def log(msg):
        def _():
            log_box.insert("end", "[" + time.strftime("%H:%M:%S") + "] " + msg + "\n")
            log_box.see("end")
        root.after(0, _)
    guard = Guard(cfg, log)
    def collect():
        cfg.update({"ssid": ssid_v.get().strip() or DEFAULT_SSID, "phone": phone_v.get().strip(), "password_enc": dpapi_encrypt(pwd_v.get()), "operator_label": op_v.get(), "portal_url": portal_v.get().strip(), "auto_start": auto_v.get()})
        return cfg
    def on_save():
        collect()
        save_config(cfg)
        set_autostart(auto_v.get())
        messagebox.showinfo("已保存", "设置已保存在本机 config.json，密码已加密，不会上传。")
        log("设置已保存（本机）。")
    def on_once():
        collect()
        def work():
            connect_wifi(cfg.get("ssid", DEFAULT_SSID), log)
            do_login(cfg, log)
        threading.Thread(target=work, daemon=True).start()
    def on_start():
        collect()
        guard.start()
        log("自动守护已开始：掉线会自动重连+登录")
    btns = ttk.Frame(frm)
    btns.pack(fill="x")
    ttk.Button(btns, text="保存设置", command=on_save).pack(side="left", padx=3)
    ttk.Button(btns, text="立即连接并登录", command=on_once).pack(side="left", padx=3)
    ttk.Button(btns, text="开始自动守护", command=on_start).pack(side="left", padx=3)
    ttk.Button(btns, text="停止守护", command=lambda: (guard.stop(), log("自动守护已停止"))).pack(side="left", padx=3)
    ttk.Label(frm, text="使用顺序：1) 先在 Windows 里手动连一次上面的 WiFi  2) 填手机号+密码，点保存  3) 点开始自动守护", wraplength=520).pack(anchor="w", pady=6)
    if "--minimized" in sys.argv:
        root.iconify()
    if cfg.get("phone"):
        guard.start()
        log("已自动开始守护。")
    root.mainloop()

if __name__ == "__main__":
    if "--once" in sys.argv:
        _cfg = load_config()
        _log = lambda m: print(m, flush=True)
        connect_wifi(_cfg.get("ssid", DEFAULT_SSID), _log)
        do_login(_cfg, _log)
    else:
        main()
