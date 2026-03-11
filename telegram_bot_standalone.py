"""
🚀 CRYPTO SIGNALS PRO BOT v3.0 (STANDALONE + QUANTUM)
Профессиональный бот для криптотрейдинга с квантовым подтверждением
Версия для запуска на любом сервере (без AI)
"""

import asyncio
import logging
import json
import os
import random
import hashlib
from datetime import datetime, timedelta
from typing import Dict, List

from aiogram import Bot, Dispatcher, Router, F
from aiogram.types import (
    Message, CallbackQuery, 
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton
)
from aiogram.filters import Command
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

import aiohttp
import numpy as np
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from dotenv import load_dotenv

# ================= КВАНТОВЫЙ МОДУЛЬ =================
from qiskit_ibm_runtime import QiskitRuntimeService, Sampler
from qiskit import QuantumCircuit, transpile

async def quantum_confirm(symbol="BTC", price=0, rsi=50):
    """
    Запрашивает у реального кванта подтверждение.
    Возвращает True (можно торговать) или False (пропустить).
    """
    try:
        service = QiskitRuntimeService(channel="ibm_quantum_platform")
        backend = service.least_busy(operational=True, simulator=False)
        
        qc = QuantumCircuit(3, 3)
        
        # Кубит 0 — цена (выше/ниже 60k)
        if price < 60000:
            qc.x(0)
        else:
            qc.h(0)
        
        # Кубит 1 — RSI
        if rsi < 40:
            qc.x(1)
        elif rsi > 60:
            qc.h(1)
        else:
            qc.x(1)
        
        # Кубит 2 — шум (всегда случайность)
        qc.h(2)
        
        qc.measure([0,1,2], [0,1,2])
        
        qc_transpiled = transpile(qc, backend)
        job = Sampler(backend).run([qc_transpiled], shots=1000)
        result = job.result()
        counts = result[0].data.c.get_counts()
        best = max(counts, key=counts.get)
        
        ones = best.count("1")
        return ones >= 2
    except Exception as e:
        logging.error(f"Квант ошибка: {e}")
        return True  # если квант упал — пропускаем

load_dotenv()

# ================= НАСТРОЙКИ =================
API_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
BYBIT_WALLET = os.environ["BYBIT_WALLET"]

# Файлы данных
DATA_DIR = "./bot_data"
VIP_FILE = f"{DATA_DIR}/vip_users.json"
STATS_FILE = f"{DATA_DIR}/signal_stats.json"
USERS_FILE = f"{DATA_DIR}/users.json"
REFERRALS_FILE = f"{DATA_DIR}/referrals.json"

