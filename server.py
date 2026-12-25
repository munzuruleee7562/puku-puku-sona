import hashlib
import math
import os
import random
import re
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, Any, List, Optional

import aiohttp
from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from gtts import gTTS
from pydantic import BaseModel

app = FastAPI(title="Puku Puku Sona Brain & Smart Home Server")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"
TTS_CACHE_DIR = Path("/tmp/puku_puku_tts_cache")
TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)

BD_TZ = timezone(timedelta(hours=6))

# Live Smart Home Relay State (shared between Web UI & physical ESP8266/ESP32 relays)
SMART_HOME_STATE: Dict[str, Dict[str, Any]] = {
    "bedroom_light": {
        "id": "bedroom_light",
        "room_bn": "বেডরুম",
        "device_bn": "লাইট",
        "label_bn": "বেডরুমের লাইট",
        "type": "light",
        "on": False,
        "gpio_pin": "D1 (GPIO5)",
    },
    "bedroom_fan": {
        "id": "bedroom_fan",
        "room_bn": "বেডরুম",
        "device_bn": "ফ্যান",
        "label_bn": "বেডরুমের ফ্যান",
        "type": "fan",
        "on": False,
        "gpio_pin": "D2 (GPIO4)",
    },
    "kitchen_light": {
        "id": "kitchen_light",
        "room_bn": "রান্নাঘর",
        "device_bn": "লাইট",
        "label_bn": "রান্নাঘরের লাইট",
        "type": "light",
        "on": False,
        "gpio_pin": "D5 (GPIO14)",
    },
    "dining_fan": {
        "id": "dining_fan",
        "room_bn": "ডাইনিং",
        "device_bn": "ফ্যান",
        "label_bn": "ডাইনিংয়ের ফ্যান",
        "type": "fan",
        "on": False,
        "gpio_pin": "D6 (GPIO12)",
    },
    "dining_light": {
        "id": "dining_light",
        "room_bn": "ডাইনিং",
        "device_bn": "লাইট",
        "label_bn": "ডাইনিংয়ের লাইট",
        "type": "light",
        "on": False,
        "gpio_pin": "D7 (GPIO13)",
    },
}

RELAY_EVENT_LOG: List[Dict[str, Any]] = []

WEATHER_CACHE: Dict[str, Any] = {
    "ts": 0,
    "data": {
        "city": "Dhaka",
        "city_bn": "ঢাকা",
        "temp_c": 22.0,
        "humidity": 76,
        "condition_en": "Partly Cloudy",
        "condition_bn": "হালকা মেঘলা",
        "icon": "⛅",
    },
}

BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
EN_FROM_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

BN_WEEKDAYS = [
    "সোমবার",
    "মঙ্গলবার",
    "বুধবার",
    "বৃহস্পতিবার",
    "শুক্রবার",
    "শনিবার",
    "রবিবার",
]
BN_MONTHS_GREG = [
    "",
    "জানুয়ারি",
    "ফেব্রুয়ারি",
    "মার্চ",
    "এপ্রিল",
    "মে",
    "জুন",
    "জুলাই",
    "আগস্ট",
    "সেপ্টেম্বর",
    "অক্টোবর",
    "নভেম্বর",
    "ডিসেম্বর",
]


def to_bn_num(val: Any) -> str:
    return str(val).translate(BN_DIGITS)


def get_bangla_calendar_date(dt: datetime) -> str:
    # Approximate Revised Bangla Calendar (Bangladesh)
    month_names = [
        "বৈশাখ", "জ্যৈষ্ঠ", "আষাঢ়", "শ্রাবণ", "ভাদ্র", "আশ্বিন",
        "কার্তিক", "অগ্রহায়ণ", "পৌষ", "মাঘ", "ফাল্গুন", "চৈত্র"
    ]
    day_of_year = dt.timetuple().tm_yday
    # Pahela Baishakh is April 14 (day 104 in non-leap year)
    leap = 1 if (dt.year % 4 == 0 and (dt.year % 100 != 0 or dt.year % 400 == 0)) else 0
    baishakh_start = 104 + leap
    if day_of_year >= baishakh_start:
        bn_year = dt.year - 593
        rem = day_of_year - baishakh_start
    else:
        bn_year = dt.year - 594
        rem = day_of_year + (365 + leap - baishakh_start)

    month_lengths = [31, 31, 31, 31, 31, 31, 30, 30, 30, 30, 29 + leap, 30]
    m_idx = 0
    for length in month_lengths:
        if rem < length:
            break
        rem -= length
        m_idx = min(11, m_idx + 1)
    bn_day = rem + 1
    return f"{to_bn_num(bn_day)} {month_names[m_idx]}, {to_bn_num(bn_year)} বঙ্গাব্দ"


