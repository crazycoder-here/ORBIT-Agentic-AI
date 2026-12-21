"""ORBIT phone bridge — apni alag process. ORBIT ise ready hone ke BAAD
detached chalata hai; ye mare to ORBIT ko kuch nahi hota (isolation).
Kaam: Linphone daemon ko Opus-only (wideband) config ke saath register
rakhna, malik ki call uthana, aur call ki haalat
ORBIT_Data/phone_bridge_state.json me likhna — taaki ORBIT call ke dauraan
apna mic/speaker virtual cable par le jaye.
Is raste me Presence Gate bilkul nahi hai: call ki awaaz seedhi jaati hai.
Awaaz: Opus/G.722 wideband hi chalega; 8kHz wale PCMU/PCMA/G.729 band.
"""
import json, os, re, subprocess, sys, time
from pathlib import Path

def _load_env():
    for d in (Path(__file__).parent, Path.cwd()):
        f = d / ".env"
        if f.exists():
            for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
                m = re.match(r"\s*([A-Z_]+)\s*=\s*(.*)\s*$", line)
                if m and m.group(1) not in os.environ:
                    os.environ[m.group(1)] = m.group(2).strip().strip('"').strip("'")
            break
_load_env()

DATA = Path(os.environ.get("ORBIT_DATA", r"C:\Users\mukul\ORBIT_Data"))
STATE = DATA / "phone_bridge_state.json"
PIDF = DATA / "phone_bridge.pid"
LOGF = DATA / "phone_bridge_daemon.log"
DOMAIN = os.environ.get("PHONE_SIP_DOMAIN", "sip.linphone.org")
USER = os.environ.get("PHONE_SIP_USER", "")
PASS = os.environ.get("PHONE_SIP_PASSWORD", "")
OWNER = os.environ.get("PHONE_OWNER_USER", "")
PIPE = "orbit_phone_bridge"          # daemon ki pipe — linphonecsh bhi yahi naam use karega
WIDE = {"opus", "g722"}              # 16kHz+ — sirf ye an
NARROW = {"pcmu", "pcma", "g729"}    # 8kHz — ye band

