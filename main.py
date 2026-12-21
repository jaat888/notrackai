#!/usr/bin/env python3
"""Simple Telegram chat bot (Notrack.ai). Sirf standard library."""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
PORT = int(os.environ.get("PORT", "10000"))

BASE = "https://notrack.ai"
UA = ("Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")

KEYBOARD = {"keyboard": [[{"text": "🆕 New Chat"}]],
            "resize_keyboard": True}

sessions = {}  # telegram chat id -> session (memory me, restart par reset)


def new_session():
    return {"chat_id": None, "uid": None, "lock": threading.Lock()}


# ---------------- Telegram ----------------
def tg(method, **params):
    req = urllib.request.Request(
        "https://api.telegram.org/bot%s/%s" % (TOKEN, method),
        data=json.dumps(params).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=70) as r:
        return json.load(r)["result"]


def send(chat, text):
    # Telegram ki message limit hai, isliye tukdon me bhejte hain
    for i in range(0, len(text), 2000):
        tg("sendMessage", chat_id=chat, text=text[i:i + 2000], reply_markup=KEYBOARD)


# ---------------- Notrack ----------------
def ask(session, text):
    payload = {
        "user_input": text, "mode": "usual", "model": "C", "persona": "normal",
        "max_turns": 1, "chat_id": session["chat_id"], "attachments": [],
        "regenerate": False, "edit": False, "edit_mid": None, "via": "submit",
    }
    headers = {
        "Content-Type": "application/json", "Accept": "text/event-stream",
        "User-Agent": UA, "Origin": BASE, "Referer": BASE + "/chat",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if session["uid"]:
        headers["Cookie"] = "uid=" + session["uid"]
    req = urllib.request.Request(BASE + "/api/dispatch",
                                 data=json.dumps(payload).encode(), headers=headers)
    answer, error = "", ""
    with urllib.request.urlopen(req, timeout=120) as resp:
        for cookie in resp.headers.get_all("Set-Cookie") or []:
            m = re.search(r"(?:^|;\s*)uid=([^;]+)", cookie)
            if m and m.group(1) != "deleted":
                session["uid"] = m.group(1)
        for line in resp:
            line = line.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            try:
                evt = json.loads(line[5:])
            except ValueError:
                continue
            kind = evt.get("type")
            if kind == "chat_meta" and evt.get("chat_id"):
                session["chat_id"] = evt["chat_id"]
            elif kind == "delta":
                answer += evt.get("chunk") or ""
            elif kind in ("message", "consensus"):
                content = evt.get("content")
                if isinstance(content, str) and len(content) >= len(answer):
                    answer = content
            elif kind == "error":
                error = evt.get("message") or "Something went wrong."
    return answer.strip() or error or "Koi jawab nahi aaya, dobara try karo."


def reply(chat, session, text):
    with session["lock"]:  # ek user ke messages ek-ek karke
        if sessions.get(chat) is not session:
            return  # beech me New Chat daba diya
        try:
            tg("sendChatAction", chat_id=chat, action="typing")
            answer = ask(session, text)
        except urllib.error.HTTPError as e:
            answer = ("Server busy hai, thodi der baad try karo." if e.code == 429
                      else "Chat server error (HTTP %s)." % e.code)
        except Exception as e:
            print("chat error:", e, flush=True)
            answer = "Connection problem, dobara try karo."
        if sessions.get(chat) is session:
            try:
                send(chat, answer)
            except Exception as e:
                print("send error:", e, flush=True)


# ---------------- messages ----------------
def handle(msg):
    chat = msg["chat"]["id"]
    text = (msg.get("text") or "").strip()
    if not text:
        return send(chat, "Abhi sirf text message bhejo.")

    cmd = text.split()[0].split("@")[0].lower()
    if cmd == "/start":
        sessions[chat] = new_session()
        return send(chat, "Hello! 👋 Kuch bhi pucho.\n/new - nayi chat")
    if cmd == "/new" or text == "🆕 New Chat":
        sessions[chat] = new_session()
        return send(chat, "✅ Nayi chat shuru. Purani chat khatam.")

    session = sessions.setdefault(chat, new_session())
    threading.Thread(target=reply, args=(chat, session, text), daemon=True).start()


# ---------------- Render ke liye chhota web server ----------------
class Health(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def do_GET(self):
        self.do_HEAD()
        self.wfile.write(b"Bot is running")

    def log_message(self, *args):
        pass


def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN environment variable set karo")
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    offset = 0
    ready = False
    while True:
        try:
            if not ready:
                tg("setMyCommands", commands=[
                    {"command": "new", "description": "Nayi chat"}])
                ready = True
                print("Bot started", flush=True)
            for update in tg("getUpdates", offset=offset, timeout=50,
                             allowed_updates=["message"]):
                offset = update["update_id"] + 1
                if "message" in update:
                    try:
                        handle(update["message"])
                    except Exception as e:
                        print("handle error:", e, flush=True)
        except Exception as e:
            print("telegram error:", e, flush=True)
            time.sleep(5)


if __name__ == "__main__":
    main()