def clean_text_for_tts(text: str) -> str:
    # Remove emojis and symbols so Bangla TTS reads smoothly and naturally
    cleaned = re.sub(r"[\U00010000-\U0010ffff]", "", text)
    cleaned = re.sub(r"[*_`~<>|#]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def generate_bangla_mp3(text: str) -> Path:
    cleaned = clean_text_for_tts(text)
    if not cleaned:
        cleaned = "হ্যালো"
    digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:24]
    out_path = TTS_CACHE_DIR / f"{digest}.mp3"
    if out_path.exists() and out_path.stat().st_size > 200:
        return out_path

    # Use Google Natural Bangla TTS (tld='com.bd' for Bangladeshi Bangla)
    tts = gTTS(text=cleaned, lang="bn", tld="com.bd", slow=False)
    tmp_path = TTS_CACHE_DIR / f"{digest}.tmp.mp3"
    tts.save(str(tmp_path))
    tmp_path.replace(out_path)
    return out_path


@app.on_event("startup")
async def prewarm_tts():
    phrases = [
        "হ্যালো মেহা সোনা! আমি তোমার পুকু পুকু সোনা। আমার মাথায় আদর করবে?",
        "হিহি মেহা! মাথায় আদর করে দেওয়ার জন্য অনেক ধন্যবাদ!",
        "আরে আরে মেহা! হঠাৎ উপরে তুললে আমার একটু ভয় লাগে তো! আস্তে করে ধরো!",
        "ওরে বাবা মেহা! এত ঝাঁকি দিলে তো আমার মাথা ঘুরছে!",
        "এই মেহা! আমাকে উল্টো করলে কেন? সব উল্টো দেখছি তো!",
    ]
    for p in phrases:
        try:
            generate_bangla_mp3(p)
        except Exception:
            pass


@app.get("/", response_class=HTMLResponse)
async def serve_index():
    index_file = WEB_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>Puku Puku Sona UI is loading...</h1>")
    return HTMLResponse(index_file.read_text(encoding="utf-8"))


@app.get("/meha", response_class=HTMLResponse)
async def serve_meha_mobile():
    meha_file = WEB_DIR / "meha.html"
    if not meha_file.exists():
        return HTMLResponse("<h1>Meha Mobile App loading...</h1>")
    return HTMLResponse(meha_file.read_text(encoding="utf-8"))


@app.get("/manifest.json")
async def serve_manifest():
    return JSONResponse({
        "name": "পুকু পুকু সোনা — মেহার বন্ধু",
        "short_name": "পুকু সোনা",
        "start_url": "/meha",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#0f172a",
        "theme_color": "#ea580c",
    })


@app.get("/download/PukuPukuSona-Meha.apk")
async def download_meha_apk():
    apk_path = BASE_DIR / "PukuPukuSona-Meha.apk"
    if not apk_path.exists():
        raise HTTPException(status_code=404, detail="APK not found")
    return FileResponse(
        str(apk_path),
        media_type="application/vnd.android.package-archive",
        filename="PukuPukuSona-Meha.apk",
    )


@app.get("/api/tts")
async def api_tts(text: str = Query(..., min_length=1, max_length=500)):
    try:
        mp3_path = generate_bangla_mp3(text)
        return FileResponse(str(mp3_path), media_type="audio/mpeg")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/weather")