# ================= ЛОГИРОВАНИЕ =================
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ================= ИНИЦИАЛИЗАЦИЯ =================
bot = Bot(token=API_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
storage = MemoryStorage()
dp = Dispatcher(storage=storage)
router = Router()
dp.include_router(router)
scheduler = AsyncIOScheduler()

# ================= FSM STATES =================
class BroadcastStates(StatesGroup):
    waiting_message = State()

# ================= УТИЛИТЫ =================
def ensure_data_dir():
    os.makedirs(DATA_DIR, exist_ok=True)

def load_json(filepath: str, default: dict = None) -> dict:
    ensure_data_dir()
    if default is None:
        default = {}
    try:
        if os.path.exists(filepath):
            with open(filepath, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception as e:
        logger.error(f"Error loading {filepath}: {e}")
    return default

def save_json(filepath: str, data: dict):
    ensure_data_dir()
    try:
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Error saving {filepath}: {e}")

def get_vip_users() -> list:
    data = load_json(VIP_FILE, {"vip": [ADMIN_ID]})
    return data.get("vip", [ADMIN_ID])

def add_vip_user(user_id: int, days: int = 30):
    data = load_json(VIP_FILE, {"vip": [], "expiry": {}})
    if user_id not in data["vip"]:
        data["vip"].append(user_id)
    data["expiry"][str(user_id)] = (datetime.now() + timedelta(days=days)).isoformat()
    save_json(VIP_FILE, data)

def is_vip(user_id: int) -> bool:
    if user_id == ADMIN_ID:
        return True
    data = load_json(VIP_FILE, {"vip": [], "expiry": {}})
    if user_id not in data.get("vip", []):
        return False
    expiry = data.get("expiry", {}).get(str(user_id))
    if expiry:
        if datetime.fromisoformat(expiry) < datetime.now():
            return False
    return True

def generate_ref_code(user_id: int) -> str:
    return hashlib.md5(f"{user_id}_crypto_pro".encode()).hexdigest()[:8].upper()

def get_ref_link(user_id: int) -> str:
    code = generate_ref_code(user_id)
    bot_username = "YOUR_BOT_USERNAME"  # Замените на username вашего бота
    return f"https://t.me/{bot_username}?start=ref_{code}"

def register_user(user_id: int, username: str = None, ref_code: str = None):
    users = load_json(USERS_FILE, {"users": {}})
    if str(user_id) not in users["users"]:
        users["users"][str(user_id)] = {
            "username": username,
            "joined": datetime.now().isoformat(),
            "signals_received": 0,
            "ref_code": generate_ref_code(user_id),
            "referred_by": None,
            "referrals_count": 0,
            "earnings": 0
        }
        if ref_code:
            referrals = load_json(REFERRALS_FILE, {"codes": {}, "refs": {}})
            if ref_code in referrals.get("codes", {}):
                referrer_id = referrals["codes"][ref_code]
                users["users"][str(user_id)]["referred_by"] = referrer_id
                if str(referrer_id) in users["users"]:
                    users["users"][str(referrer_id)]["referrals_count"] += 1
                if str(referrer_id) not in referrals["refs"]:
                    referrals["refs"][str(referrer_id)] = []
                referrals["refs"][str(referrer_id)].append(user_id)
                save_json(REFERRALS_FILE, referrals)
        
        referrals = load_json(REFERRALS_FILE, {"codes": {}, "refs": {}})
        referrals["codes"][generate_ref_code(user_id)] = user_id
        save_json(REFERRALS_FILE, referrals)
        save_json(USERS_FILE, users)
    return users["users"].get(str(user_id), {})

def get_user(user_id: int) -> dict:
    users = load_json(USERS_FILE, {"users": {}})
    return users["users"].get(str(user_id), {})

def get_stats() -> dict:
    return load_json(STATS_FILE, {"total_signals": 0, "history": [], "auto_signals_sent": 0})

def save_signal(signal_data: dict):
    stats = get_stats()
    stats["total_signals"] += 1
    stats["history"].append(signal_data)
    stats["history"] = stats["history"][-100:]
    save_json(STATS_FILE, stats)

def get_all_users() -> List[int]:
    users = load_json(USERS_FILE, {"users": {}})
    return [int(uid) for uid in users["users"].keys()]

# ================= API ФУНКЦИИ =================
async def get_crypto_prices() -> Dict:
    try:
        async with aiohttp.ClientSession() as session:
            url = "https://api.coingecko.com/api/v3/simple/price"
            params = {"ids": "bitcoin,ethereum", "vs_currencies": "usd", "include_24hr_change": "true"}
            async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                return await resp.json()
    except Exception as e:
        logger.error(f"Price API error: {e}")
        return None

async def get_fear_greed() -> Dict:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get('https://api.alternative.me/fng/?limit=1', timeout=aiohttp.ClientTimeout(total=10)) as resp:
                data = await resp.json()
                return data['data'][0]
    except:
        return {"value": 50, "value_classification": "Neutral"}

async def get_ohlc_data(coin: str = "bitcoin", days: int = 14) -> List:
    try:
        async with aiohttp.ClientSession() as session:
            url = f"https://api.coingecko.com/api/v3/coins/{coin}/ohlc"
            params = {"vs_currency": "usd", "days": days}
            async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                return await resp.json()
    except Exception as e:
        logger.error(f"OHLC API error: {e}")
        return None

def calculate_rsi(closes: List[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    closes = np.array(closes)
    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0)
    losses = np.where(deltas < 0, -deltas, 0)
    avg_gain = np.mean(gains[-period:])
    avg_loss = np.mean(losses[-period:])
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)

def calculate_ema(data: np.ndarray, period: int) -> float:
    if len(data) < period:
        return np.mean(data)
    multiplier = 2 / (period + 1)
    ema = np.mean(data[:period])
    for price in data[period:]:
        ema = (price - ema) * multiplier + ema
    return ema

def calculate_macd(closes: List[float]) -> Dict:
    if len(closes) < 26:
        return {"macd": 0, "signal": 0, "histogram": 0, "trend": "NEUTRAL"}
    closes = np.array(closes)
    ema12 = calculate_ema(closes, 12)
    ema26 = calculate_ema(closes, 26)
    macd_line = ema12 - ema26
    signal_line = macd_line * 0.9
    histogram = macd_line - signal_line
    if histogram > 0 and macd_line > signal_line:
        trend = "BULLISH"
    elif histogram < 0 and macd_line < signal_line:
        trend = "BEARISH"
    else:
        trend = "NEUTRAL"
    return {"macd": round(macd_line, 2), "signal": round(signal_line, 2), "histogram": round(histogram, 2), "trend": trend}

async def get_technical_analysis(coin: str = "bitcoin") -> Dict:
    ohlc = await get_ohlc_data(coin, 30)
    if not ohlc or len(ohlc) < 30:
        return None
    closes = [candle[4] for candle in ohlc]
    current_price = closes[-1]
    rsi = calculate_rsi(closes, 14)
    macd_data = calculate_macd(closes)
    ema9 = calculate_ema(np.array(closes), 9)
    ema21 = calculate_ema(np.array(closes), 21)
    
    signal = "NEUTRAL"
    strength = 50
    if rsi < 30:
        signal = "STRONG BUY"
        strength = 85
    elif rsi < 40:
        signal = "BUY"
        strength = 70
    elif rsi > 70:
        signal = "STRONG SELL"
        strength = 85
    elif rsi > 60:
        signal = "SELL"
        strength = 70
    
    if macd_data["trend"] == "BULLISH" and signal in ["BUY", "STRONG BUY", "NEUTRAL"]:
        strength += 10
        if signal == "NEUTRAL":
            signal = "BUY"
    elif macd_data["trend"] == "BEARISH" and signal in ["SELL", "STRONG SELL", "NEUTRAL"]:
        strength += 10
        if signal == "NEUTRAL":
            signal = "SELL"
    
    return {
        "price": round(current_price, 2),
        "rsi": rsi,
        "macd": macd_data["macd"],
        "macd_signal": macd_data["signal"],
        "macd_histogram": macd_data["histogram"],
        "macd_trend": macd_data["trend"],
        "ema9": round(ema9, 2),
        "ema21": round(ema21, 2),
        "ema_trend": "BULLISH" if ema9 > ema21 else "BEARISH",
        "signal": signal,
        "strength": min(strength, 95)
    }

def generate_signal(crypto: str = "BTC", user_vip: bool = False, technical_data: Dict = None) -> Dict:
    # Квантовое подтверждение
    import asyncio
    current_price = technical_data.get("price", 95000 if crypto == "BTC" else 3500) if technical_data else (95000 if crypto == "BTC" else 3500)
    rsi = technical_data.get("rsi", 50) if technical_data else 50
    if not asyncio.run(quantum_confirm(crypto, current_price, rsi)):
        return None

    if technical_data and isinstance(technical_data, dict):
        current_price = technical_data.get("price", 95000 if crypto == "BTC" else 3500)
        rsi = technical_data.get("rsi", 50)
        macd_trend = technical_data.get("macd_trend", "NEUTRAL")
        signal_strength = technical_data.get("strength", 50)
        ta_signal = technical_data.get("signal", "NEUTRAL")
    else:
        base_price = 95000 if crypto == "BTC" else 3500
        current_price = base_price * random.uniform(0.95, 1.05)
        rsi = 50
        macd_trend = "NEUTRAL"
        signal_strength = random.randint(60, 80)
        ta_signal = "NEUTRAL"
    
    if ta_signal in ["STRONG BUY", "BUY"]:
        direction = "LONG"
    elif ta_signal in ["STRONG SELL", "SELL"]:
        direction = "SHORT"
    elif rsi < 40 and macd_trend == "BULLISH":
        direction = "LONG"
    elif rsi > 60 and macd_trend == "BEARISH":
        direction = "SHORT"
    else:
        direction = random.choice(["LONG", "SHORT"])
    
    volatility = 0.003 if crypto == "BTC" else 0.004
    
    if direction == "LONG":
        entry = round(current_price * random.uniform(0.999, 1.001), 2)
        tp1 = round(entry * (1 + volatility), 2)
        tp2 = round(entry * (1 + volatility * 2), 2) if user_vip else None
        tp3 = round(entry * (1 + volatility * 3), 2) if user_vip else None
        sl = round(entry * (1 - volatility * 1.5), 2)
    else:
        entry = round(current_price * random.uniform(0.999, 1.001), 2)
        tp1 = round(entry * (1 - volatility), 2)
        tp2 = round(entry * (1 - volatility * 2), 2) if user_vip else None
        tp3 = round(entry * (1 - volatility * 3), 2) if user_vip else None
        sl = round(entry * (1 + volatility * 1.5), 2)
    
    risk = abs(entry - sl)
    reward = abs(tp1 - entry)
    rr_ratio = round(reward / risk, 2) if risk > 0 else 2.0
    
    signal = {
        'symbol': f"{crypto}/USDT",
        'direction': direction,
        'entry': entry,
        'tp1': tp1,
        'tp2': tp2,
        'tp3': tp3,
        'sl': sl,
        'rr_ratio': rr_ratio,
        'confidence': signal_strength,
        'rsi': rsi,
        'macd_trend': macd_trend,
        'timestamp': datetime.now().isoformat()
    }
    save_signal(signal)
    return signal

# ================= АВТОСИГНАЛЫ =================
async def send_auto_signal():
    logger.info("🔔 Отправка автосигнала...")
    prices = await get_crypto_prices()
    if not prices:
        return
    ta_btc = await get_technical_analysis("bitcoin")
    signal = generate_signal("BTC", True, ta_btc)
    if signal is None:
        logger.info("⛔ Квант отклонил автосигнал")
        return
    
    text = f"""
🔔 <b>АВТОСИГНАЛ</b>

🔵 <b>{signal['symbol']}</b> | {signal['direction']}

🎯 Вход: <code>${signal['entry']:,.2f}</code>
💰 TP1: <code>${signal['tp1']:,.2f}</code>
💰 TP2: <code>${signal['tp2']:,.2f}</code>
💰 TP3: <code>${signal['tp3']:,.2f}</code>
🛑 SL: <code>${signal['sl']:,.2f}</code>

📊 RSI: {signal.get('rsi', 50)}
📈 MACD: {signal.get('macd_trend', 'NEUTRAL')}
🎯 Уверенность: {signal['confidence']}%

⏰ {datetime.now().strftime('%H:%M %d.%m')}
"""
    
    vip_users = get_vip_users()
    sent_count = 0
    for user_id in vip_users:
        try:
            await bot.send_message(user_id, text)
            sent_count += 1
            await asyncio.sleep(0.1)
        except Exception as e:
            logger.error(f"Failed to send to {user_id}: {e}")
    
    stats = get_stats()
    stats["auto_signals_sent"] = stats.get("auto_signals_sent", 0) + 1
    save_json(STATS_FILE, stats)
    logger.info(f"✅ Автосигнал отправлен {sent_count} пользователям")

# ================= КЛАВИАТУРЫ =================
def main_keyboard(is_admin: bool = False) -> ReplyKeyboardMarkup:
    buttons = [
        [KeyboardButton(text="📊 Сигналы"), KeyboardButton(text="📉 RSI/MACD")],
        [KeyboardButton(text="📈 Рынок"), KeyboardButton(text="💎 VIP")],
        [KeyboardButton(text="👥 Рефералы"), KeyboardButton(text="🎓 Обучение")],
    ]
    if is_admin:
        buttons.append([KeyboardButton(text="👑 Админка")])
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)

def signal_keyboard(user_vip: bool = False) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="🔵 BTC/USDT", callback_data="signal_btc"),
         InlineKeyboardButton(text="🟣 ETH/USDT", callback_data="signal_eth")],
    ]
    if user_vip:
        buttons.append([InlineKeyboardButton(text="⚡ VIP МУЛЬТИ", callback_data="signal_vip")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def vip_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Оплатить", callback_data="pay_usdt")],
        [InlineKeyboardButton(text="💰 Тарифы", callback_data="vip_prices")],
        [InlineKeyboardButton(text="🎁 Бесплатный VIP", callback_data="free_vip")],
    ])

