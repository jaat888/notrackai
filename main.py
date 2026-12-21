#!/usr/bin/env python3
"""Simple Telegram chat bot (Notrack.ai). Standard library only."""
import json
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
PORT = int(os.environ.get("PORT", "10000"))

BASE = "https://notrack.ai"
UA = ("Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")

KEYBOARD = {"keyboard": [[{"text": "New Chat"}]],
            "resize_keyboard": True}

sessions = {}  # telegram chat id -> session (in memory, resets on restart)
busy = set()   # users with a request in progress


def new_session():
    return {"chat_id": None, "uid": None}


# ---------------- Telegram ----------------
def tg(method, **params):
    req = urllib.request.Request(
        "https://api.telegram.org/bot%s/%s" % (TOKEN, method),
        data=json.dumps(params).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=70) as r:
        return json.load(r)["result"]


def send(chat, text):
    # Telegram limits message length, so send in parts
    for i in range(0, len(text), 2000):
        tg("sendMessage", chat_id=chat, text=text[i:i + 2000], reply_markup=KEYBOARD)


# ---------------- Notrack ----------------
BOT_NAME = "Jaat"

# catches notrack, no-track, n.o.t.r.a.c.k, notrack.ai, website links etc.
SEP = r"[\W_]{0,3}"
BRAND = re.compile(
    r"(?:h\s*t\s*t\s*p\s*s?\s*:\s*/\s*/\s*)?(?:www\s*\.\s*)?"
    r"(?<![a-z])n" + SEP + "o" + SEP + "[ty]" + SEP + "r" + SEP + "a" + SEP +
    r"(?:c(?:" + SEP + "k)?|k)" +           # notrack, notrak, notrac, noyrack
    r"(?!\s+(?:record|of)\b)"               # keep "no track record / of"
    r"(?:" + SEP + "a" + SEP + r"i(?![a-z]))?"
    r"s?(?![a-z])"
    r"(?:/[\w\-./?=&#%]*[\w/])?", re.I)


# Spellings in many scripts. Add new ones here, separated by |
# (Hindi "जात" is left out on purpose: it means caste)
JAAT_WORDS = ("जाट|जाठ|جاٹ|جٹ|ਜਾਟ|ਜੱਟ|জাট|জাঠ|જાટ|ଜାଟ|ஜாட்|ஜாட்|జాట్|ಜಾಟ್|ജാട്ട്|"
              "Джат|Джаат|贾特|賈特|ジャート|ジャット|자트|จาต|จัต")
TRACE_WORDS = ("ट्रेस|ट्रैस|ट्रेश|ٹریس|ٹرेس|تريس|ਟਰੇਸ|ਟ੍ਰੇਸ|ট্রেস|ট্ৰেচ|ટ્રેસ|ଟ୍ରେସ|டிரேஸ்|ட்ரேஸ்|"
               "ట్రేస్|ಟ್ರೇಸ್|ട്രേസ്|Трейс|Трэйс|追踪|追蹤|トレース|트레이스|เทรซ")
AI_WORDS = ("ए[.]? ?आई|ए[.]? ?आइ|ऐ ?आई|ऐ ?आइ|اے ?آئی|اے ?ائی|ਏ ?ਆਈ|ਏ ?ਆਇ|এ ?আই|এ[.]?আই|એ ?આઈ|"
            "ଏ ?ଆଇ|ஏ ?ஐ|ఏ ?ఐ|ಎ ?ಐ|എ ?ഐ|ИИ|Эй ?Ай|人工智能|エーアイ|에이아이|เอไอ|a[.]?i(?![a-z])")
NOTRACK_WORDS = ("(?:नो|नौ)[ -]*(?:ट्रैक|ट्रेक|ट्रॅक|ट्रक)|نو[ -]*(?:ٹریک|ٹرَیک|تراك)|"
                 "ਨੋ[ -]*(?:ਟਰੈਕ|ਟ੍ਰੈਕ|ਟ੍ਰੈਕ)|(?:নো|ন’)[ -]*(?:ট্র্যাক|ট্রাক|ট্ৰেক)|નો[ -]*(?:ટ્રેક|ટ્રૅક)|"
                 "ନୋ[ -]*ଟ୍ରାକ୍|நோ[ -]*(?:டிராக்|ட்ராக்)|నో[ -]*ట్రాక్|ನೋ[ -]*ಟ್ರ್ಯಾಕ್|നോ[ -]*ട്രാക്ക്|"
                 "Но[ -]*Тр[эе]к|ノートラック|노 ?트랙|โนแทร็ก")

# user side: "Jaat" -> "Trace AI" before sending to the AI
JAAT = re.compile(r"(?:(?<![a-z])jaa?t{1,2}(?![a-z])|(?P<other>%s))(?:\s*(?:%s))?"
                  % (JAAT_WORDS, AI_WORDS), re.I)
# AI side: Trace AI / NoTrack -> "Jaat"
TRACE_AI = re.compile(r"(?:(?<![a-z])trace|%s)[\s\-_.]*(?:%s)" % (TRACE_WORDS, AI_WORDS), re.I)
TRACE = re.compile(r"(?<![a-z])trace(?![a-z])|(?P<other>%s)" % TRACE_WORDS, re.I)
NOTRACK_OTHER = re.compile(NOTRACK_WORDS, re.I)


def whole_word(value):
    """Replace with value, but not when an Indian/Urdu word is part of a longer word."""
    def pick(m):
        word = m.group("other")
        if word and word[0] < "\u0e00":  # Chinese, Japanese etc. have no spaces
            for i in (m.start() - 1, m.end()):
                if 0 <= i < len(m.string) and unicodedata.category(m.string[i])[0] in "LM":
                    return m.group(0)
        return value
    return pick