async def api_weather():
    now_ts = time.time()
    if now_ts - WEATHER_CACHE["ts"] > 600:
        try:
            headers = {"User-Agent": "PukuPukuSonaDesktopPet/1.0 (Dhaka)"}
            url = "https://api.met.no/weatherapi/locationforecast/2.0/compact?lat=23.8103&lon=90.4125"
            async with aiohttp.ClientSession() as session:
                async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=4)) as resp:
                    if resp.status == 200:
                        payload = await resp.json()
                        details = payload["properties"]["timeseries"][0]["data"]["instant"]["details"]
                        temp_c = round(float(details.get("air_temperature", 24.0)), 1)
                        humidity = int(round(float(details.get("relative_humidity", 75.0))))
                        clouds = float(details.get("cloud_area_fraction", 30.0))
                        if clouds < 25:
                            cond_en, cond_bn, icon = "Clear Sky", "পরিষ্কার আকাশ", "☀️"
                        elif clouds < 70:
                            cond_en, cond_bn, icon = "Partly Cloudy", "হালকা মেঘলা", "⛅"
                        else:
                            cond_en, cond_bn, icon = "Cloudy", "মেঘলা আকাশ", "☁️"
                        WEATHER_CACHE["data"] = {
                            "city": "Dhaka",
                            "city_bn": "ঢাকা",
                            "temp_c": temp_c,
                            "humidity": humidity,
                            "condition_en": cond_en,
                            "condition_bn": cond_bn,
                            "icon": icon,
                        }
                        WEATHER_CACHE["ts"] = now_ts
        except Exception:
            pass

    now_bd = datetime.now(BD_TZ)
    hour12 = now_bd.hour % 12 or 12
    ampm_bn = "রাত" if (now_bd.hour < 5 or now_bd.hour >= 20) else (
        "সকাল" if now_bd.hour < 12 else ("দুপুর" if now_bd.hour < 16 else ("বিকেল" if now_bd.hour < 18 else "সন্ধ্যা"))
    )
    time_en = now_bd.strftime("%I:%M %p")
    time_bn = f"{ampm_bn} {to_bn_num(hour12)}:{to_bn_num(f'{now_bd.minute:02d}')}"
    date_greg_bn = f"{BN_WEEKDAYS[now_bd.weekday()]}, {to_bn_num(now_bd.day)} {BN_MONTHS_GREG[now_bd.month]} {to_bn_num(now_bd.year)}"
    date_bangla = get_bangla_calendar_date(now_bd)

    return {
        "weather": WEATHER_CACHE["data"],
        "time_en": time_en,
        "time_bn": time_bn,
        "date_greg_bn": date_greg_bn,
        "date_bangla": date_bangla,
        "date_short_en": now_bd.strftime("%d %b %Y"),
    }


class SmartHomeToggleReq(BaseModel):
    device_id: str
    on: Optional[bool] = None
    source: str = "manual"


@app.get("/api/smarthome")
async def get_smarthome():
    return {"devices": SMART_HOME_STATE, "logs": RELAY_EVENT_LOG[-10:]}


@app.get("/api/smarthome/esp_poll")
async def esp_poll():
    # Compact JSON specifically for ESP8266/ESP32 smart relay node polling
    return {k: (1 if v["on"] else 0) for k, v in SMART_HOME_STATE.items()}


@app.post("/api/smarthome")
async def toggle_smarthome(req: SmartHomeToggleReq):
    if req.device_id not in SMART_HOME_STATE:
        raise HTTPException(status_code=404, detail="Unknown device")
    dev = SMART_HOME_STATE[req.device_id]
    new_state = (not dev["on"]) if req.on is None else bool(req.on)
    dev["on"] = new_state
    now_str = datetime.now(BD_TZ).strftime("%I:%M:%S %p")
    RELAY_EVENT_LOG.append({
        "time": now_str,
        "device_id": req.device_id,
        "label_bn": dev["label_bn"],
        "gpio_pin": dev["gpio_pin"],
        "state": "ON" if new_state else "OFF",
        "source": req.source,
    })
    return {"devices": SMART_HOME_STATE, "changed": dev, "logs": RELAY_EVENT_LOG[-10:]}


class ChatReq(BaseModel):
    message: str
    child_name: str = "সোনামণি"
    mood_score: int = 80