def admin_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👥 Пользователи", callback_data="admin_users")],
        [InlineKeyboardButton(text="💎 VIP список", callback_data="admin_vip")],
        [InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast")],
        [InlineKeyboardButton(text="⚡ Отправить автосигнал", callback_data="admin_auto_signal")],
    ])

# ================= КОМАНДЫ =================
WELCOME_PHOTO = "https://images.unsplash.com/photo-1642751226411-ea5f2442be20?w=800&q=80"

@router.message(Command("start"))
async def cmd_start(message: Message):
    user_id = message.from_user.id
    username = message.from_user.username
    ref_code = None
    if message.text and "ref_" in message.text:
        try:
            ref_code = message.text.split("ref_")[1].split()[0].upper()
        except:
            pass
    register_user(user_id, username, ref_code)
    logger.info(f"User {user_id} (@{username}) started bot")
    
    text = """🚀 <b>CRYPTO SIGNALS PRO</b>

<i>Профессиональный бот для трейдинга</i>

<b>🎯 Возможности:</b>
• 📉 RSI/MACD — технический анализ
• 📊 Точные сигналы BTC/ETH
• 🔔 Автоматические алерты

<b>💎 VIP преимущества:</b>
• 3 цели Take Profit
• Приоритетные сигналы

<b>🎁 Пригласи 3 друзей = VIP бесплатно!</b>

Выберите действие 👇"""
    
    try:
        await message.answer_photo(photo=WELCOME_PHOTO, caption=text, reply_markup=main_keyboard(user_id == ADMIN_ID))
    except:
        await message.answer(text, reply_markup=main_keyboard(user_id == ADMIN_ID))

