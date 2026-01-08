import asyncio
import logging
import os
import json
import signal
import random
import time
import psycopg2 # تم إضافة المكتبة للربط بالقاعدة
from psycopg2.extras import RealDictCursor
from telethon import TelegramClient
from telethon.tl.patched import MessageService
from telethon.errors.rpcerrorlist import FloodWaitError

# --- إعدادات الحسابات الثلاثة (لم تتغير) ---
ACCOUNTS = [
    {
        'name': 'account1',
        'api_id': 1626016,
        'api_hash': '76548596875fb99cca5c77fa2b11fc92',
        'session': 'account1_session',
        'source_chat': 'cozmoBooks',
        'to_chat': 'akooaaj',
    },
    {
        'name': 'account2',
        'api_id': 37455278,
        'api_hash': '5432caa3c48372d0992142a8ed6dbef4',
        'session': 'account2_session',
        'source_chat': 'cozmoBooks',
        'to_chat': 'akooaaj',
    },
    {
        'name': 'account3',
        'api_id': 32011443,
        'api_hash': '0b502613aaee6cf952fc801e2aa2b79a',
        'session': 'account3_session',
        'source_chat': 'cozmoBooks',
        'to_chat': 'akooaaj',
    }
]

logging.basicConfig(format='%(asctime)s - %(levelname)s - %(message)s', level=logging.INFO)

# جلب رابط قاعدة البيانات من Railway
DATABASE_URL = os.getenv('DATABASE_URL')
should_stop = False
DELAY_PATTERN = [0.1, 0.3, 0.5, 0.2, 0.3, 0.7, 0.4]

def init_db():
    """تهيئة قاعدة البيانات عند التشغيل الأول"""
    conn = psycopg2.connect(DATABASE_URL)
    cur = conn.cursor()
    cur.execute('''CREATE TABLE IF NOT EXISTS project_progress (id int PRIMARY KEY, data jsonb)''')
    cur.execute("SELECT COUNT(*) FROM project_progress")
    if cur.fetchone()[0] == 0:
        # وضع بيانات التقدم الحالية التي زودتني بها
        initial_data = {
            "last_id": 166867,
            "starting_point": 37880,
            "current_account": "account1",
            "msg_counter": 0,
            "last_successful_account": "account2",
            "delay_index": 0
        }
        cur.execute("INSERT INTO project_progress (id, data) VALUES (1, %s)", [json.dumps(initial_data)])
    conn.commit()
    cur.close()
    conn.close()

def get_progress():
    """قراءة التقدم من القاعدة"""
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("SELECT data FROM project_progress WHERE id = 1")
        row = cur.fetchone()
        cur.close()
        conn.close()
        return row['data'] if row else {}
    except Exception as e:
        logging.error(f"❌ خطأ في قراءة القاعدة: {e}")
        return {}

def save_progress_safe(data):
    """حفظ التقدم في القاعدة"""
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor()
        cur.execute("UPDATE project_progress SET data = %s WHERE id = 1", [json.dumps(data)])
        conn.commit()
        cur.close()
        conn.close()
        return True
    except Exception as e:
        logging.error(f"❌ خطأ في حفظ التقدم: {e}")
        return False

# باقي الدوال (get_last_id, save_last_id, etc.) ستقوم الآن باستدعاء save_progress_safe المعدلة تلقائياً
# تم الاحتفاظ بنفس المنطق البرمجي تماماً كما في الملف الأصلي

def signal_handler(signum, frame):
    global should_stop
    logging.info("🛑 تلقي إشارة إيقاف...")
    should_stop = True

signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)

def save_progress(data):
    for attempt in range(3):
        if save_progress_safe(data): return True
        time.sleep(0.5)
    return False

def get_last_id():
    return get_progress().get('last_id', 0)

def save_last_id(current_id):
    global should_stop
    progress = get_progress()
    progress['last_id'] = current_id
    progress['timestamp'] = time.time()
    save_progress(progress)
    if should_stop: raise KeyboardInterrupt("إيقاف بطلب المستخدم")

