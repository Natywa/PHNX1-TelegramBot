import os, csv, sqlite3, asyncio
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message, KeyboardButton, ReplyKeyboardMarkup
from aiogram.enums.parse_mode import ParseMode
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("TELEGRAM_TOKEN", "")
ADMIN_IDS = [int(x) for x in os.getenv("ADMINS","").replace(" ","").split(",") if x]
if not TOKEN:
    raise SystemExit("Set TELEGRAM_TOKEN env var")

DB_PATH = "phnx1.db"

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = db(); cur = conn.cursor()
    cur.executescript("""
CREATE TABLE IF NOT EXISTS guests_auth (
    tg_id INTEGER PRIMARY KEY,
    phone TEXT,
    ref TEXT
);
CREATE TABLE IF NOT EXISTS guides (
    curator_login TEXT PRIMARY KEY,
    name TEXT, phone TEXT, whatsapp TEXT, telegram TEXT
);
CREATE TABLE IF NOT EXISTS arrivals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref TEXT, surname TEXT, name TEXT, hotel TEXT,
    date_arr TEXT, flight TEXT, time_arr TEXT, apt TEXT, room TEXT,
    curator_login TEXT
);
CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    surname TEXT, name TEXT, hotel TEXT,
    excursion_name TEXT, excursion_date TEXT,
    pax_adl INTEGER, pax_chd INTEGER, pax_inf INTEGER,
    status TEXT, ref TEXT
);
CREATE TABLE IF NOT EXISTS pickups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    surname TEXT, name TEXT, hotel TEXT,
    excursion_name TEXT, excursion_date TEXT,
    pickup_time TEXT, meeting_point TEXT,
    exc_guide_name TEXT, exc_guide_phone TEXT, exc_guide_whatsapp TEXT, exc_guide_telegram TEXT,
    ref TEXT
);
CREATE TABLE IF NOT EXISTS departures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref TEXT NOT NULL,
    surname TEXT, name TEXT,
    date_dep TEXT, pickup_time TEXT, meeting_point TEXT,
    coordinator_name TEXT, coordinator_phone TEXT,
    hotel TEXT, room TEXT
);
CREATE TABLE IF NOT EXISTS catalog (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name_ru TEXT, short_desc TEXT, includes TEXT, days_text TEXT, status TEXT
);
""")
    conn.commit(); conn.close()

init_db()

def main_menu(linked: bool):
    kb = [
        [KeyboardButton(text="📇 Мой куратор")],
        [KeyboardButton(text="🗓 Мои экскурсии"), KeyboardButton(text="✈️ Мой вылет")],
        [KeyboardButton(text="📖 Каталог")],
    ]
    if not linked:
        kb.append([KeyboardButton(text="🔗 Привязать бронь (REF)")])
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def request_phone_kb():
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Отправить номер телефона", request_contact=True)]],
        resize_keyboard=True, one_time_keyboard=True
    )

def get_guest(tg_id: int):
    conn = db(); cur = conn.cursor()
    cur.execute("SELECT * FROM guests_auth WHERE tg_id=?", (tg_id,))
    row = cur.fetchone(); conn.close()
    return dict(row) if row else None

def upsert_guest(tg_id: int, phone: str|None):
    conn = db(); cur = conn.cursor()
    cur.execute("INSERT OR IGNORE INTO guests_auth(tg_id, phone, ref) VALUES(?,?,?)", (tg_id, phone or "", None))
    if phone:
        cur.execute("UPDATE guests_auth SET phone=? WHERE tg_id=?", (phone, tg_id))
    conn.commit(); conn.close()

def link_booking(tg_id: int, ref: str, s_pref: str, n_pref: str) -> bool:
    conn = db(); cur = conn.cursor()
    cur.execute("""SELECT ref FROM arrivals WHERE lower(ref)=lower(?) 
                   AND lower(surname) LIKE lower(?)||'%' AND lower(name) LIKE lower(?)||'%'""",
                (ref.strip(), s_pref.strip(), n_pref.strip()))
    ok = cur.fetchone() is not None
    if ok:
        cur.execute("UPDATE guests_auth SET ref=? WHERE tg_id=?", (ref.strip(), tg_id))
        conn.commit()
    conn.close()
    return ok

def curator_by_ref(ref: str):
    conn = db(); cur = conn.cursor()
    cur.execute("SELECT curator_login FROM arrivals WHERE lower(ref)=lower(?) ORDER BY id DESC", (ref,))
    row = cur.fetchone()
    if not row: conn.close(); return None
    cur.execute("SELECT * FROM guides WHERE curator_login=?", (row["curator_login"],))
    g = cur.fetchone(); conn.close()
    return dict(g) if g else None