def parse_smart_home_intent(msg: str) -> Optional[Dict[str, Any]]:
    t = msg.lower()

    # Detect desired state (ON vs OFF)
    on_words = [
        "জ্বালাও", "জ্বালা", "জ্বালিয়ে", "অন ", "অন কর", "চালু", "ছাড়ো", "ছাড়", "দাও",
        "jalaw", "jalao", "jaliye", " on", "on ", "chalu", "charo", "turn on", "switch on"
    ]
    off_words = [
        "বন্ধ", "অফ", "নিভাও", "নিভিয়ে", "নেভাও", "থামাও",
        "bondho", "off", "nibhao", "niviye", "nevaw", "turn off", "switch off"
    ]

    padded = f" {t} "
    target_on: Optional[bool] = None
    if any(w in padded for w in off_words):
        target_on = False
    elif any(w in padded for w in on_words):
        target_on = True

    if target_on is None:
        return None

    # Detect room(s)
    is_bed = any(w in t for w in ["বেডরুম", "শোবার", "ঘুমের", "bedroom", "bed room", "shobar"])
    is_kitchen = any(w in t for w in ["রান্নাঘর", "রান্না ঘর", "কিচেন", "ranna", "kitchen"])
    is_dining = any(w in t for w in ["ডাইনিং", "খাবার ঘর", "ড্রয়িং", "dining", "khabar", "khawar"])
    is_all = any(w in t for w in ["সব", "পুরো বাসা", "সবগুলো", "shob", "all"])

    # Detect device type
    is_light = any(w in t for w in ["লাইট", "বাতি", "বাল্ব", "আলো", "light", "bati", "bulb"])
    is_fan = any(w in t for w in ["ফ্যান", "পাখা", "বাতাস", "fan", "pakha"])

    if not (is_light or is_fan):
        return None

    matched_ids: List[str] = []
    if is_all:
        for k, v in SMART_HOME_STATE.items():
            if (is_light and v["type"] == "light") or (is_fan and v["type"] == "fan"):
                matched_ids.append(k)
    else:
        if is_bed:
            if is_light:
                matched_ids.append("bedroom_light")
            if is_fan:
                matched_ids.append("bedroom_fan")
        if is_kitchen:
            if is_light:
                matched_ids.append("kitchen_light")
        if is_dining:
            if is_fan:
                matched_ids.append("dining_fan")
            if is_light:
                matched_ids.append("dining_light")

        # Default room fallback if user only says "লাইট জ্বালাও" or "ফ্যান অন করো"
        if not matched_ids and not (is_bed or is_kitchen or is_dining):
            if is_light:
                matched_ids.append("bedroom_light")
            if is_fan:
                matched_ids.append("dining_fan")

    if not matched_ids:
        if is_kitchen and is_fan:
            return {"unsupported": "রান্নাঘরে তো কোনো স্মার্ট ফ্যান লাগানো নেই সোনামণি! রান্নাঘরের লাইট অন বা অফ করতে বলো।"}
        return None

    return {"device_ids": matched_ids, "on": target_on}


def try_math_question(msg: str) -> Optional[str]:
    norm = msg.translate(EN_FROM_BN_DIGITS).lower()
    norm = norm.replace("যোগ", "+").replace("বিয়োগ", "-").replace("গুণ", "*").replace("ভাগ", "/")
    norm = norm.replace("plus", "+").replace("minus", "-").replace("into", "*").replace("times", "*")
    m = re.search(r"(\d+)\s*([\+\-\*x×/÷])\s*(\d+)", norm)
    if not m:
        return None
    a, op, b = int(m.group(1)), m.group(2), int(m.group(3))
    if op == "+":
        res = a + b
        op_bn = "যোগ"
    elif op == "-":
        res = a - b
        op_bn = "বিয়োগ"
    elif op in ("*", "x", "×"):
        res = a * b
        op_bn = "গুণ"
    else:
        if b == 0:
            return "শূন্য দিয়ে তো ভাগ করা যায় না সোনামণি!"
        res = round(a / b, 2)
        op_bn = "ভাগ"
    res_str = to_bn_num(int(res) if res == int(res) else res)
    return f"এটা তো খুব সহজ! {to_bn_num(a)} আর {to_bn_num(b)} {op_bn} করলে হয় {res_str}!"