@router.message(F.text == "📊 Сигналы")
async def signals_menu(message: Message):
    user_vip = is_vip(message.from_user.id)
    text = """📊 <b>ТОРГОВЫЕ СИГНАЛЫ</b>

Выберите монету:

🔵 BTC/USDT — Bitcoin
🟣 ETH/USDT — Ethereum"""
    await message.answer(text, reply_markup=signal_keyboard(user_vip))

@router.message(F.text == "📈 Рынок")
async def market_handler(message: Message):
    await message.answer("⏳ Загрузка...")
    prices = await get_crypto_prices()
    fng = await get_fear_greed()
    
    if prices:
        btc = prices.get('bitcoin', {})
        eth = prices.get('ethereum', {})
        fng_val = int(fng.get('value', 50))
        
        text = f"""📈 <b>РЫНОК</b>

🔵 <b>BITCOIN</b>
💵 ${btc.get('usd', 0):,.2f}
📊 {btc.get('usd_24h_change', 0):+.2f}%

🟣 <b>ETHEREUM</b>  
💵 ${eth.get('usd', 0):,.2f}
📊 {eth.get('usd_24h_change', 0):+.2f}%

📉 <b>Fear and Greed:</b> {fng_val} ({fng.get('value_classification', 'Neutral')})

⏰ {datetime.now().strftime('%H:%M:%S')}"""
    else:
        text = "❌ Ошибка загрузки"
    await message.answer(text)