def excursions_by_ref(ref: str):
    conn = db(); cur = conn.cursor()
    cur.execute("SELECT surname,hotel FROM arrivals WHERE lower(ref)=lower(?) ORDER BY id DESC", (ref,))
    base = cur.fetchone()
    if not base: conn.close(); return []
    surname, hotel = base["surname"], base["hotel"]
    cur.execute("""SELECT * FROM reservations WHERE lower(surname)=lower(?) AND lower(hotel)=lower(?) ORDER BY excursion_date""",
                (surname, hotel))
    res = [dict(r) for r in cur.fetchall()]
    out = []
    for r in res:
        cur.execute("""SELECT * FROM pickups WHERE lower(surname)=lower(?) AND lower(hotel)=lower(?) 
                       AND lower(excursion_name)=lower(?) AND excursion_date=?""",
                    (surname, hotel, r["excursion_name"], r["excursion_date"]))
        p = cur.fetchone()
        item = dict(r)
        if p:
            p = dict(p)
            item.update({
                "pickup_time": p.get("pickup_time",""),
                "meeting_point": p.get("meeting_point",""),
                "exc_guide_name": p.get("exc_guide_name",""),
                "exc_guide_phone": p.get("exc_guide_phone",""),
                "exc_guide_whatsapp": p.get("exc_guide_whatsapp",""),
                "exc_guide_telegram": p.get("exc_guide_telegram",""),
            })
        out.append(item)
    conn.close()
    return out

def departure_by_ref(ref: str):
    conn = db(); cur = conn.cursor()
    cur.execute("SELECT * FROM departures WHERE lower(ref)=lower(?) ORDER BY id DESC", (ref,))
    row = cur.fetchone(); conn.close()
    return dict(row) if row else None

def catalog_list():
    conn = db(); cur = conn.cursor()
    cur.execute("SELECT * FROM catalog WHERE coalesce(status,'ACTIVE')!='HIDE' ORDER BY id")
    rows = [dict(r) for r in cur.fetchall()]; conn.close()
    return rows