def write_state(**kw):
    kw["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(kw, indent=1), encoding="utf-8")
        tmp.replace(STATE)
    except OSError:
        pass

def find_daemon():
    """linphoned.exe / linphone-daemon.exe dhoondo. None = nahi mila."""
    env = os.environ.get("LINPHONED_PATH", "")
    cands = [Path(env)] if env else []
    for base in (r"C:\Program Files\Linphone\bin", r"C:\Program Files (x86)\Linphone\bin",
                 r"C:\Program Files\Linphone", r"C:\Program Files (x86)\Linphone"):
        for name in ("linphone-daemon.exe", "linphoned.exe"):
            cands.append(Path(base) / name)
    for c in cands:
        if c and c.exists():
            return c
    return None

def find_sh(daemon):
    """linphonecsh.exe — daemon ko command bhejne wala saathi."""
    if daemon:
        sh = daemon.parent / "linphonecsh.exe"
        if sh.exists():
            return sh
    return None

def find_config():
    env = os.environ.get("PHONE_RC", "")
    if env and Path(env).exists():
        return Path(env)
    local = os.environ.get("LOCALAPPDATA", "")
    p = Path(local) / "linphone" / "linphonerc" if local else None
    if p and p.exists():
        return p
    return p or Path.home() / ".linphonerc"

# ---------- linphonerc sampadan (shudh string kaam; selftest yahi jaanchta hai) ----------

def _section(text, name):
    m = re.search(r"\[" + re.escape(name) + r"\]\n(.*?)(?=\n\[|\Z)", text, re.S)
    return m

def _set_key(body, key, val):
    if re.search(r"(?m)^" + re.escape(key) + r"=", body):
        return re.sub(r"(?m)^" + re.escape(key) + r"=.*$", key + "=" + val, body)
    return key + "=" + val + "\n" + body

def _put_section(text, name, keys):
    body = "".join(k + "=" + v + "\n" for k, v in keys)
    m = _section(text, name)
    if m:
        return text[:m.start(1)] + body + text[m.end(1):]
    return text.rstrip() + "\n\n[" + name + "]\n" + body

CABLE_IN = os.environ.get("PHONE_PLAYBACK_DEVICE", "CABLE Input (VB-Audio Virtual Cable)")
CABLE_OUT = os.environ.get("PHONE_CAPTURE_DEVICE", "CABLE Output (VB-Audio Virtual Cable)")

def edit_config(text, user, password, domain):
    """Account bandho + wideband-only codec + cable devices.
    User/password khaali ho to maujood account chheda nahi jata —
    Linphone GUI ka saved login (ha1/passwd) jaisa hai waisa chalega.
    Password kabhi return/print nahi hota."""
    if user:
        text = _put_section(text, "proxy_0", [
            ("reg_proxy", "<sip:" + domain + ";transport=udp>"),
            ("reg_identity", "sip:" + user + "@" + domain),
            ("reg_expires", "3600"), ("reg_sendregister", "1")])
    if password:
        text = _put_section(text, "auth_info_0", [
            ("username", user), ("passwd", password), ("realm", domain),
            ("domain", domain), ("algorithm", "MD5")])
    if _section(text, "proxy_0") and not _section(text, "sip"):
        text = text.rstrip() + "\n\n[sip]\ndefault_proxy=0\n"
    found = False
    def flip(m):
        nonlocal found
        found = True
        head, body = m.group(1), m.group(2)
        mm = re.search(r"(?m)^mime=(\S+)", body)
        if mm:
            mime = mm.group(1).lower()
            if mime in WIDE:
                body = _set_key(body, "enabled", "1")
            elif mime in NARROW:
                body = _set_key(body, "enabled", "0")
        return head + body
    text = re.sub(r"(\[audio_codec_\d+\]\n)(.*?)(?=\n\[|\Z)", flip, text, flags=re.S)
    if not found:
        text = text.rstrip() + (
            "\n\n[audio_codec_0]\nmime=opus\nrate=48000\nchannels=1\nenabled=1\n"
            "[audio_codec_1]\nmime=PCMU\nrate=8000\nchannels=1\nenabled=0\n"
            "[audio_codec_2]\nmime=PCMA\nrate=8000\nchannels=1\nenabled=0\n")
    m = _section(text, "sound")
    body = m.group(1) if m else ""
    for key, dev in (("capture_dev_id", CABLE_OUT), ("playback_dev_id", CABLE_IN)):
        km = re.search(r"(?m)^" + key + r"=(.*)$", body)
        if not km or "cable" not in km.group(1).lower():
            body = _set_key(body, key, dev)
    if m:
        text = text[:m.start(1)] + body + text[m.end(1):]
    else:
        text = text.rstrip() + "\n\n[sound]\n" + body
    return text

def sound_warnings(text):
    """Cable devices GUI se set hote hain (pakke ID wahi likhta hai);
    bridge sirf jaanchta hai ki [sound] me CABLE ab bhi hai ya nahi."""
    m = _section(text, "sound")
    if not m:
        return ["sound section nahi mila"]
    body = m.group(1)
    warns = []
    for key in ("capture_dev_id", "playback_dev_id"):
        km = re.search(r"(?m)^" + key + r"=(.*)$", body)
        if not km or "cable" not in km.group(1).lower():
            warns.append(key + " cable par nahi hai")
    return warns

CALL_PATTERNS = [  # daemon/'calls' output ke jaane-maane shabd — site par asal output se milana wiring ka hissa hai
    (r"StreamsRunning|Connected|InCall", "in_call"),
    (r"IncomingReceived|Ringing|Incoming", "ringing"),
    (r"End|Released|Terminated", "ended"),
]

def parse_calls(output):
    """linphonecsh 'calls' output se (haalat, caller_user) nikalo."""
    if not output:
        return None, None
    state = None
    for pat, name in CALL_PATTERNS:
        if re.search(pat, output):
            state = name
            break
    m = re.search(r"sip:([\w.\-]+)@", output)
    return state, (m.group(1) if m else None)

# ---------- daemon chalana ----------

class Bridge:
    def __init__(self):
        self.daemon = find_daemon()
        self.sh = find_sh(self.daemon)
        self.cfg = find_config()
        self.proc = None
        self.logbuf = ""
        self.auto_answer = True
        self.restarts = []
        self.in_call = False
        self.ring_since = None

    def sh_cmd(self, *words):
        if not self.sh:
            return ""
        joined = " ".join(words)
        for args in ((str(self.sh), "--pipe", PIPE, "generic", joined),
                     (str(self.sh), "--pipe", PIPE) + words,
                     (str(self.sh), "generic", joined),
                     (str(self.sh),) + words):
            try:
                r = subprocess.run(args, capture_output=True, text=True, timeout=6)
                if r.returncode == 0 and r.stdout:
                    return r.stdout
            except (OSError, subprocess.TimeoutExpired):
                pass
        return ""

    def prepare_config(self):
        old = self.cfg.read_text(encoding="utf-8", errors="ignore") if self.cfg.exists() else ""
        new = edit_config(old, USER, PASS, DOMAIN)
        if new != old:
            DATA.mkdir(parents=True, exist_ok=True)
            bak = DATA / "linphonerc_bridge_bak"
            if old and not bak.exists():
                bak.write_text(old, encoding="utf-8")
            self.cfg.parent.mkdir(parents=True, exist_ok=True)
            self.cfg.write_text(new, encoding="utf-8")
        return sound_warnings(new)

    def launch(self, with_flag=True):
        args = [str(self.daemon), "--config", str(self.cfg), "--pipe", PIPE]
        if with_flag:
            args.append("--auto-answer")
        DATA.mkdir(parents=True, exist_ok=True)
        self.log = open(LOGF, "ab")
        self.proc = subprocess.Popen(args, stdout=self.log, stderr=subprocess.STDOUT,
                                     stdin=subprocess.PIPE,
                                     cwd=str(self.daemon.parent.parent),
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def registered(self):
        try:
            tail = LOGF.read_bytes()[-20000:].decode("utf-8", "ignore").lower()
        except OSError:
            return None
        ok = max(tail.rfind("registration") , -1)
        if ok < 0:
            return None
        seg = tail[ok:ok + 200]
        if "successful" in seg or "registrationok" in seg or " ok" in seg:
            return True
        if "fail" in seg or "error" in seg:
            return False
        return None

    def run(self):
        if not self.daemon:
            write_state(status="error", error="linphone daemon nahi mila — Linphone desktop install/config jaancho")
            print("[PHONE] daemon nahi mila"); return 2
        warns = self.prepare_config()
        final = self.cfg.read_text(encoding="utf-8", errors="ignore") if self.cfg.exists() else ""
        am = _section(final, "auth_info_0")
        auth_ok = bool(am) and re.search(r"(?m)^(passwd|ha1)=.+", am.group(1)) is not None
        if not _section(final, "proxy_0") or not auth_ok:
            write_state(status="error", error="SIP account config adhoora — .env me PHONE_SIP_USER/PASSWORD chahiye, ya Linphone GUI me saved login")
            print("[PHONE] account config adhoora"); return 2
        self.launch()
        t0 = time.time()
        write_state(status="starting", warns=warns)
        print("[PHONE] bridge chalu — daemon:", self.daemon.name, "| warnings:", warns or "none")
        while True:
            time.sleep(2)
            if self.proc.poll() is not None:  # daemon gira — peeche-flag wala jhoota launch ho to bina flag ke dobara
                if self.auto_answer and time.time() - t0 < 5:
                    self.auto_answer = False
                    self.launch(with_flag=False); t0 = time.time()
                    print("[PHONE] --auto-answer flag nahi chala; bina flag ke dobara (jawab linphonecsh se dunga)")
                    continue
                now = time.time()
                self.restarts = [t for t in self.restarts if now - t < 3600]
                if len(self.restarts) >= 5:
                    write_state(status="error", error="daemon baar-baar gir raha hai")
                    print("[PHONE] daemon baar-baar gira — ruk raha hu"); return 3
                self.restarts.append(now)
                self.launch(with_flag=self.auto_answer); t0 = now
                continue
            out = self.sh_cmd("calls")
            state, caller = parse_calls(out)
            if state == "ringing":
                if self.ring_since is None:
                    self.ring_since = time.time()
                if caller and OWNER and caller != OWNER:
                    self.sh_cmd("terminate")
                    write_state(status="rejected", caller=caller)
                    print("[PHONE] anjaan caller kata:", caller)
                    self.ring_since = None
                elif time.time() - self.ring_since > 2.5 and not self.auto_answer:
                    self.sh_cmd("answer")
            elif state == "in_call":
                if not self.in_call:
                    print("[PHONE] call chalu —", caller or "?")
                self.in_call = True
                self.ring_since = None
                write_state(status="in_call", caller=caller or OWNER)
            elif state == "ended" or (self.in_call and state is None):
                self.in_call = False
                write_state(status="registered" if self.registered() else "idle")
                print("[PHONE] call khatm")
            elif not self.in_call:
                reg = self.registered()
                write_state(status="registered" if reg else ("registering" if reg is None else "register_failed"),
                            warns=warns)

    def stop(self):
        try:
            self.sh_cmd("exit")
        except Exception:
            pass
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False

def main():
    if "--selftest" in sys.argv:
        return selftest()
    if "--check" in sys.argv:
        d = find_daemon()
        print("daemon:", d or "NAHI MILA")
        print("config:", find_config())
        print("sip_user set:", bool(USER), "| password set:", bool(PASS), "| owner set:", bool(OWNER))
        return 0 if d else 2
    DATA.mkdir(parents=True, exist_ok=True)
    if PIDF.exists():
        try:
            old = int(PIDF.read_text().strip())
            if _alive(old):
                print("[PHONE] pehle se chal raha hai, pid", old); return 0
        except (ValueError, OSError):
            pass
    PIDF.write_text(str(os.getpid()))
    b = Bridge()
    try:
        return b.run()
    except KeyboardInterrupt:
        return 0
    finally:
        b.stop()
        write_state(status="stopped")
        PIDF.unlink(missing_ok=True)

# ---------- selftest: bina Linphone, bina network ----------

SAMPLE = """[proxy_0]
reg_identity=sip:purana@sip.linphone.org

[audio_codec_0]
mime=opus
rate=48000
enabled=0

[audio_codec_1]
mime=PCMU
rate=8000
enabled=1

[audio_codec_2]
mime=PCMA
rate=8000
enabled=1

[sound]
capture_dev_id=CABLE Output (VB-Audio Virtual Cable)
playback_dev_id=CABLE Input (VB-Audio Virtual Cable)
"""

def selftest():
    out = edit_config(SAMPLE, "mukul_here", "chhupa_rakhna_hai", "sip.linphone.org")
    assert "sip:mukul_here@sip.linphone.org" in out, "identity bandhi nahi"
    assert "chhupa_rakhna_hai" in out, "auth nahi bandha"
    opus = _section(out, "audio_codec_0").group(1)
    pcmu = _section(out, "audio_codec_1").group(1)
    pcma = _section(out, "audio_codec_2").group(1)
    assert "enabled=1" in opus, "opus on nahi hua"
    assert "enabled=0" in pcmu and "enabled=0" in pcma, "8kHz band nahi hue"
    print("PASS config: opus on, PCMU/PCMA off, account bandha")
    saved = SAMPLE + "\n[auth_info_0]\nusername=mukul_here\nha1=abcdef123456\n"
    kept = edit_config(saved, "", "", "sip.linphone.org")
    assert "ha1=abcdef123456" in kept, "saved login mita diya"
    print("PASS auth: password na ho to GUI ka saved login surakshit rehta hai")
    assert sound_warnings(out) == [], "cable jaanch galat"
    bad = edit_config(SAMPLE.replace("capture_dev_id=CABLE Output (VB-Audio Virtual Cable)",
                                     "capture_dev_id=Microphone (Realtek(R) Audio)"),
                      "u", "p", "sip.linphone.org")
    assert sound_warnings(bad) == [] and "CABLE Output (VB-Audio Virtual Cable)" in bad, "cable khud nahi bandha"
    print("PASS sound: cable hai to waisa hi, nahi hai to khud bandhta hai")
    assert sound_warnings("[misc]\nx=1\n"), "bina [sound] ke warning aani chahiye thi"
    st, who = parse_calls("Id 1 | StreamsRunning | sip:maybe_mukul@sip.linphone.org")
    assert st == "in_call" and who == "maybe_mukul", "parse galat"
    st2, _ = parse_calls("Id 1 | IncomingReceived | sip:koi@sip.linphone.org")
    assert st2 == "ringing", "ringing parse galat"
    assert parse_calls("") == (None, None)
    print("PASS parse: in_call / ringing / khaali")
    import tempfile
    global STATE, DATA
    DATA = Path(tempfile.mkdtemp()); STATE = DATA / "s.json"
    write_state(status="in_call", caller="maybe_mukul")
    got = json.loads(STATE.read_text())
    assert got["status"] == "in_call" and got["caller"] == "maybe_mukul"
    print("PASS state: likhna-padhna barabar")
    print("ALL PASS")
    return 0

if __name__ == "__main__":
    sys.exit(main())
