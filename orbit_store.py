"""Chat history on disk: ORBIT_Data/chats/<id>.json, one file per chat. Nothing is stored in the code folder."""
import json, os, re, time, uuid
from pathlib import Path

DATA = Path(os.environ.get("ORBIT_DATA", r"C:\Users\mukul\ORBIT_Data"))
CHATS = DATA / "chats"
_ID = re.compile(r"^[0-9a-f]{12}$")
_KEEP = ("role", "content", "tool_calls", "tool_call_id", "name")  # fields the model API accepts


def _path(cid):
    if not _ID.match(cid or ""):
        raise ValueError("bad chat id")  # also blocks '../' tricks
    return CHATS / (cid + ".json")


def save(chat):
    chat["updated"] = time.time()
    p = _path(chat["id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(chat, ensure_ascii=False), "utf-8")
    os.replace(tmp, p)  # atomic: a crash never leaves half a chat
    return chat


def new_chat(model=""):
    return save({"id": uuid.uuid4().hex[:12], "title": "New chat", "created": time.time(),
                 "model": model, "messages": []})


def load(cid):
    return json.loads(_path(cid).read_text("utf-8"))


def add(chat, role, content, **extra):
    chat["messages"].append({"role": role, "content": content, "ts": time.time(), **extra})
    if role == "user" and chat["title"] == "New chat" and isinstance(content, str):
        chat["title"] = content.strip().replace("\n", " ")[:40] or "New chat"
    return save(chat)


def list_chats():
    out = []
    for f in CHATS.glob("*.json") if CHATS.exists() else []:
        try:
            c = json.loads(f.read_text("utf-8"))
            out.append({k: c[k] for k in ("id", "title", "updated", "model")})
        except (OSError, ValueError, KeyError):
            continue
    return sorted(out, key=lambda c: c["updated"], reverse=True)


def search(q):
    q, hits = q.strip().lower(), []
    if not q:
        return hits
    for meta in list_chats():
        c = load(meta["id"])
        texts = [c["title"]] + [m["content"] for m in c["messages"] if isinstance(m["content"], str)]
        for t in texts:
            i = t.lower().find(q)
            if i >= 0:
                hits.append({"id": c["id"], "title": c["title"], "snippet": t[max(0, i - 30):i + 60]})
                break
    return hits


def rename(cid, title):
    c = load(cid)
    c["title"] = title.strip()[:80] or c["title"]
    return save(c)


def delete(cid):
    _path(cid).unlink(missing_ok=True)


def edit_resend(chat, index, new_text):
    """Replace a user message and drop everything after it. Caller then streams a fresh reply."""
    if chat["messages"][index]["role"] != "user":
        raise ValueError("only user messages can be edited")
    del chat["messages"][index + 1:]
    chat["messages"][index].update(content=new_text, edited=True)
    return save(chat)


def regenerate(chat):
    """Drop the last assistant reply so the caller can stream it again."""
    if chat["messages"] and chat["messages"][-1]["role"] == "assistant":
        chat["messages"].pop()
    return save(chat)


def for_model(chat):
    return [{k: m[k] for k in _KEEP if k in m} for m in chat["messages"]]