@router.message(F.text == "📉 RSI/MACD")
async def rsi_macd_handler(message: Message):
    await message.answer("📊 <b>Загрузка технического анализа...</b>")
    ta_btc = await get_technical_analysis("bitcoin")
    ta_eth = await get_technical_analysis("ethereum")
    
    if not ta_btc:
        await message.answer("❌ Ошибка загрузки данных")
        return
    
    def rsi_emoji(rsi):
        if rsi < 30: return "🟢 ПЕРЕПРОДАН"
        elif rsi > 70: return "🔴 ПЕРЕКУПЛЕН"
        return "⚪ Нейтрально"
    
    def macd_emoji(trend):
        if trend == "BULLISH": return "🟢 БЫЧИЙ"
        elif trend == "BEARISH": return "🔴 МЕДВЕЖИЙ"
        return "⚪ НЕЙТРАЛЬНЫЙ"
    
    text = f"""📉 <b>ТЕХНИЧЕСКИЙ АНАЛИЗ</b>

🔵 <b>BTC</b> ${ta_btc['price']:,.0f}
RSI: {ta_btc['rsi']} {rsi_emoji(ta_btc['rsi'])}
MACD: {macd_emoji(ta_btc['macd_trend'])}
Сигнал: <b>{ta_btc['signal']}</b> ({ta_btc['strength']}%)

🟣 <b>ETH</b> ${ta_eth['price']:,.0f}
RSI: {ta_eth['rsi']} {rsi_emoji(ta_eth['rsi'])}
MACD: {macd_emoji(ta_eth['macd_trend'])}
Сигнал: <b>{ta_eth['signal']}</b> ({ta_eth['strength']}%)

⏰ {datetime.now().strftime('%H:%M:%S')}"""
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Сигнал BTC", callback_data="ta_signal_btc"),
         InlineKeyboardButton(text="📊 Сигнал ETH", callback_data="ta_signal_eth")],
    ])
    await message.answer(text, reply_markup=keyboard)

@router.message(F.text == "💎 VIP")
async def vip_handler(message: Message):
    user_id = message.from_user.id
    user = get_user(user_id)
    
    if is_vip(user_id):
        text = """💎 <b>VIP СТАТУС: АКТИВЕН</b> ✅

Вам доступны:
• 3 цели Take Profit
• Автосигналы
• Приоритетная поддержка"""
    else:
        refs_count = user.get('referrals_count', 0)
        text = f"""💎 <b>VIP ПОДПИСКА</b>

<b>Преимущества:</b>
• 3 цели Take Profit
• Автоматические сигналы
• Приоритетная поддержка

<b>💰 Тарифы:</b>
• 1 неделя — 15 USDT
• 1 месяц — 50 USDT  
• 3 месяца — 120 USDT

<b>🎁 Бесплатный VIP:</b>
Пригласи 3 друзей = VIP на месяц!
Ваши рефералы: {refs_count}/3

<b>Кошелёк (BTC):</b>
<code>{BYBIT_WALLET}</code>"""
    await message.answer(text, reply_markup=vip_keyboard())