def import_csv(file_path: str, kind: str) -> tuple[int, int]:
    import csv
    ok = 0; skip = 0
    with open(file_path, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    conn = db(); cur = conn.cursor()

    if kind == "guides":
        need = ["CURATOR_LOGIN","CURATOR_NAME","CURATOR_PHONE"]
        for r in rows:
            if any(k not in r for k in need): 
                skip += 1; 
                continue
            cur.execute("""INSERT INTO guides(curator_login,name,phone,whatsapp,telegram)
                           VALUES(?,?,?,?,?)
                           ON CONFLICT(curator_login) DO UPDATE SET name=excluded.name, phone=excluded.phone, whatsapp=excluded.whatsapp, telegram=excluded.telegram
                        """, (r["CURATOR_LOGIN"].strip(), r["CURATOR_NAME"].strip(), r["CURATOR_PHONE"].strip(),
                              (r.get("CURATOR_WHATSAPP") or "").strip(), (r.get("CURATOR_TELEGRAM") or "").strip()))
            ok += 1

    elif kind == "arrivals":
        need = ["REF","SURNAME","NAME","HOTEL"]
        for r in rows:
            if any(k not in r for k in need): 
                skip += 1; 
                continue
            cur.execute("""INSERT INTO arrivals(ref,surname,name,hotel,date_arr,flight,time_arr,apt,room,curator_login)
                           VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (r["REF"].strip(), r["SURNAME"].strip(), r["NAME"].strip(), r["HOTEL"].strip(),
                         (r.get("DATE_ARR") or "").strip(), (r.get("FLIGHT") or "").strip(), (r.get("TIME_ARR") or "").strip(),
                         (r.get("APT") or "").strip(), (r.get("ROOM") or "").strip(), (r.get("GUIDE_LOGIN") or "").strip()))
            ok += 1

    elif kind == "reservations":
        need = ["SURNAME","NAME","HOTEL","EXCURSION_NAME","EXCURSION_DATE"]
        for r in rows:
            if any(k not in r for k in need): 
                skip += 1; 
                continue
            cur.execute("""INSERT INTO reservations(surname,name,hotel,excursion_name,excursion_date,pax_adl,pax_chd,pax_inf,status,ref)
                           VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (r["SURNAME"].strip(), r["NAME"].strip(), r["HOTEL"].strip(), r["EXCURSION_NAME"].strip(), r["EXCURSION_DATE"].strip(),
                         int(r.get("PAX_ADL") or 0), int(r.get("PAX_CHL") or r.get("PAX_CHD") or 0), int(r.get("PAX_INF") or 0),
                         (r.get("STATUS") or "CONFIRMED").strip(), (r.get("REF") or "").strip()))
            ok += 1

    elif kind == "pickups":
        need = ["SURNAME","NAME","HOTEL","EXCURSION_NAME","EXCURSION_DATE","PICKUP_TIME","MEETING_POINT"]
        for r in rows:
            if any(k not in r for k in need): 
                skip += 1; 
                continue
            cur.execute("""INSERT INTO pickups(surname,name,hotel,excursion_name,excursion_date,pickup_time,meeting_point,
                           exc_guide_name,exc_guide_phone,exc_guide_whatsapp,exc_guide_telegram,ref)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (r["SURNAME"].strip(), r["NAME"].strip(), r["HOTEL"].strip(), r["EXCURSION_NAME"].strip(), r["EXCURSION_DATE"].strip(),
                         r["PICKUP_TIME"].strip(), r["MEETING_POINT"].strip(), (r.get("EXC_GUIDE_NAME") or "").strip(),
                         (r.get("EXC_GUIDE_PHONE") or "").strip(), (r.get("EXC_GUIDE_WHATSAPP") or "").strip(), (r.get("EXC_GUIDE_TELEGRAM") or "").strip(),
                         (r.get("REF") or "").strip()))
            ok += 1

    elif kind == "departures":
        need = ["REF","DATE_DEP","PICKUP_TIME","MEETING_POINT","COORDINATOR_NAME","COORDINATOR_PHONE"]
        for r in rows:
            if any(k not in r for k in need): 
                skip += 1; 
                continue
            cur.execute("""INSERT INTO departures(ref,surname,name,date_dep,pickup_time,meeting_point,coordinator_name,coordinator_phone,hotel,room)
                           VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (r["REF"].strip(), (r.get("SURNAME") or "").strip(), (r.get("NAME") or "").strip(), r["DATE_DEP"].strip(),
                         r["PICKUP_TIME"].strip(), r["MEETING_POINT"].strip(), r["COORDINATOR_NAME"].strip(), r["COORDINATOR_PHONE"].strip(),
                         (r.get("HOTEL") or "").strip(), (r.get("ROOM") or "").strip()))
            ok += 1

    elif kind == "catalog":
        need = ["EXCURSION_NAME_RU","SHORT_DESC","INCLUDES","DAYS_TEXT"]
        for r in rows:
            if any(k not in r for k in need): 
                skip += 1; 
                continue
            cur.execute("""INSERT INTO catalog(name_ru,short_desc,includes,days_text,status)
                           VALUES(?,?,?,?,?)""",
                        (r["EXCURSION_NAME_RU"].strip(), (r.get("SHORT_DESC") or "").strip(), (r.get("INCLUDES") or "").strip(), (r.get("DAYS_TEXT") or "").strip(),
                         (r.get("STATUS") or "ACTIVE").strip()))
            ok += 1

    conn.commit(); conn.close()
    return ok, skip

bot = Bot(TOKEN, parse_mode=ParseMode.HTML)
dp = Dispatcher()

@dp.message(CommandStart())
async def start(m: Message):
    g = get_guest(m.from_user.id)
    if not g or not g.get("phone"):
        await m.answer("Привет! Чтобы продолжить, поделись номером телефона (кнопка ниже).", reply_markup=request_phone_kb())
    else:
        linked = bool(g.get("ref"))
        await m.answer("Готово. Выберите действие ⤵️", reply_markup=main_menu(linked))

@dp.message(F.contact)
async def got_contact(m: Message):
    if not m.contact or not m.contact.phone_number:
        await m.answer("Не вижу номера телефона. Попробуйте ещё раз.", reply_markup=request_phone_kb()); return
    upsert_guest(m.from_user.id, m.contact.phone_number)
    await m.answer("Спасибо! Теперь можно привязать бронь или открыть меню.", reply_markup=main_menu(False))

@dp.message(F.text == "🔗 Привязать бронь (REF)")
async def link_ref_start(m: Message):
    await m.answer("Отправьте в одном сообщении:\n<code>REF, Фамилия(первые буквы), Имя(первые буквы)</code>\nНапример:\n<code>90247975, Ива, Ива</code>")

@dp.message(F.text.regexp(r"^\s*\w+.*,\s*\w+.*,\s*\w+.*$"))
async def link_ref_process(m: Message):
    parts = [p.strip() for p in m.text.split(",")]
    if len(parts) != 3:
        return
    ref, sp, np = parts
    ok = link_booking(m.from_user.id, ref, sp, np)
    if ok:
        await m.answer("Бронь привязана ✅", reply_markup=main_menu(True))
    else:
        await m.answer("Не нашла бронь. Проверьте REF и первые буквы ФИО.")

@dp.message(F.text == "📇 Мой куратор")
async def my_curator(m: Message):
    g = get_guest(m.from_user.id)
    if not g or not g.get("ref"):
        await m.answer("Сначала привяжите бронь (кнопка «🔗 Привязать бронь (REF)»)."); return
    cu = curator_by_ref(g["ref"])
    if not cu:
        await m.answer("Куратор пока не назначен."); return
    lines = [f"<b>{cu.get('name','')}</b>"]
    if cu.get("phone"): lines.append(f"📞 <a href='tel:{cu['phone']}'>{cu['phone']}</a>")
    if cu.get("whatsapp"): lines.append(f"💬 <a href='https://wa.me/{cu['whatsapp'].lstrip('+')}'>WhatsApp</a>")
    if cu.get("telegram"): lines.append(f"✈️ <a href='https://t.me/{cu['telegram'].lstrip('@')}'>Telegram</a>")
    await m.answer("\n".join(lines), disable_web_page_preview=True)

@dp.message(F.text == "🗓 Мои экскурсии")
async def my_excursions(m: Message):
    g = get_guest(m.from_user.id)
    if not g or not g.get("ref"):
        await m.answer("Сначала привяжите бронь."); return
    exs = excursions_by_ref(g["ref"])
    if not exs:
        await m.answer("Пока нет экскурсий."); return
    for ex in exs:
        lines = [f"<b>{ex['excursion_name']}</b> — {ex['excursion_date']}"]
        if ex.get("pickup_time"): lines.append(f"⏰ Пикап: {ex['pickup_time']}")
        if ex.get("meeting_point"): lines.append(f"📍 Точка: {ex['meeting_point']}")
        guide_parts = []
        if ex.get("exc_guide_name"): guide_parts.append(ex['exc_guide_name'])
        if ex.get("exc_guide_phone"): guide_parts.append(ex['exc_guide_phone'])
        if guide_parts: lines.append("👤 Гид: " + " — ".join(guide_parts))
        if ex.get("exc_guide_whatsapp"): lines.append(f"💬 <a href='https://wa.me/{ex['exc_guide_whatsapp'].lstrip('+')}'>WhatsApp</a>")
        if ex.get("exc_guide_telegram"): lines.append(f"✈️ <a href='https://t.me/{ex['exc_guide_telegram'].lstrip('@')}'>Telegram</a>")
        await m.answer("\n".join(lines), disable_web_page_preview=True)

@dp.message(F.text == "✈️ Мой вылет")
async def my_departure(m: Message):
    g = get_guest(m.from_user.id)
    if not g or not g.get("ref"):
        await m.answer("Сначала привяжите бронь."); return
    conn = db(); cur = conn.cursor()
    cur.execute("SELECT * FROM departures WHERE lower(ref)=lower(?) ORDER BY id DESC", (g["ref"],))
    dep = cur.fetchone(); conn.close()
    if not dep:
        await m.answer("Пока нет данных по вылету."); return
    dep = dict(dep)
    lines = [f"📅 {dep.get('date_dep','')}",
             f"⏰ Пикап: {dep.get('pickup_time','')}",
             f"📍 {dep.get('meeting_point','')}"]
    coord = " — ".join([s for s in [dep.get('coordinator_name',''), dep.get('coordinator_phone','')] if s])
    if coord.strip(): lines.append("👤 Координатор: " + coord)
    await m.answer("\n".join(lines))

@dp.message(F.text == "📖 Каталог")
async def catalog(m: Message):
    items = catalog_list()
    if not items:
        await m.answer("Каталог пуст."); return
    for it in items[:20]:
        lines = [f"<b>{it['name_ru']}</b>"]
        if it.get("short_desc"): lines.append(it["short_desc"])
        if it.get("includes"): lines.append("Включено: " + it["includes"])
        if it.get("days_text"): lines.append("Дни: " + it["days_text"])
        await m.answer("\n".join(lines))

@dp.message(F.document, F.caption.regexp(r"^/import\s+(guides|arrivals|reservations|pickups|departures|catalog)\s*$"))
async def import_csv_handler(m: Message):
    kind = m.caption.split()[1].strip().lower()
    if m.from_user.id not in ADMIN_IDS:
        await m.answer("Только администратор может импортировать."); return
    file = await m.bot.get_file(m.document.file_id)
    temp_path = f"/tmp/{m.document.file_unique_id}.csv"
    await m.bot.download_file(file.file_path, temp_path)
    try:
        ok, skip = import_csv(temp_path, kind)
        await m.answer(f"Импорт {kind}: OK={ok}, пропущено={skip}")
    except Exception as e:
        await m.answer(f"Ошибка импорта: {e}")

@dp.message()
async def fallback(m: Message):
    g = get_guest(m.from_user.id)
    if not g or not g.get("phone"):
        await m.answer("Сначала поделитесь номером телефона.", reply_markup=request_phone_kb())
        return
    await m.answer("Выберите действие в меню ниже ⤵️", reply_markup=main_menu(bool(g.get("ref"))))

async def main():
    await dp.start_polling(Bot(TOKEN, parse_mode=ParseMode.HTML))

if __name__ == "__main__":
    asyncio.run(main())
