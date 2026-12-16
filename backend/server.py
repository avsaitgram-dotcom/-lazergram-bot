#!/usr/bin/env python3
"""LAZERGRAM own-messenger MVP: Telegram-bot OTP + accounts + contacts + messages."""
import json, os, re, secrets, sqlite3, threading, time, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB_PATH = os.environ.get('LAZER_DB_PATH', str(ROOT / 'lazergram.sqlite3'))
BOT_TOKEN = os.environ.get('LAZER_BOT_TOKEN', '')
PORT = int(os.environ.get('PORT', os.environ.get('LAZER_PORT', '8080')))
OTP_TTL = 600


def db():
    c = sqlite3.connect(DB_PATH, timeout=20)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    return c


def init_db():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS codes(phone TEXT PRIMARY KEY, code TEXT NOT NULL, telegram_id TEXT NOT NULL, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, phone TEXT NOT NULL, created REAL NOT NULL, verified INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT UNIQUE NOT NULL, telegram_id TEXT NOT NULL, first_name TEXT NOT NULL, last_name TEXT NOT NULL DEFAULT '', username TEXT UNIQUE NOT NULL, avatar_url TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS contacts(user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, contact_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, created REAL NOT NULL, PRIMARY KEY(user_id,contact_id));
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, sender_id INTEGER NOT NULL REFERENCES users(id), recipient_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL, created REAL NOT NULL, read INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS messages_pair ON messages(sender_id,recipient_id,id);
        ''')


def norm_phone(raw):
    d = re.sub(r'\D', '', str(raw or ''))
    if d.startswith('888'): d = d[3:]
    if not 4 <= len(d) <= 15: return ''
    return '+888' + d


def tg(method, **params):
    if not BOT_TOKEN: raise RuntimeError('LAZER_BOT_TOKEN is not configured')
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(f'https://api.telegram.org/bot{BOT_TOKEN}/{method}', data=data)
    with urllib.request.urlopen(req, timeout=30) as r: return json.loads(r.read())


def bot_message(msg):
    text = (msg.get('text') or '').strip(); chat_id = msg['chat']['id']; tid = str(msg['from']['id'])
    if text.startswith('/start'):
        tg('sendMessage', chat_id=chat_id, text='LAZERGRAM — виртуальный номер для собственного мессенджера.\n\nОтправь: /number +8881234567\nКод придёт сюда. Он действует 10 минут и одноразовый.')
    elif text.startswith('/number'):
        phone = norm_phone(text[len('/number'):].strip())
        if not phone:
            tg('sendMessage', chat_id=chat_id, text='Формат: /number +8881234567 (после +888 укажи от 4 до 15 цифр).'); return
        code = f'{secrets.randbelow(1000000):06d}'
        with db() as c:
            c.execute('INSERT INTO codes(phone,code,telegram_id,created) VALUES(?,?,?,?) ON CONFLICT(phone) DO UPDATE SET code=excluded.code,telegram_id=excluded.telegram_id,created=excluded.created', (phone,code,tid,time.time()))
        tg('sendMessage', chat_id=chat_id, text=f'Номер: {phone}\nКод входа: {code}\n\nВведи этот номер и код в LAZERGRAM. Код одноразовый, действует 10 минут.')
    else:
        tg('sendMessage', chat_id=chat_id, text='Напиши /start или /number +8881234567')


def bot_loop():
    offset = 0
    while True:
        try:
            result = tg('getUpdates', offset=offset, timeout=25)
            for update in result.get('result', []):
                offset = update['update_id'] + 1
                if 'message' in update:
                    try: bot_message(update['message'])
                    except Exception as e: print('bot message error:', e, flush=True)
        except Exception as e:
            print('bot polling error:', e, flush=True); time.sleep(4)


class API(BaseHTTPRequestHandler):
    def send(self, status, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(raw))); self.send_header('Access-Control-Allow-Origin','*')
        self.send_header('Access-Control-Allow-Headers','Content-Type, Authorization')
        self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS'); self.end_headers(); self.wfile.write(raw)
    def body(self):
        try:
            n = int(self.headers.get('Content-Length','0'))
            if n > 65536: return {}
            return json.loads(self.rfile.read(n) or b'{}')
        except Exception: return {}
    def current_user(self, c):
        token = self.headers.get('Authorization','').removeprefix('Bearer ').strip()
        row = c.execute('SELECT u.* FROM sessions s JOIN users u ON u.phone=s.phone WHERE s.token=? AND s.verified=1 ORDER BY s.created DESC LIMIT 1',(token,)).fetchone()
        return row
    def do_OPTIONS(self): self.send(204,{})
    def do_GET(self):
        if self.path == '/health': return self.send(200, {'ok':True,'service':'LAZERGRAM API'})
        with db() as c:
            me = self.current_user(c)
            if not me: return self.send(401, {'ok':False,'error':'unauthorized'})
            if self.path == '/me': return self.send(200, {'ok':True,'user':dict(me)})
            if self.path == '/contacts':
                rows = c.execute('SELECT u.id,u.first_name,u.last_name,u.username,u.avatar_url FROM contacts x JOIN users u ON u.id=x.contact_id WHERE x.user_id=? ORDER BY u.username',(me['id'],)).fetchall()
                return self.send(200, {'ok':True,'contacts':[dict(x) for x in rows]})
            if self.path.startswith('/messages?'):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query); other = q.get('user_id',[''])[0]
                try: other_id=int(other)
                except: return self.send(400, {'ok':False,'error':'user_id_required'})
                rows = c.execute('SELECT id,sender_id,recipient_id,body,created FROM messages WHERE (sender_id=? AND recipient_id=?) OR (sender_id=? AND recipient_id=?) ORDER BY id LIMIT 500',(me['id'],other_id,other_id,me['id'])).fetchall()
                return self.send(200, {'ok':True,'messages':[dict(x) for x in rows]})
        self.send(404, {'ok':False,'error':'not_found'})
    def do_POST(self):
        b=self.body(); path=self.path
        if path == '/request_code':
            phone=norm_phone(b.get('phone'))
            if not phone: return self.send(400, {'ok':False,'error':'invalid_phone'})
            with db() as c: row=c.execute('SELECT created FROM codes WHERE phone=?',(phone,)).fetchone()
            return self.send(200, {'ok':bool(row and time.time()-row['created']<=OTP_TTL), 'message':'Код должен быть запрошен у @LazergramAuthBot'})
        if path == '/verify':
            phone=norm_phone(b.get('phone')); code=str(b.get('code','')).strip()
            if not phone or not re.fullmatch(r'\d{6}',code): return self.send(400, {'ok':False,'error':'invalid_input'})
            with db() as c:
                row=c.execute('SELECT * FROM codes WHERE phone=?',(phone,)).fetchone()
                if not row: return self.send(200, {'ok':False,'error':'no_code'})
                if time.time()-row['created']>OTP_TTL:
                    c.execute('DELETE FROM codes WHERE phone=?',(phone,)); return self.send(200, {'ok':False,'error':'expired'})
                if not secrets.compare_digest(row['code'],code): return self.send(200, {'ok':False,'error':'wrong_code'})
                c.execute('DELETE FROM codes WHERE phone=?',(phone,)); token=secrets.token_urlsafe(32)
                c.execute('INSERT INTO sessions(token,phone,created,verified) VALUES(?,?,?,1)',(token,phone,time.time()))
                return self.send(200, {'ok':True,'token':token,'telegram_id':row['telegram_id'],'registered':bool(c.execute('SELECT 1 FROM users WHERE phone=?',(phone,)).fetchone())})
        if path == '/register':
            token=str(b.get('token','')); first=str(b.get('first_name','')).strip(); last=str(b.get('last_name','')).strip(); username=str(b.get('username','')).strip().lstrip('@'); avatar=str(b.get('avatar_url','')).strip()
            if not first or not re.fullmatch(r'[A-Za-z0-9_]{4,32}',username): return self.send(400, {'ok':False,'error':'name_required_or_bad_username'})
            with db() as c:
                s=c.execute('SELECT * FROM sessions WHERE token=? AND verified=1',(token,)).fetchone()
                if not s: return self.send(401, {'ok':False,'error':'invalid_session'})
                try:
                    c.execute('INSERT INTO users(phone,telegram_id,first_name,last_name,username,avatar_url,created) VALUES(?,?,?,?,?,?,?)',(s['phone'],str(b.get('telegram_id','')),first,last,username,avatar,time.time()))
                except sqlite3.IntegrityError: return self.send(409, {'ok':False,'error':'phone_or_username_taken'})
                u=c.execute('SELECT * FROM users WHERE phone=?',(s['phone'],)).fetchone()
                return self.send(201, {'ok':True,'user':dict(u)})
        with db() as c:
            me=self.current_user(c)
            if not me: return self.send(401, {'ok':False,'error':'unauthorized'})
            if path == '/contacts/add':
                username=str(b.get('username','')).strip().lstrip('@')
                other=c.execute('SELECT id FROM users WHERE username=?',(username,)).fetchone()
                if not other: return self.send(404, {'ok':False,'error':'user_not_found'})
                if other['id']==me['id']: return self.send(400, {'ok':False,'error':'cannot_add_self'})
                c.execute('INSERT OR IGNORE INTO contacts(user_id,contact_id,created) VALUES(?,?,?)',(me['id'],other['id'],time.time()))
                c.execute('INSERT OR IGNORE INTO contacts(user_id,contact_id,created) VALUES(?,?,?)',(other['id'],me['id'],time.time()))
                return self.send(200, {'ok':True,'contact_id':other['id']})
            if path == '/messages/send':
                try: rid=int(b.get('recipient_id'))
                except: return self.send(400, {'ok':False,'error':'recipient_id_required'})
                body=str(b.get('body','')).strip()
                if not body or len(body)>4000: return self.send(400, {'ok':False,'error':'message_must_be_1_to_4000_chars'})
                if not c.execute('SELECT 1 FROM users WHERE id=?',(rid,)).fetchone(): return self.send(404, {'ok':False,'error':'recipient_not_found'})
                cur=c.execute('INSERT INTO messages(sender_id,recipient_id,body,created) VALUES(?,?,?,?)',(me['id'],rid,body,time.time()))
                return self.send(201, {'ok':True,'message_id':cur.lastrowid})
        self.send(404, {'ok':False,'error':'not_found'})
    def log_message(self,*args): pass

if __name__ == '__main__':
    init_db()
    if BOT_TOKEN: threading.Thread(target=bot_loop,daemon=True).start()
    else: print('WARNING: LAZER_BOT_TOKEN missing; HTTP API starts, Telegram bot is disabled.',flush=True)
    print(f'LAZERGRAM API listening on 0.0.0.0:{PORT}',flush=True)
    ThreadingHTTPServer(('0.0.0.0',PORT),API).serve_forever()
