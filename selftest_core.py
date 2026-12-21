"""Offline self-test: python selftest_core.py   (uses a temp folder, never touches real ORBIT_Data)."""
import json, os, shutil, sys, tempfile, threading, time
from datetime import datetime, timedelta
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="orbit_selftest_"))
os.environ.update(ORBIT_DATA=str(tmp / "data"), ORBIT_HOME=str(tmp / "orbit"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import orbit_brain as B, orbit_store as S, orbit_guard as G, orbit_notch_spec as N, orbit_context as C

passed = []


def ok(name, cond):
    assert cond, "FAIL: " + name
    passed.append(name)
    print("OK  ", name)


# ---- brain ----
m = lambda **k: B.classify_model({"id": "x/y", **k})
ok("free by price 0", m(pricing={"prompt": "0", "completion": "0"})["free"])
ok("paid not free", not m(pricing={"prompt": "0.00003", "completion": "0.00006"})["free"])
ok("router -1 is not free", m(pricing={"prompt": "-1", "completion": "-1"})["router"])
ok("tools flag", m(pricing={}, supported_parameters=["tools"])["tools"])

sse = [b": OPENROUTER PROCESSING", b"",
       b'data: {"choices":[{"delta":{"content":"Na"}}]}', b'data: {"choices":[{"delta":{"content":"maste"}}]}',
       b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"open_app","arguments":"{\\"na"}}]}}]}',
       b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"me\\":\\"chrome\\"}"}}]},"finish_reason":"tool_calls"}]}',
       b'data: {"choices":[],"usage":{"total_tokens":9}}', b"data: [DONE]"]
ev = list(B.parse_stream(sse))
ok("text deltas", "".join(e["delta"] for e in ev if e["type"] == "text") == "Namaste")
tc = next(e for e in ev if e["type"] == "tool_calls")["calls"][0]
ok("tool call assembled", tc["name"] == "open_app" and tc["args"] == {"name": "chrome"})
ok("usage in done", ev[-1]["type"] == "done" and ev[-1]["usage"]["total_tokens"] == 9)
err = list(B.parse_stream([b'data: {"error":{"message":"boom"}}']))
ok("mid-stream error", err == [{"type": "error", "message": "boom"}])
st = threading.Event(); st.set()
ok("stop event", list(B.parse_stream(sse, st)) == [{"type": "stopped"}])
bad = list(B.parse_stream([b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c","function":{"name":"f","arguments":"{oops"}}]}}]}']))
ok("broken tool json -> args None", bad[0]["calls"][0]["args"] is None)

ok("paid model always usable", B.can_use("openai/gpt-4o")[0])
for _ in range(20):
    B._count_free()
ok("free rpm limit hits at 20", not B.can_use("a/b:free")[0] and B.free_status()["left_today"] == 30)
ok("no key -> clear error", list(B.stream_chat("openai/gpt-4o", []))[0]["type"] == "error")

# ---- store ----
c = S.new_chat("m")
S.add(c, "user", "Hello world kaisa hai")
S.add(c, "assistant", "theek")
ok("auto title", S.load(c["id"])["title"].startswith("Hello world"))
S.rename(c["id"], "Mera chat")
ok("rename", S.load(c["id"])["title"] == "Mera chat")
ok("search", S.search("KAISA")[0]["id"] == c["id"])
c = S.load(c["id"])
S.edit_resend(c, 0, "Naya sawaal")
ok("edit_resend drops later msgs", len(S.load(c["id"])["messages"]) == 1)
S.add(c, "assistant", "jawab")
S.regenerate(c)
ok("regenerate pops reply", S.load(c["id"])["messages"][-1]["role"] == "user")
ok("for_model strips extras", set(S.for_model(c)[0]) == {"role", "content"})
try:
    S.load("../etc/passwd"); ok("bad id blocked", False)
except ValueError:
    ok("bad id blocked", True)
S.delete(c["id"])
ok("delete", S.list_chats() == [])

# ---- guard ----
work = tmp / "work"; work.mkdir()
orb = tmp / "orbit"; orb.mkdir()
f = work / "a.txt"; f.write_text("one\ntwo\n", "utf-8")
ok("protected orbit folder asks", G.decide("edit", str(orb / "core.py"))[0] == "ask")
ok("protected .env asks", G.decide("edit", str(work / ".env"))[0] == "ask")
ok("normal file allowed", G.decide("edit", str(f))[0] == "allow")
ok("low confidence asks", G.decide("edit", str(f), confidence=0.3)[0] == "ask")
r = G.safe_write(str(f), "one\nTWO\nthree\n", "test edit")
ok("safe_write done + summary", r["status"] == "done" and r["summary"] == "+2 -1 lines")
G.undo(r["change_id"])
ok("undo restores", f.read_text("utf-8") == "one\ntwo\n")
ok("double undo refused", G.undo(r["change_id"])["status"] == "error")
f3 = work / "gone" / "deep" / "c.txt"
f3.parent.mkdir(parents=True, exist_ok=True)
f3.write_text("original", "utf-8")
r3 = G.safe_write(str(f3), "changed")
shutil.rmtree(f3.parent)
ok("undo recreates missing parent", G.undo(r3["change_id"])["status"] == "done" and f3.read_text("utf-8") == "original")
new = work / "new.txt"
r2 = G.safe_write(str(new), "hi")
G.undo(r2["change_id"])
ok("undo of created file removes it", not new.exists())
ok("protected write not executed", G.safe_write(str(orb / "x.py"), "x")["status"] == "ask" and not (orb / "x.py").exists())
ok("approved write goes through", G.safe_write(str(orb / "x.py"), "x", approved=True)["status"] == "done")
d = work / "folder"; d.mkdir()
ok("folder delete asks", G.safe_delete(str(d))["status"] == "ask")
ok("new_feature asks first", G.decide("new_feature", category="notch_mode")[0] == "ask")
G.approve("notch_mode")
ok("approved category stops asking", G.decide("new_feature", category="notch_mode")[0] == "allow")
(G.CP / (datetime.now() - timedelta(days=5)).strftime("%Y-%m-%d")).mkdir(parents=True)
G.prune()
ok("prune removes 5-day-old backups", len(list(G.CP.iterdir())) == 1)
ok("changes list newest first", G.changes()[0]["ts"] >= G.changes()[-1]["ts"])

# ---- notch spec ----
lay, prob = N.validate({"mode": "Video!!", "widgets": [{"w": "media"}, {"w": "hackme"}, {"w": "media"}, {"w": "volume"},
                                                       {"w": "status_line", "text": "x" * 200, "evil": 1}]})
ok("stop always first", lay["widgets"][0] == {"w": "stop"})
ok("unknown + duplicate dropped", [w["w"] for w in lay["widgets"]] == ["stop", "media", "volume", "status_line"] and prob)
ok("text capped, extra props dropped", lay["widgets"][3] == {"w": "status_line", "text": "x" * 80})
ok("mode sanitised", lay["mode"] == "video")
ok("garbage -> idle", N.validate("nope")[0]["mode"] == "idle")
ok("cap widgets", len(N.validate({"widgets": [{"w": "media"}, {"w": "volume"}, {"w": "text"}, {"w": "timer"}, {"w": "feed"}, {"w": "undo"}, {"w": "pause"}]})[0]["widgets"]) == 6)
llm = lambda p: 'Sure!\n```json\n{"mode":"video","widgets":[{"w":"media"},{"w":"volume"}]}\n```'
ctx = {"key": "vlc.exe", "exe": "vlc.exe", "kind": "app", "title": "SECRET BANK PAGE"}
G.APPR.unlink()  # forget the earlier approval so we see the ask-first path
lay, why, status = N.resolve(ctx, llm)
ok("llm layout is a proposal first", status == "proposal" and lay["widgets"][1]["w"] == "media")
ok("proposal is not cached yet", "vlc.exe" not in N._load()["layouts"])
G.approve("notch_mode")
ok("approved category applies + caches", N.resolve({"key": "mpv.exe", "exe": "mpv.exe", "kind": "app"}, llm)[2] == "applied"
   and "mpv.exe" in N._load()["layouts"])
G.APPR.unlink()
ok("window title never in prompt", "SECRET" not in N.layout_prompt(ctx))
N.cache_put("vlc.exe", lay)
ok("cached layout, no llm call", N.resolve(ctx, None)[1] == "cached for this app")
N.reject("vlc.exe")
ok("rejected app falls back to idle", N.resolve(ctx, llm)[0]["mode"] == "idle")
ok("working kind uses default", N.resolve({"key": "x", "kind": "working"})[0]["mode"] == "working")
ok("bad llm output -> idle", N.resolve({"key": "zz.exe", "kind": "app"}, lambda p: "no json")[0]["mode"] == "idle")
db = N.Debounce(gap=0.2)
ok("debounce first change ok", db.ok("a"))
ok("debounce blocks fast change", not db.ok("b"))
ok("urgent bypasses", db.ok("c", urgent=True))
time.sleep(0.25)
ok("allowed after gap", db.ok("d"))

# ---- context ----
if os.name != "nt":
    ok("context safe off-Windows", C.get_context()["kind"] == "idle")
else:
    x = C.get_context()
    ok("context live on Windows", set(x) >= {"key", "exe", "title", "idle_s", "kind"})
    print("     foreground:", x["exe"], "idle_s:", round(x["idle_s"], 1))

print(f"\nALL {len(passed)} CHECKS PASSED")