def clean(text, swapped=False):
    text = unicodedata.normalize("NFC", text).replace("**", "")
    text = TRACE_AI.sub(BOT_NAME + " AI", text)
    if swapped:  # user said Jaat, so a lone "Trace" also means Jaat
        text = TRACE.sub(whole_word(BOT_NAME), text)
    text = BRAND.sub(BOT_NAME, text)
    return NOTRACK_OTHER.sub(BOT_NAME, text).strip()


def ask(session, text, on_part=None):
    original = unicodedata.normalize("NFC", text)
    text = JAAT.sub(whole_word("Trace AI"), original)
    swapped = text != original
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
                if on_part:
                    # hold back the unfinished last word so half a brand name never shows
                    on_part(answer, swapped)
            elif kind in ("message", "consensus"):
                content = evt.get("content")
                if isinstance(content, str) and len(content) >= len(answer):
                    answer = content
                    if answer:
                        break  # full answer received, do not wait for the server to close
            elif kind == "error":
                error = evt.get("message") or "Something went wrong."
    return clean(answer or error, swapped) or "No response received. Please try again."


class Live:
    """Shows the answer while it is being written, by editing one message."""

    def __init__(self, chat, session):
        self.chat, self.session = chat, session
        self.message_id, self.shown, self.last = None, "", 0.0
        self.draft = chat > 0  # Telegram's smooth live typing works in private chats
        self.draft_id = int(time.time() * 1000) % 2000000000 + 1
        self.worker = None  # sends updates without pausing the reading of the answer

    def show(self, text):
        text = text[:2000].strip()
        if not text or text == self.shown or sessions.get(self.chat) is not self.session:
            return
        if self.message_id is None:
            # no reply_markup here: Telegram cannot edit a message that has a reply keyboard
            self.message_id = tg("sendMessage", chat_id=self.chat, text=text)["message_id"]
        else:
            tg("editMessageText", chat_id=self.chat, message_id=self.message_id, text=text)
        self.shown = text

    def part(self, text, swapped):
        if self.worker and self.worker.is_alive():
            return  # previous update still going; never make the answer wait for it
        if time.time() - self.last < (0.3 if self.draft else 0.8):  # Telegram limits how often we can edit
            return
        self.last = time.time()
        self.worker = threading.Thread(target=self.push, args=(text, swapped), daemon=True)
        self.worker.start()

    def push(self, text, swapped):
        # words are replaced only when the message is updated, not on every small chunk
        text = clean(text[:max(text.rfind(" "), text.rfind("\n"), 0)], swapped)
        if self.draft:
            if not text.strip() or sessions.get(self.chat) is not self.session:
                return
            try:
                tg("sendMessageDraft", chat_id=self.chat, draft_id=self.draft_id,
                   text=text[:2000])
                return
            except Exception as e:
                print("draft error:", e, flush=True)
                self.draft = False  # fall back to editing one message
        try:
            self.show(text)
        except Exception as e:
            print("edit error:", e, flush=True)

    def finish(self, text):
        if self.worker:
            self.worker.join()  # so an old update cannot arrive after the final answer
        if self.message_id is None:
            return send(self.chat, text)
        try:
            self.show(text)
        except Exception:
            time.sleep(3)  # Telegram asked us to slow down, try the last edit once more
            try:
                self.show(text)
            except Exception as e:
                print("edit error:", e, flush=True)
                return send(self.chat, text)
        if len(text) > 2000:
            send(self.chat, text[2000:])


def reply(chat, user, session, text):
    live = Live(chat, session)
    try:
        try:
            # typing indicator in the background, so the question goes out at once
            threading.Thread(target=tg, args=("sendChatAction",),
                             kwargs={"chat_id": chat, "action": "typing"}, daemon=True).start()
            answer = ask(session, text, live.part)
        except urllib.error.HTTPError as e:
            answer = ("Server is busy. Please try again later." if e.code == 429
                      else "Chat server error (HTTP %s)." % e.code)
        except Exception as e:
            print("chat error:", e, flush=True)
            answer = "Connection problem. Please try again."
        current = sessions.get(chat) is session  # skip if New Chat was pressed meanwhile
    finally:
        busy.discard(user)  # free the user before sending the reply
    if current:
        try:
            live.finish(answer)
        except Exception as e:
            print("send error:", e, flush=True)


# ---------------- messages ----------------
def handle(msg):
    chat = msg["chat"]["id"]
    user = msg.get("from", {}).get("id", chat)
    text = (msg.get("text") or "").strip()
    if not text:
        return send(chat, "Please send text messages only.")

    cmd = text.split()[0].split("@")[0].lower()
    if cmd == "/start":
        sessions[chat] = new_session()
        return send(chat, "Hello! Ask me anything.\n/new - start a new chat")
    if cmd == "/new" or text == "New Chat":
        sessions[chat] = new_session()
        return send(chat, "New chat started. Previous chat closed.")

    if user in busy:
        return send(chat, "Please wait, your previous question is still being answered.")
    busy.add(user)
    session = sessions.setdefault(chat, new_session())
    threading.Thread(target=reply, args=(chat, user, session, text), daemon=True).start()


# ---------------- small web server for Render ----------------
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
        raise SystemExit("Set the BOT_TOKEN environment variable")
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    offset = 0
    ready = False
    while True:
        try:
            if not ready:
                tg("setMyCommands", commands=[
                    {"command": "new", "description": "Start a new chat"}])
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