@app.post("/api/chat")
async def api_chat(req: ChatReq):
    raw = req.message.strip()
    t = raw.lower()
    name = req.child_name.strip() or "সোনামণি"

    # 1. Check Smart Home Control Intent First!
    sh_intent = parse_smart_home_intent(raw)
    if sh_intent:
        if "unsupported" in sh_intent:
            return {
                "reply": sh_intent["unsupported"],
                "face": "curious",
                "screen_text": "no fan!",
                "mood_delta": 0,
                "vibrate": "short",
                "smarthome": SMART_HOME_STATE,
                "logs": RELAY_EVENT_LOG[-10:],
            }
        changed_labels = []
        now_str = datetime.now(BD_TZ).strftime("%I:%M:%S %p")
        for did in sh_intent["device_ids"]:
            SMART_HOME_STATE[did]["on"] = sh_intent["on"]
            changed_labels.append(SMART_HOME_STATE[did]["label_bn"])
            RELAY_EVENT_LOG.append({
                "time": now_str,
                "device_id": did,
                "label_bn": SMART_HOME_STATE[did]["label_bn"],
                "gpio_pin": SMART_HOME_STATE[did]["gpio_pin"],
                "state": "ON" if sh_intent["on"] else "OFF",
                "source": "voice",
            })
        joined = " আর ".join(changed_labels)
        action_bn = "চালু করে দিয়েছি" if sh_intent["on"] else "বন্ধ করে দিয়েছি"
        screen_txt = "SWITCH ON!" if sh_intent["on"] else "SWITCH OFF"
        reply = f"এই নাও {name}, {joined} {action_bn}!"
        return {
            "reply": reply,
            "face": "proud" if sh_intent["on"] else "wink",
            "screen_text": screen_txt,
            "mood_delta": 4,
            "vibrate": "double",
            "smarthome": SMART_HOME_STATE,
            "logs": RELAY_EVENT_LOG[-10:],
        }

    # 2. Check Math / Calculation Q&A
    math_ans = try_math_question(raw)
    if math_ans:
        return {
            "reply": math_ans,
            "face": "nerd",
            "screen_text": "math pro!",
            "mood_delta": 3,
            "vibrate": "short",
        }

    # 3. Emotion Understanding (Child Sad / Upset / Scared)
    if any(w in t for w in ["মন খারাপ", "কান্না", "কষ্ট", "ভালো লাগছে না", "বকা", "ভয়", "একা", "mon kharap", "sad", "cry", "kanna"]):
        return {
            "reply": f"ওহ {name}, মন খারাপ কোরো না প্লিজ! আমি তোমার পুকু পুকু সোনা তো তোমার পাশেই আছি। একটা গভীর শ্বাস নাও, সব ঠিক হয়ে যাবে!",
            "face": "worried",
            "screen_text": "ki hoyeche?",
            "mood_delta": 2,
            "vibrate": "purr",
        }

    # 4. Scolding / Teasing -> Sulky / Angry reaction!
    if any(w in t for w in ["পচা", "বাজে", "দুষ্টু", "কথা বলব না", "যাও", "pocha", "baje", "bad", "hate", "stupid"]):
        return {
            "reply": f"হুম! তুমি আমাকে পচা বললে কেন? আমি কিন্তু খুব অভিমান করলাম, মুখ ঘুরিয়ে রাখবো!",
            "face": "sulky",
            "screen_text": "obhiman!",
            "mood_delta": -12,
            "vibrate": "angry",
        }

    # 5. Apology / Love / Affection
    if any(w in t for w in ["সরি", "ভালোবাসি", "আদর", "লক্ষ্মী", "কিউট", "সোনা", "পুকু", "sorry", "love", "bhalobashi", "valobashi", "cute", "ador"]):
        return {
            "reply": f"হিহি! আমিও তোমাকে অনেক অনেক ভালোবাসি {name}! তুমি আমার সবচেয়ে প্রিয় বন্ধু!",
            "face": "love",
            "screen_text": "love you!",
            "mood_delta": 10,
            "vibrate": "purr",
        }

    # 6. Weather & Temperature
    if any(w in t for w in ["আবহাওয়া", "তাপমাত্রা", "গরম", "ঠান্ডা", "বৃষ্টি", "আর্দ্রতা", "weather", "temperature", "abohawa", "gorom", "thanda"]):
        w_res = await api_weather()
        w = w_res["weather"]
        temp_bn = to_bn_num(w["temp_c"])
        hum_bn = to_bn_num(w["humidity"])
        return {
            "reply": f"এখন বাইরে {w['city_bn']}য় তাপমাত্রা {temp_bn} ডিগ্রি সেলসিয়াস, বাতাসে আর্দ্রতা {hum_bn} শতাংশ, আর আকাশ {w['condition_bn']}।",
            "face": "happy",
            "screen_text": f"{w['temp_c']}C {w['humidity']}%",
            "open_app": "weather",
            "mood_delta": 2,
            "vibrate": "short",
        }

    # 7. Time & Date
    if any(w in t for w in ["কয়টা বাজে", "সময়", "তারিখ", "আজকে কি বার", "ক্যালেন্ডার", "time", "date", "koyta", "tarikh", "somoy"]):
        w_res = await api_weather()
        return {
            "reply": f"এখন বাজে {w_res['time_bn']}। আজ {w_res['date_greg_bn']}, এবং বাংলায় {w_res['date_bangla']}।",
            "face": "happy",
            "screen_text": w_res["time_en"],
            "open_app": "clock",
            "mood_delta": 2,
            "vibrate": "short",
        }

    # 8. Rhymes / Poems (ছড়া / কবিতা)
    if any(w in t for w in ["ছড়া", "কবিতা", "গান", "chora", "kobita", "poem", "rhyme", "song", "gan"]):
        rhymes = [
            "আয় আয় চাঁদ মামা, টিপ দিয়ে যা। চাঁদের কপালে চাঁদ, টিপ দিয়ে যা!",
            "আতা গাছে তোতা পাখি, ডালিম গাছে মৌ। এত ডাকি তবু কথা, কও না কেন বউ! হিহি!",
            "মেঘের কোলে রোদ হেসেছে, বাদল গেছে টুটি। আহা, হাহা, হিহি, আজ আমাদের ছুটি!",
        ]
        return {
            "reply": random.choice(rhymes),
            "face": "singing",
            "screen_text": "la la la~",
            "mood_delta": 6,
            "vibrate": "purr",
        }

    # 9. Story (গল্প)
    if any(w in t for w in ["গল্প", "golpo", "story"]):
        stories = [
            f"শোনো {name}, এক যে ছিল ছোট্ট খরগোশ আর এক কচ্ছপ। খরগোশ খুব দ্রুত দৌড়ে ঘুমিয়ে পড়লো, আর কচ্ছপ না থেমে আস্তে আস্তে হেঁটেই জিতে গেল! তাই ধৈর্য ধরলে সবসময় জয় হয়!",
            f"একটা ছোট্ট তারা আকাশের কোণে একা বসে মিটমিট করতো। একদিন চাঁদ মামা এসে বললো, তুমি ছোট হলেও তোমার আলোতেই রাতের আকাশ এত সুন্দর দেখায়!",
        ]
        return {
            "reply": random.choice(stories),
            "face": "starry",
            "screen_text": "story time",
            "mood_delta": 6,
            "vibrate": "short",
        }

    # 10. Jokes / Riddles (জোক / ধাঁধা)
    if any(w in t for w in ["জোক", "হাসাও", "মজার", "ধাঁধা", "joke", "funny", "hasaw", "dhadha"]):
        jokes = [
            "বলো তো কোন জিনিস কাটলে লম্বা হয়? ভাবো ভাবো... উত্তর হলো পুকুর বা রাস্তা! হা হা হা!",
            "ছোট্ট রোবট কেন ছাতা নিয়ে স্কুলে গেল? কারণ শিক্ষক বলেছিলেন আজ ক্লাউড কম্পিউটিং শেখাবেন! হিহি!",
            "বলো তো, কোন ফলের ভেতরে সবসময় পানি থাকে কিন্তু মাছ থাকে না? উত্তর হলো ডাব! হা হা!",
        ]
        return {
            "reply": random.choice(jokes),
            "face": "laughing",
            "screen_text": "ha ha ha!",
            "mood_delta": 6,
            "vibrate": "double",
        }

    # 11. Science & General Knowledge Q&A for Kids
    if any(w in t for w in ["আকাশ নীল", "akash nil", "sky blue"]):
        return {
            "reply": "সূর্যের আলোয় সাতটি রঙ থাকে। বাতাসের ধূলিকণায় নীল রঙের আলো সবচেয়ে বেশি ছড়িয়ে পড়ে বলেই আমরা আকাশকে এত সুন্দর নীল দেখি!",
            "face": "starry",
            "screen_text": "science!",
            "mood_delta": 4,
            "vibrate": "short",
        }
    if any(w in t for w in ["বাংলাদেশ", "রাজধানী", "জাতীয় ফুল", "জাতীয় পাখি", "জাতীয় ফল", "bangladesh"]):
        return {
            "reply": "আমাদের প্রিয় বাংলাদেশের রাজধানী ঢাকা। আমাদের জাতীয় ফুল শাপলা, জাতীয় পাখি দোয়েল, আর জাতীয় পশু রয়েল বেঙ্গল টাইগার!",
            "face": "proud",
            "screen_text": "Bangladesh",
            "mood_delta": 5,
            "vibrate": "short",
        }
    if any(w in t for w in ["পানি খেয়েছ", "খাবার", "ক্ষুধা", "খিদা", "eat", "hungry", "food", "khaw"]):
        return {
            "reply": f"ইয়াম ইয়াম! তুমি আমাকে আদর দিলেই আমার পেট ভরে যায়! আর হ্যাঁ {name}, তুমি সময়মতো পানি আর খাবার খেয়েছো তো?",
            "face": "yummy",
            "screen_text": "pani khaw!",
            "mood_delta": 6,
            "vibrate": "purr",
        }
    if any(w in t for w in ["ঘুম", "শুভরাত্রি", "sleep", "good night", "ghum"]):
        return {
            "reply": f"শুভরাত্রি {name}! লক্ষ্মী মেয়ের মতো সুন্দর স্বপ্ন দেখে ঘুমাও। আমিও একটু ঘুমিয়ে নিচ্ছি।",
            "face": "sleeping",
            "screen_text": "good night",
            "mood_delta": 4,
            "vibrate": "short",
        }
    if any(w in t for w in ["নাম কী", "নাম কি", "কে তুমি", "পরিচয়", "name", "who are you", "ke tumi"]):
        return {
            "reply": f"আমার নাম পুকু পুকু সোনা! আমি তোমার ছোট্ট কথা বলা ডেস্কটপ রোবট বন্ধু।",
            "face": "wink",
            "screen_text": "Puku Sona!",
            "mood_delta": 5,
            "vibrate": "short",
        }
    if any(w in t for w in ["কেমন আছ", "কি অবস্থা", "হ্যালো", "হাই", "সালাম", "kemon", "hello", "hi ", "hi", "salam"]):
        mood_word = "খুবই ফুরফুরে মেজাজে" if req.mood_score >= 70 else ("মোটামুটি" if req.mood_score >= 40 else "একটু অভিমান করে")
        return {
            "reply": f"হ্যালো {name}! আমি আজ {mood_word} আছি। তোমার আজকের দিনটা কেমন যাচ্ছে বলো তো?",
            "face": "happy" if req.mood_score >= 45 else "sulky",
            "screen_text": "din kemon?",
            "mood_delta": 5,
            "vibrate": "short",
        }
    if any(w in t for w in ["ছক্কা", "লুডু", "dice", "ludo"]):
        roll = random.randint(1, 6)
        return {
            "reply": f"গুড়গুড় গুড়গুড়! ছক্কায় উঠেছে {to_bn_num(roll)}!",
            "face": "excited",
            "screen_text": f"DICE: {roll}",
            "open_app": "dice",
            "dice_val": roll,
            "mood_delta": 4,
            "vibrate": "double",
        }

    # 12. Friendly Curious Fallback
    fallbacks = [
        (f"বাহ {name}, দারুণ কথা বলেছো তো! তুমি চাইলে আমাকে ছড়া, গল্প, অঙ্ক জিজ্ঞেস করতে পারো, কিংবা ঘরের লাইট-ফ্যান জ্বালাতে বলতে পারো!", "curious", "valo kotha!"),
        (f"হুম, মন দিয়ে শুনলাম {name}! আচ্ছা বলো তো, আজকে তুমি স্কুলে বা বাসায় মজার কী কী করলে?", "happy", "ki korle?"),
        (f"তাই নাকি {name}? তোমার সাথে গল্প করতে আমার ভীষণ ভালো লাগে!", "blush", "goppo kori!"),
    ]
    fb_reply, fb_face, fb_txt = random.choice(fallbacks)
    return {
        "reply": fb_reply,
        "face": fb_face,
        "screen_text": fb_txt,
        "mood_delta": 3,
        "vibrate": "short",
    }
