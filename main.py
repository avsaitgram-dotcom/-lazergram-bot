#!/usr/bin/env python3
"""
LAZERGRAM auth bot: выдаёт визуальный номер (в том числе занятый вручную, например +888)
и код для входа в мод LAZERGRAM. Это не настоящий Telegram и не настоящая SMS:
код приходит прямо сообщением от бота. Токен и реальная авторизация Telegram тут не нужны —
это вход только в твой собственный мод.

Запуск:
    LAZER_BOT_TOKEN=токен_бота python3 lazergram_auth_bot.py

Хранит всё в lazer_auth.json рядом со скриптом. Не требует pip install — только стандартная библиотека.

Как работает:
  1. Пользователь пишет боту /start, бот объясняет команды.
  2. /number <любой номер>  — например "/number +888 0000 0000". Номер можно указать ЛЮБОЙ,
     даже тот, что уже выдан другому — это разрешено по просьбе владельца мода, номер только визуальный.
     Бот присылает 5-значный код и сохраняет пару (номер -> код, telegram_id).
  3. В самом моде LAZERGRAM есть то же окно входа, что было раньше (BOT_URL): туда вводишь номер,
     потом код. Мод сам стучится на HTTP API этого скрипта (эндпоинты ниже), сверяет код и пускает.
  4. /mynumber показывает, какой номер сейчас закреплён за этим Telegram-аккаунтом в этом боте
     (просто для удобства; на деле один номер может быть одновременно у многих — это фича, не баг).

HTTP API (для мода), порт LAZER_AUTH_PORT (по умолчанию 8890):
  POST /request_code   {"phone": "+888 0000 0000"}
       -> если на этот номер недавно (60 сек) запрашивали код через бота, отдаёт {"ok": true}
          Код при этом уже лежит у пользователя в чате с ботом — отдельно через HTTP код не раздаётся,
          чтобы не давать его кому попало.
  POST /verify          {"phone": "+888 0000 0000", "code": "12345"}
       -> {"ok": true, "telegram_id": 123456789} если код верный и не старше 10 минут,
          иначе {"ok": false, "error": "..."}
       Код одноразовый: после успешной проверки он сгорает.
"""
import json
import os
import random
import re
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("LAZER_BOT_TOKEN", "")
PORT = int(os.environ.get("LAZER_AUTH_PORT", "8890"))
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lazer_auth.json")
API = f"https://api.telegram.org/bot{TOKEN}/"
CODE_TTL = 600  # код живёт 10 минут
lock = threading.Lock()


def load():
    try:
        with open(FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"codes": {}, "last_number": {}}


def save(data):
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, FILE)


def tg(method, **params):
    url = API + method
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(url, data=data, timeout=20) as r:
        return json.loads(r.read().decode())


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""
    if digits.startswith("888"):
        rest = digits[3:]
        return "+888 " + " ".join([rest[i:i + 4] for i in range(0, len(rest), 4)]) if rest else "+888"
    return "+" + digits


def handle_message(msg):
    chat_id = msg["chat"]["id"]
    text = (msg.get("text") or "").strip()
    user_id = msg["from"]["id"]

    if text.startswith("/start"):
        tg("sendMessage", chat_id=chat_id, text=(
            "LAZERGRAM — вход в мод.\n\n"
            "Это НЕ настоящий Telegram и не настоящий номер: никаких звонков и реальных SMS, "
            "код просто придёт сюда сообщением.\n\n"
            "Команды:\n"
            "/number +888 0000 0000 — получить код для этого номера (можно указать любой, "
            "даже уже кем-то занятый — это разрешено, номер только визуальный)\n"
            "/mynumber — какой номер ты запрашивал последним"
        ))
        return

    if text.startswith("/mynumber"):
        with lock:
            data = load()
            phone = data["last_number"].get(str(user_id))
        tg("sendMessage", chat_id=chat_id, text=("Последний запрошенный номер: " + phone) if phone else "Ты ещё не запрашивал номер. Напиши /number +888 0000 0000")
        return

    if text.startswith("/number"):
        raw = text[len("/number"):].strip()
        phone = normalize_phone(raw)
        if not phone or len(phone) < 5:
            tg("sendMessage", chat_id=chat_id, text="Укажи номер после команды, например: /number +888 0000 0000")
            return
        code = f"{random.randint(0, 99999):05d}"
        with lock:
            data = load()
            data["codes"][phone] = {"code": code, "telegram_id": user_id, "time": time.time()}
            data["last_number"][str(user_id)] = phone
            save(data)
        tg("sendMessage", chat_id=chat_id, text=(
            f"Номер: {phone}\nКод для входа: {code}\n\n"
            "Введи этот номер и код в окне входа LAZERGRAM. Код действует 10 минут и одноразовый."
        ))
        return

    tg("sendMessage", chat_id=chat_id, text="Не понял команду. Напиши /start")


def poll_loop():
    offset = 0
    while True:
        try:
            res = tg("getUpdates", offset=offset, timeout=25)
            for upd in res.get("result", []):
                offset = upd["update_id"] + 1
                if "message" in upd:
                    try:
                        handle_message(upd["message"])
                    except Exception as e:
                        print("handle_message error:", e)
        except Exception as e:
            print("poll error:", e)
            time.sleep(3)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = min(int(self.headers.get("Content-Length", "0")), 4000)
        try:
            return json.loads(self.rfile.read(n))
        except Exception:
            return {}

    def do_POST(self):
        body = self._body()
        phone = normalize_phone(str(body.get("phone", "")))
        if self.path == "/request_code":
            with lock:
                data = load()
                entry = data["codes"].get(phone)
            ok = bool(entry) and time.time() - entry["time"] < CODE_TTL
            self._send(200, {"ok": ok})
            return
        if self.path == "/verify":
            code = str(body.get("code", "")).strip()
            with lock:
                data = load()
                entry = data["codes"].get(phone)
                if not entry:
                    self._send(200, {"ok": False, "error": "no_code"})
                    return
                if time.time() - entry["time"] > CODE_TTL:
                    del data["codes"][phone]
                    save(data)
                    self._send(200, {"ok": False, "error": "expired"})
                    return
                if entry["code"] != code:
                    self._send(200, {"ok": False, "error": "wrong_code"})
                    return
                telegram_id = entry["telegram_id"]
                del data["codes"][phone]
                save(data)
            self._send(200, {"ok": True, "telegram_id": telegram_id})
            return
        self._send(404, {"error": "not_found"})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    if not TOKEN:
        print("Укажи LAZER_BOT_TOKEN=токен_бота")
        raise SystemExit(1)
    threading.Thread(target=poll_loop, daemon=True).start()
    print(f"LAZERGRAM auth bot: HTTP на :{PORT}, бот запущен")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