def save_account_counter(account_name, msg_counter, msg_index=0):
    global should_stop
    progress = get_progress()
    progress['current_account'] = account_name
    progress['msg_counter'] = msg_counter
    progress['delay_index'] = msg_index % len(DELAY_PATTERN)
    progress['last_update'] = time.time()
    if msg_counter >= 1000: progress['last_successful_account'] = account_name
    save_progress(progress)
    if should_stop: raise KeyboardInterrupt("إيقاف بطلب المستخدم")

def get_account_counter(): return get_progress().get('msg_counter', 0)
def get_delay_index(): return get_progress().get('delay_index', 0)
def get_current_account(): return get_progress().get('current_account', 'account1')
def get_last_successful_account(): return get_progress().get('last_successful_account', 'account1')

async def login_all_accounts():
    logging.info("🔐 بدء تسجيل الدخول...")
    for account in ACCOUNTS:
        try:
            async with TelegramClient(account['session'], account['api_id'], account['api_hash']) as client:
                await client.connect()
                if not await client.is_user_authorized():
                    logging.warning(f"[{account['name']}] الحساب يحتاج تسجيل دخول يدوي أول مرة!")
                else:
                    me = await client.get_me()
                    logging.info(f"[{account['name']}] ✅ جاهز: {me.first_name}")
        except Exception as e: logging.error(f"[{account['name']}] خطأ: {e}")

def get_delay_for_message(msg_index):
    delay_idx = msg_index % len(DELAY_PATTERN)
    delay = DELAY_PATTERN[delay_idx] * random.uniform(0.9, 1.1)
    return delay, delay_idx

async def forward_for_account(account_config):
    global should_stop
    name = account_config['name']
    last_saved_id = get_last_id()
    msg_counter = get_account_counter()
    delay_index = get_delay_index()
    
    async with TelegramClient(account_config['session'], account_config['api_id'], account_config['api_hash']) as client:
        try:
            source = await client.get_entity(account_config['source_chat'])
            async for message in client.iter_messages(source, min_id=last_saved_id, reverse=True):
                if should_stop: raise KeyboardInterrupt()
                if isinstance(message, MessageService): continue
                
                await client.send_message(account_config['to_chat'], message)
                save_last_id(message.id)
                msg_counter += 1
                save_account_counter(name, msg_counter, delay_index)
                
                logging.info(f"[{name}] ✅ تم نقل: {message.id} | العداد: {msg_counter}/1000")
                delay, delay_index = get_delay_for_message(msg_counter - 1)
                await asyncio.sleep(delay)
                
                if msg_counter >= 1000:
                    save_account_counter(name, 0, 0)
                    return True, msg_counter, False, False
            return False, msg_counter, True, False
        except FloodWaitError as fwe:
            await asyncio.sleep(fwe.seconds + 30)
            return False, msg_counter, False, True
        except Exception as e:
            logging.error(f"[{name}] خطأ: {e}")
            return False, msg_counter, False, False

async def manager():
    global should_stop
    init_db() # تشغيل تهيئة القاعدة
    while not should_stop:
        curr_name = get_current_account()
        idx = next((i for i, a in enumerate(ACCOUNTS) if a['name'] == curr_name), 0)
        account = ACCOUNTS[idx]
        
        try:
            comp_1000, count, end, flood = await forward_for_account(account)
            if end: logging.info("🎉 اكتمل نقل جميع الرسائل!"); break
            
            # التبديل للحساب التالي
            new_idx = (idx + 1) % len(ACCOUNTS)
            save_account_counter(ACCOUNTS[new_idx]['name'], 0, 0)
            logging.info(f"⏳ تبديل إلى {ACCOUNTS[new_idx]['name']} بعد 3 دقائق...")
            await asyncio.sleep(180)
        except KeyboardInterrupt: break
        except Exception as e: logging.error(f"مدير: {e}"); await asyncio.sleep(10)

async def main():
    await login_all_accounts()
    await manager()

if __name__ == "__main__":
    try: asyncio.run(main())
    except: pass