@router.message(F.text == "👥 Рефералы")
async def referrals_handler(message: Message):
    user_id = message.from_user.id
    user = get_user(user_id)
    ref_link = get_ref_link(user_id)
    refs_count = user.get('referrals_count', 0)
    
    text = f"""👥 <b>РЕФЕРАЛЬНАЯ ПРОГРАММА</b>

<b>Ваша ссылка:</b>
<code>{ref_link}</code>

<b>Статистика:</b>
• Приглашено: {refs_count} чел.
• До бесплатного VIP: {max(0, 3 - refs_count)} чел.

<b>Награды:</b>
• 3 реферала = VIP на месяц 🎁
• 10 рефералов = VIP навсегда 💎"""
    await message.answer(text)

@router.message(F.text == "🎓 Обучение")
async def education_handler(message: Message):
    text = """🎓 <b>ОБУЧЕНИЕ</b>

<b>Основы:</b>
• LONG — покупка на рост
• SHORT — продажа на падение
• TP — цель прибыли
• SL — ограничение убытка

<b>RSI индикатор:</b>
• Больше 70 = перекуплен
• Меньше 30 = перепродан

<b>Риск-менеджмент:</b>
• Не более 2% на сделку
• Всегда ставьте Stop Loss"""
    await message.answer(text)

@router.message(F.text == "👑 Админка")
async def admin_handler(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("⛔ Доступ запрещён")
        return
    users = load_json(USERS_FILE, {"users": {}})
    stats = get_stats()
    text = f"""👑 <b>АДМИН ПАНЕЛЬ</b>

📊 Статус: 🟢 АКТИВЕН
👥 Юзеров: {len(users.get('users', {}))}
💎 VIP: {len(get_vip_users())}
📈 Сигналов: {stats.get('total_signals', 0)}

Версия: v3.0 QUANTUM"""
    await message.answer(text, reply_markup=admin_keyboard())

# ================= CALLBACKS =================
@router.callback_query(F.data == "signal_btc")
async def cb_signal_btc(callback: CallbackQuery):
    await callback.answer("⏳ Генерация...")
    user_vip = is_vip(callback.from_user.id)
    ta_btc = await get_technical_analysis("bitcoin")
    signal = generate_signal("BTC", user_vip, ta_btc)
    
    if signal is None:
        await callback.message.edit_text("⛔ Квант не подтвердил сигнал. Попробуйте позже.")
        return
    
    text = f"""📊 <b>СИГНАЛ BTC/USDT</b>

➡️ <b>{signal['direction']}</b>

🎯 Вход: <code>${signal['entry']:,.2f}</code>
💰 TP1: <code>${signal['tp1']:,.2f}</code>"""
    if signal['tp2']:
        text += f"\n💰 TP2: <code>${signal['tp2']:,.2f}</code>"
    if signal['tp3']:
        text += f"\n💰 TP3: <code>${signal['tp3']:,.2f}</code>"
    text += f"""
🛑 SL: <code>${signal['sl']:,.2f}</code>

📉 RSI: {signal.get('rsi', 50)}
📈 MACD: {signal.get('macd_trend', 'NEUTRAL')}
📊 Уверенность: {signal['confidence']}%
⏰ {datetime.now().strftime('%H:%M:%S')}"""
    await callback.message.edit_text(text, reply_markup=signal_keyboard(user_vip))

@router.callback_query(F.data == "signal_eth")
async def cb_signal_eth(callback: CallbackQuery):
    await callback.answer("⏳ Генерация...")
    user_vip = is_vip(callback.from_user.id)
    ta_eth = await get_technical_analysis("ethereum")
    signal = generate_signal("ETH", user_vip, ta_eth)
    
    if signal is None:
        await callback.message.edit_text("⛔ Квант не подтвердил сигнал. Попробуйте позже.")
        return
    
    text = f"""📊 <b>СИГНАЛ ETH/USDT</b>

➡️ <b>{signal['direction']}</b>

🎯 Вход: <code>${signal['entry']:,.2f}</code>
💰 TP1: <code>${signal['tp1']:,.2f}</code>"""
    if signal['tp2']:
        text += f"\n💰 TP2: <code>${signal['tp2']:,.2f}</code>"
    if signal['tp3']:
        text += f"\n💰 TP3: <code>${signal['tp3']:,.2f}</code>"
    text += f"""
🛑 SL: <code>${signal['sl']:,.2f}</code>

📉 RSI: {signal.get('rsi', 50)}
📈 MACD: {signal.get('macd_trend', 'NEUTRAL')}
📊 Уверенность: {signal['confidence']}%
⏰ {datetime.now().strftime('%H:%M:%S')}"""
    await callback.message.edit_text(text, reply_markup=signal_keyboard(user_vip))

@router.callback_query(F.data == "ta_signal_btc")
async def cb_ta_signal_btc(callback: CallbackQuery):
    await callback.answer("📊 Генерация...")
    ta_btc = await get_technical_analysis("bitcoin")
    user_vip = is_vip(callback.from_user.id)
    signal = generate_signal("BTC", user_vip, ta_btc)
    
    if signal is None:
        await callback.message.edit_text("⛔ Квант не подтвердил сигнал. Попробуйте позже.")
        return
    
    text = f"""📊 <b>ТА СИГНАЛ BTC/USDT</b>

➡️ <b>{signal['direction']}</b>

🎯 Вход: <code>${signal['entry']:,.2f}</code>
💰 TP1: <code>${signal['tp1']:,.2f}</code>"""
    if signal.get('tp2'):
        text += f"\n💰 TP2: <code>${signal['tp2']:,.2f}</code>"
    if signal.get('tp3'):
        text += f"\n💰 TP3: <code>${signal['tp3']:,.2f}</code>"
    text += f"""
🛑 SL: <code>${signal['sl']:,.2f}</code>

📉 RSI: <code>{signal.get('rsi', 50)}</code>
📈 MACD: {signal.get('macd_trend', 'NEUTRAL')}
🎯 Уверенность: {signal['confidence']}%
⏰ {datetime.now().strftime('%H:%M:%S')}"""
    await callback.message.edit_text(text, reply_markup=signal_keyboard(user_vip))

@router.callback_query(F.data == "ta_signal_eth")
async def cb_ta_signal_eth(callback: CallbackQuery):
    await callback.answer("📊 Генерация...")
    ta_eth = await get_technical_analysis("ethereum")
    user_vip = is_vip(callback.from_user.id)
    signal = generate_signal("ETH", user_vip, ta_eth)
    
    if signal is None:
        await callback.message.edit_text("⛔ Квант не подтвердил сигнал. Попробуйте позже.")
        return
    
    text = f"""📊 <b>ТА СИГНАЛ ETH/USDT</b>

➡️ <b>{signal['direction']}</b>

🎯 Вход: <code>${signal['entry']:,.2f}</code>
💰 TP1: <code>${signal['tp1']:,.2f}</code>"""
    if signal.get('tp2'):
        text += f"\n💰 TP2: <code>${signal['tp2']:,.2f}</code>"
    if signal.get('tp3'):
        text += f"\n💰 TP3: <code>${signal['tp3']:,.2f}</code>"
    text += f"""
🛑 SL: <code>${signal['sl']:,.2f}</code>

📉 RSI: <code>{signal.get('rsi', 50)}</code>
📈 MACD: {signal.get('macd_trend', 'NEUTRAL')}
🎯 Уверенность: {signal['confidence']}%
⏰ {datetime.now().strftime('%H:%M:%S')}"""
    await callback.message.edit_text(text, reply_markup=signal_keyboard(user_vip))

@router.callback_query(F.data == "signal_vip")
async def cb_signal_vip(callback: CallbackQuery):
    if not is_vip(callback.from_user.id):
        await callback.answer("⛔ Только для VIP!", show_alert=True)
        return
    await callback.answer("⚡ VIP мульти-сигнал...")
    ta_btc = await get_technical_analysis("bitcoin")
    ta_eth = await get_technical_analysis("ethereum")
    btc = generate_signal("BTC", True, ta_btc)
    eth = generate_signal("ETH", True, ta_eth)
    
    if btc is None or eth is None:
        await callback.message.edit_text("⛔ Квант не подтвердил один из сигналов. Попробуйте позже.")
        return
    
    text = f"""⚡ <b>VIP МУЛЬТИ-СИГНАЛ</b>

🔵 <b>BTC</b> | {btc['direction']} | {btc['confidence']}%
Entry: ${btc['entry']:,.2f}
TP1: ${btc['tp1']:,.2f} | TP2: ${btc['tp2']:,.2f} | TP3: ${btc['tp3']:,.2f}
SL: ${btc['sl']:,.2f}

🟣 <b>ETH</b> | {eth['direction']} | {eth['confidence']}%
Entry: ${eth['entry']:,.2f}
TP1: ${eth['tp1']:,.2f} | TP2: ${eth['tp2']:,.2f} | TP3: ${eth['tp3']:,.2f}
SL: ${eth['sl']:,.2f}

⏰ {datetime.now().strftime('%H:%M:%S')}"""
    await callback.message.edit_text(text, reply_markup=signal_keyboard(True))

@router.callback_query(F.data == "pay_usdt")
async def cb_pay_usdt(callback: CallbackQuery):
    await callback.answer()
    text = f"""💳 <b>ОПЛАТА</b>

<b>Кошелёк (BTC):</b>
<code>{BYBIT_WALLET}</code>

<b>Тарифы:</b>
• 1 неделя — 15 USDT
• 1 месяц — 50 USDT
• 3 месяца — 120 USDT

После оплаты напишите админу с TXID!"""
    await callback.message.edit_text(text, reply_markup=vip_keyboard())

@router.callback_query(F.data == "vip_prices")
async def cb_vip_prices(callback: CallbackQuery):
    await callback.answer()
    text = """💰 <b>ТАРИФЫ VIP</b>

🥉 1 неделя — 15 USDT
🥈 1 месяц — 50 USDT ⭐
🥇 3 месяца — 120 USDT
💎 Навсегда — 300 USDT

<b>Или бесплатно:</b>
Пригласи 3 друзей = VIP месяц!"""
    await callback.message.edit_text(text, reply_markup=vip_keyboard())

@router.callback_query(F.data == "free_vip")
async def cb_free_vip(callback: CallbackQuery):
    user_id = callback.from_user.id
    user = get_user(user_id)
    refs_count = user.get('referrals_count', 0)
    ref_link = get_ref_link(user_id)
    
    if refs_count >= 3:
        if not is_vip(user_id):
            add_vip_user(user_id, 30)
            await callback.answer("🎉 VIP активирован!", show_alert=True)
            text = "🎉 <b>Поздравляем!</b>\n\nВаш VIP статус активирован на 30 дней!"
        else:
            text = "✅ У вас уже есть VIP!"
    else:
        text = f"""🎁 <b>БЕСПЛАТНЫЙ VIP</b>

Пригласите 3 друзей и получите VIP бесплатно!

<b>Ваша ссылка:</b>
<code>{ref_link}</code>

<b>Прогресс:</b> {refs_count}/3 рефералов"""
    await callback.message.edit_text(text, reply_markup=vip_keyboard())

# ================= АДМИН CALLBACKS =================
@router.callback_query(F.data == "admin_users")
async def cb_admin_users(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("⛔", show_alert=True)
        return
    users = load_json(USERS_FILE, {"users": {}})
    total = len(users.get("users", {}))
    text = f"👥 <b>ПОЛЬЗОВАТЕЛИ</b> ({total})\n\n"
    for uid, data in list(users.get("users", {}).items())[:15]:
        vip = "💎" if is_vip(int(uid)) else ""
        text += f"• @{data.get('username', '—')} {vip}\n"
    await callback.message.edit_text(text, reply_markup=admin_keyboard())

@router.callback_query(F.data == "admin_vip")
async def cb_admin_vip(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("⛔", show_alert=True)
        return
    vip_list = get_vip_users()
    text = f"💎 <b>VIP</b> ({len(vip_list)})\n\n"
    for uid in vip_list[:20]:
        text += f"• <code>{uid}</code>\n"
    await callback.message.edit_text(text, reply_markup=admin_keyboard())

@router.callback_query(F.data == "admin_broadcast")
async def cb_admin_broadcast(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("⛔", show_alert=True)
        return
    await callback.answer()
    await state.set_state(BroadcastStates.waiting_message)
    await callback.message.edit_text("📢 <b>РАССЫЛКА</b>\n\nОтправьте сообщение:")

@router.message(BroadcastStates.waiting_message)
async def process_broadcast(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    await state.clear()
    users = get_all_users()
    sent = 0
    await message.answer(f"📢 Начинаю рассылку {len(users)} пользователям...")
    for user_id in users:
        try:
            await bot.send_message(user_id, message.text)
            sent += 1
            await asyncio.sleep(0.05)
        except:
            pass
    await message.answer(f"✅ Рассылка завершена!\nОтправлено: {sent}/{len(users)}")

@router.callback_query(F.data == "admin_auto_signal")
async def cb_admin_auto_signal(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("⛔", show_alert=True)
        return
    await callback.answer("⚡ Отправка автосигнала...")
    await send_auto_signal()
    await callback.message.edit_text("✅ Автосигнал отправлен VIP пользователям!", reply_markup=admin_keyboard())

# ================= ЗАПУСК =================
async def main():
    logger.info("🚀 Запуск Crypto Signals Pro Bot v3.0 (QUANTUM EDITION)...")
    ensure_data_dir()
    if not os.path.exists(VIP_FILE):
        save_json(VIP_FILE, {"vip": [ADMIN_ID], "expiry": {}})
    
    scheduler.add_job(send_auto_signal, 'interval', hours=4, id='auto_signal')
    scheduler.start()
    logger.info("📅 Планировщик автосигналов запущен (каждые 4 часа)")
    
    try:
        await dp.start_polling(bot, skip_updates=True)
    finally:
        scheduler.shutdown()
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())
