"""Etiket tabanlı Reels taraması. Python 3.11+."""
import html
import json
import math
import os
import re
import statistics
import subprocess
import tempfile
import time
import unicodedata
from decimal import Decimal, ROUND_HALF_UP
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests

ROOT = Path(__file__).resolve().parent
MAX_AGE_DAYS = 21
MIN_DURATION_SEC, MAX_DURATION_SEC = 7, 90
MIN_OUTLIER_SCORE = 2.2
RESULTS_PER_TAG = 15
MONTH_LIMIT = Decimal("5.00")
SCAN_CAP = Decimal("0.245")
TT_CAP = Decimal("0.09")
SEED_CAP = Decimal("0.01")
SENSOR_CAP = Decimal("0.015")
RUN_CAP = Decimal("0.35")
TAGS_PER_RUN = 6
TOP_N_TO_TELEGRAM = 6
STOP_TAGS = set("reels reel instagram fyp foryou kesfet keşfet viral trending explore instagood video funny comedy love life fitness diet".split())
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"}
BADGES = {"GLOBAL_COUPLE": "🌍 Global Çift", "GLOBAL_EXPERT": "🩺 Global Uzman", "TR_TREND": "🇹🇷 TR Trend"}
REASONS = {"TRENDING": "🚀 Yükselen Trend", "VIRAL": "🔥 Viral", "OUTLIER": "💎 Outlier", "SMALL_CREATOR": "🌱 Küçük Hesap"}
QUOTAS = {"global_couple": 2, "global_expert": 2, "tr_trend": 2}
# Gün, saatlik hız, trend tabanı, viral, outlier tabanı, küçük hesap tabanı
RULES = {"GLOBAL_COUPLE": (21, 15000, 50000, 750000, 45000, 60000),
         "GLOBAL_EXPERT": (21, 4000, 20000, 200000, 20000, 30000),
         "TR_TREND": (14, 4000, 20000, 200000, 20000, 25000)}
REEL = re.compile(r"https?://(?:www\.|m\.)?instagram\.com/reel/([A-Za-z0-9_-]{1,64})/?(?:[?#].*)?", re.I)


def read(name, kind=list):
    data = json.loads((ROOT / name).read_text(encoding="utf-8-sig"))
    if not isinstance(data, kind):
        raise ValueError(name)
    return data


def save(name, data):
    path = ROOT / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def tag(value):
    value = str(value or "").strip().lstrip("#").lower()
    return value if re.fullmatch(r"\w{1,100}", value) else ""


def hashtags(item):
    values = item.get("hashtags")
    if not isinstance(values, list) or not values:
        values = re.findall(r"#(\w+)", str(item.get("caption") or ""))
    return [tag(v) for v in values if tag(v)]


def rotation(topics, now):
    # Her hafta Pzt/Çar/Cum günleri üç ardışık dilim taranır.
    monday = now - timedelta(days=now.weekday())
    week = (monday.timetuple().tm_yday - 1) // 7
    slot = 3 * week + min(now.weekday() // 2, 2)
    active, known = {}, {}
    for pool, count in QUOTAS.items():
        values = topics[pool]
        if not isinstance(values, list) or len(values) < count:
            raise ValueError(pool)
        tags = list(map(tag, values))
        for t in tags:
            if not t or t in known:
                raise ValueError(pool)
            known[t] = pool.upper()
        for i in range(count):
            t = tags[(slot * count + i) % len(tags)]
            active[t] = known[t]
    if len(active) != TAGS_PER_RUN:
        raise ValueError("rotation")
    return active, known


def reserve_budget(token, now, *, check_only=False, cap=RUN_CAP):
    """Kullanım bilgisi olmadan ücretli çağrı yapma. Hesap bakiyesini yayımlama."""
    response = requests.get("https://api.apify.com/v2/users/me/limits",
                            headers={"Authorization": f"Bearer {token}"}, timeout=30, allow_redirects=False)
    response.raise_for_status()
    data = response.json()["data"]
    cycle = data["monthlyUsageCycle"]
    start, end = (datetime.fromisoformat(cycle[k]) for k in ("startAt", "endAt"))
    used = data["current"]["monthlyUsageUsd"]
    limit = data["limits"]["maxMonthlyUsageUsd"]
    if not (start <= now < end and number(used, -1) >= 0 and number(limit, -1) > 0):
        raise ValueError("limits")
    # İkinci sınır, gecikmeli kullanım raporlarına karşı son 31 günün üst maliyetlerini tutar.
    records = read("budget.json")
    recent = []
    for entry in records:
        dt = datetime.fromisoformat(entry["at"])
        if not 0 < number(entry["cents"]) <= 500:
            raise ValueError("budget")
        if dt > now - timedelta(days=31):
            recent.append(entry)
    reserved = sum(Decimal(str(e["cents"])) for e in recent) / Decimal(100)
    remaining = min(MONTH_LIMIT - reserved, min(MONTH_LIMIT, Decimal(str(limit))) - Decimal(str(used)))
    if remaining < cap:
        print("Bütçe sınırı: güvenli pay yetersiz. Apify aktörü çalıştırılmadı.")
        return False
    if check_only:
        print("Bütçe kontrolü geçti. Rezervasyon yapılmadı, aktör çağrılmadı.")
        return True
    recent.append({"at": now.isoformat(), "cents": int(cap * 100)})
    save("budget.json", recent)
    if os.getenv("RADAR_PERSIST_BUDGET") == "1":
        # Push reddedilirse veya araya başka çalışma girerse aktörleri başlatma.
        subprocess.run(["git", "add", "--", "budget.json"], cwd=ROOT, check=True)
        subprocess.run(["git", "commit", "-m", "Tarama bütçesini ayır", "--", "budget.json"],
                       cwd=ROOT, check=True)
        subprocess.run(["git", "push", "origin", "HEAD:main"], cwd=ROOT, check=True)
    return True


def search_payload(active):
    return {"directUrls": [f"https://www.instagram.com/explore/tags/{t}/" for t in active],
            "resultsType": "posts", "onlyPostsNewerThan": f"{MAX_AGE_DAYS} days",
            "resultsLimit": RESULTS_PER_TAG}


def record_expense(label, value):
    history = read("docs/costs.json")
    reservation = read("budget.json")[-1]
    if not history or history[-1]["at"] != reservation["at"]:
        history.append({"at": reservation["at"], "reserved": reservation["cents"]/100, "charges": {}})
    history[-1]["charges"][label] = value
    save("docs/costs.json", history)


def report_charge(response, actor, token, started):
    # Çalışma bağlantısı ve hesap bilgisi herkese açık loglara girmez.
    def lookup(path):
        res = requests.get("https://api.apify.com/v2/" + path,
                           headers={"Authorization": f"Bearer {token}"}, timeout=20, allow_redirects=False)
        res.raise_for_status()
        return res.json()["data"]

    try:
        run_id = response.headers.get("X-Apify-Actor-Run-Id")
        if not run_id:
            runs = lookup(f"acts/{actor}/runs?desc=true&limit=5")["items"]
            matches = [r for r in runs if datetime.fromisoformat(r["startedAt"]) >= started - timedelta(seconds=3)]
            if len(matches) != 1:
                raise ValueError("run")
            run_id = matches[0]["id"]
        for delay in (0, 3, 7, 12):
            if delay:
                time.sleep(delay)
            run = lookup(f"actor-runs/{run_id}")
            cost = number(run.get("usageTotalUsd"), -1)
            if cost > 0:
                break
        if cost == 0 and (not run.get("chargedEventCounts") or any(run["chargedEventCounts"].values())):
            raise ValueError("pending")
        if cost < 0 or run.get("status") != "SUCCEEDED":
            raise ValueError("cost")
        print(f"{actor} çalışma maliyeti: {cost:.6f} USD")
        return cost
    except (requests.RequestException, KeyError, TypeError, ValueError, AttributeError):
        print(f"{actor} çalışma maliyeti doğrulanamadı.")


def scrape(actor, payload, token, cap=None):
    actor = actor if "~" in actor or (len(actor) == 17 and actor.isalnum()) else "apify~" + actor
    url = f"https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items"
    track = os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RADAR_PERSIST_BUDGET") == "1"
    label = {TT_CAP:"tiktok", SENSOR_CAP:"sensor"}.get(cap, "seed" if payload.get("resultsType")=="details" else "instagram")
    if track:
        record_expense(label, None)
    started = datetime.now(timezone.utc)
    response = requests.post(url, headers={"Authorization": f"Bearer {token}"},
                             params={"maxTotalChargeUsd": str(cap or (SEED_CAP if payload.get("resultsType") == "details" else SCAN_CAP))},
                             json=payload, timeout=300, allow_redirects=False)
    response.raise_for_status()
    if track:
        record_expense(label, report_charge(response, actor, token, started))
    rows = response.json()
    if not isinstance(rows, list):
        raise ValueError("Apify")
    valid = [r for r in rows if isinstance(r, dict) and not r.get("error")]
    if rows and not valid and payload.get("resultsType") == "details":
        raise ValueError("Apify")
    if len(valid) != len(rows):
        print(f"{actor}: {len(rows)-len(valid)} hatalı kayıt atlandı.")
    return rows


SEED_POOLS = {**{k:k for k in BADGES}, "GLOBAL_LIFESTYLE":"GLOBAL_EXPERT", "TR":"TR_TREND"}


def seed_url(value):
    if isinstance(value, str) and (match := REEL.fullmatch(value.strip())):
        return f"https://www.instagram.com/reel/{match[1]}/"
    return None


def fetch_seeds(missing, token):
    try:
        rows = scrape("instagram-scraper", {"directUrls": list(missing), "resultsType": "details"}, token)
    except (requests.RequestException, ValueError):
        print("Yeni referanslar alınamadı, mevcut önbellekle devam ediliyor.")
        return {}
    found = defaultdict(list)
    for row in rows:
        if not isinstance(row, dict) or row.get("error") or row.get("errorDescription"):
            continue
        code, _ = identity(row)
        url = seed_url(row.get("inputUrl")) or seed_url(row.get("url"))
        if not url and code:
            url = seed_url(f"https://www.instagram.com/reel/{code}/")
        if not url and not code and len(missing) == 1:
            url = next(iter(missing))
        if url not in missing or (code and url.split("/")[-2] != code):
            continue
        if isinstance(row.get("hashtags"), list) or isinstance(row.get("caption"), str):
            found[url].extend(hashtags(row))
    return found


def add_seeds(seeds, active, known, token):
    requested, manual, tagged_urls = {}, [], set()
    for item in seeds:
        if isinstance(item, dict):
            url, pool = seed_url(item.get("url")), item.get("pool")
            if isinstance(pool,str) and pool in SEED_POOLS:
                tags = item.get("tags")
                clean = [tag(t) for t in tags if isinstance(t,str) and tag(t)] if isinstance(tags,list) else []
                if clean:
                    manual.append((pool,clean))
                    if url:
                        tagged_urls.add(url)
                elif url:
                    requested[url] = pool
        elif url := seed_url(item):
            requested.setdefault(url, "GLOBAL_COUPLE")
    for url in tagged_urls:
        requested.pop(url, None)
    if not requested and not manual:
        return

    cache = read("seed_cache.json", dict)
    missing = []
    for url in requested:
        entry = cache.get(url)
        if not (isinstance(entry, dict) and isinstance(entry.get("hashtags"), list)
                and all(isinstance(t, str) for t in entry["hashtags"])):
            missing.append(url)
    if len(missing) > 3:
        offset = datetime.now(timezone.utc).toordinal() % len(missing)
        missing = missing[offset:] + missing[:offset]
    fresh = fetch_seeds(missing[:3], token) if missing else {}
    counts, votes = Counter(), defaultdict(Counter)
    changed = False
    for url, pool in requested.items():
        if url in fresh:
            cache[url] = {"hashtags": fresh[url], "pool": pool}
            changed = True
        elif url in missing:
            continue
        entry = cache[url]
        if entry.get("pool") != pool:
            entry["pool"] = pool
            changed = True
        for value in entry["hashtags"]:
            t = tag(value)
            if t and t not in STOP_TAGS and t not in active and not exclusion({"hashtags":[t]}):
                counts[t] += 1
                votes[t][SEED_POOLS[entry["pool"]]] += 1
    for pool, tags in manual:
        for t in tags:
            if t not in active and t not in STOP_TAGS and not exclusion({"hashtags":[t]}):
                counts[t] += 1
                votes[t][SEED_POOLS[pool]] += 1
    if changed:
        save("seed_cache.json", cache)
    for t, _ in counts.most_common(2):
        active[t] = known.get(t, votes[t].most_common(1)[0][0])


def source(item, active):
    t = tag(item.get("hashtag"))
    if t in active:
        return t
    url = unquote(str(item.get("inputUrl") or ""))
    match = re.search(r"/(?:tags?|hashtags?)/([^/?#]+)", url, re.I)
    t = tag(match[1] if match else url)
    if t in active:
        return t
    return next((t for t in hashtags(item) if t in active), None)


def number(value, default=0):
    try:
        n = float(value)
        if not isinstance(value, bool) and math.isfinite(n) and abs(n) < 1e18:
            return n
    except (TypeError, ValueError, OverflowError):
        pass
    return default


def identity(row):
    code = str(row.get("shortCode") or "")
    url = str(row.get("url") or "").replace("/p/", "/reel/", 1)
    if not code and (match := REEL.fullmatch(url)):
        code = match[1]
    uid = str(row.get("id") or "")
    return code, uid


def media_code(uid):
    """Instagram sayısal medya kimliğini URL kısa koduna dönüştür."""
    if not re.fullmatch(r"[0-9]{1,24}(?:_[0-9]+)?", uid):
        return ""
    value = int(uid.split("_")[0])
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    result = ""
    while value:
        value, digit = divmod(value, 64)
        result = alphabet[digit] + result
    return result


def video_metrics(row):
    kinds = {re.sub("[^a-z0-9]", "", str(row.get(k) or "").lower()) for k in ("productType", "type")}
    if any(k.startswith(("carousel", "sidecar", "graphsidecar", "photo", "image", "graphimage")) for k in kinds):
        return None
    views = int(max(0, *(number(row.get(k)) for k in ("videoPlayCount", "videoViewCount", "playCount"))))
    duration = number(row.get("videoDuration"), None)
    url = row.get("videoUrl")
    if (kinds & {"clips", "clip", "reel", "reels", "video", "graphvideo", "igtv"}
            or views or (isinstance(url, str) and url.strip()) or (duration is not None and duration > 0)):
        return views, duration
    return None


# Sorgu etiketini ve kullanıcı adını konu kanıtı olarak kullanma.
TOPIC_WORDS = {
    "Beslenme": "surdurulebilirbeslenme diyetisyen diyet beslen protein kalori sagliklitarif highprotein sagliklibeslen kahvalti ogun "
                 "yemek salata atistirmalik mutfak registereddietitian dietitian dietician nutrition realisticnutrition mealprep mealplan "
                 "breakfast lunch dinner recipe healthyfood whatieatinaday wieiad snack grocery "
                 "receta nutricion ernahrung alimentation",
    "Uzman": "therapisthumor therapistpov clientpov clientstories smallbusinesspov dietitianpov nutritionisttips danisan klinik",
    "Çift": "kocam kocan karim karikoca evlilik evliy ciftmizah sevgilim couple husband wife "
            "marriage married newlywed spouse dateweekend datenight boyfriend girlfriend pareja ehepaar",
    "Günlük yaşam": "vlog minivlog gunlukvlog dailyvlog dayinmylife dayinthelife spendthedaywithme "
                    "morningroutine nightroutine sabahrutin aksamrutin rutinim gunum birgunum "
                    "lifestyle grwm getreadywithme hazirlaniyoruz hazirlaniyorum",
    "Güzellik": "makyaj everydaymakeup gunlukmakyaj ciltbakim ruj fondoten makeup skincare beauty getunreadywithme maquillage",
    "Stil": "kombin gununkombini giyim stilim dolabim outfit ootd styling capsulewardrobe lookbook tenue",
    "Ev": "evim evdekor evduzen evtopla evtemiz temizlik dekorasyon evvlog homedecor "
          "hometour apartmenttour homemaking cleanwithme sundayreset homereset kitchenreset",
}
BLOCKED = ("matematik", "maths", "mathematics", "kpss", "lgs", "tyt", "ayt", "yks",
           "kimmilyonerolmakister", "kripto", "bitcoin", "forex", "bahis", "casino", "futbol")


def words(value):
    plain = unicodedata.normalize("NFKD", str(value).casefold().replace("ı", "i"))
    return re.findall("[a-z0-9]+", plain.encode("ascii", "ignore").decode())


PHRASES = {
    "Çift": r"\b(?:eşim\w*|çift(?:ler\w*|iz|im)?|evli|esimle|karı koca|my partner)\b",
    "Günlük yaşam": r"\b(?:get ready with me|day in (?:my|the) life|morning routine|daily vlog|bir günüm)\b",
    "Beslenme": r"\b(?:tarif(?:i|im|ler\w*|ini)?|meal prep|what i eat|high protein)\b",
    "Ev": r"\b(?:ev turu|ev düzeni|ev dekorasyonu|home decor|clean with me|sunday reset)\b",
}


def topic(row):
    caption = str(row.get("caption") or "")
    tokens = words(caption) + words(" ".join(hashtags(row)))
    if any(w in BLOCKED or w.startswith(("matematik", "kpss", "kimmilyoner")) for w in tokens):
        return None
    body = words(re.sub(r"[@#]\w+", "", caption))
    for label, pattern in PHRASES.items():
        if re.search(pattern, caption, re.I):
            return label
    for label, keywords in TOPIC_WORDS.items():
        prefixes = tuple(keywords.split())
        if any(w.startswith(prefixes) for w in body):
            return label
    # Tek başına bir ilgisiz hashtag'in uzun bir açıklamayı geçirmesini önle.
    for label, keywords in TOPIC_WORDS.items():
        matches = {w for w in tokens if w.startswith(tuple(keywords.split()))}
        if matches and (len(body) <= 5 or len(matches) >= 2):
            return label
    return None


AGE_LABELS = ("0–24 saat", "1–3 gün", "3–7 gün", "7–14 gün", "14–30 gün",
              "30 gün üzeri", "geçersiz/eksik", "gelecek")


def measured_age(row, now, stats):
    try:
        dt = datetime.fromisoformat(str(row.get("timestamp")))
        dt = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        stats["geçersiz/eksik"] += 1
        return None
    days = (now - dt).total_seconds() / 86400
    if days < 0:
        stats["gelecek"] += 1
        return None
    index = sum(days > edge for edge in (1, 3, 7, 14, 30))
    stats[AGE_LABELS[index]] += 1
    return days


AI_TERMS = set("animasyon animation 3danimasyon 2danimation 3danimation cartoon cizgifilm karikatur pixar pixarstyle disneyai cgi stopmotion anime aivideo aianimation aigenerated aiart aislop yapayzekaanimasyon yapayzekaileuretildi aiileuretildi madewithai klingai soraai runwayml veo2 veo3 hailuo minimax pikalabs lumaai midjourney leonardoai".split())
AI_KEYS = {"genaidetectionmethod", "isaigenerated", "aiinfo", "aigcdescription", "isaigc",
           "isgeneratedwithai", "isai", "aigenerated", "isailabelled", "aigclabel"}


def flagged(value):
    if isinstance(value, dict):
        for k, v in value.items():
            if k.lower().replace("_", "") in AI_KEYS and v and str(v).strip().lower() not in ("", "0", "none", "false", "null"):
                return True
            if isinstance(v, dict) and flagged(v):
                return True
    return False


def artificial(row):
    author = " ".join("".join(words(row.get(k) or "")) for k in ("ownerUsername","author"))
    if flagged(row) or re.search("animasyon|animation|cartoon|toon|aivideo|aiart|karikatur", author):
        return True
    tokens = words(row.get("caption") or "") + words(" ".join(hashtags(row)))
    return any("".join(tokens[i:i+n]) in AI_TERMS for i in range(len(tokens)) for n in range(1, 5))


COOKING = re.compile(
    r"\b(?:(?:meal|lunch|dinner|breakfast|food)\s*prep(?:ping)?|(?:easy|healthy|highprotein)?recipes?"
    r"|ingredients|directions|preheat|bake\s*at|simmer|marinate|chop|dice|dressing|sauce|scoopable"
    r"|air\s*fryer|cook\s*with\s*me|what\s*i\s*eat\s*in\s*a\s*day|wieiad|full\s*day\s*of\s*eating"
    r"|(?:pratik|fit|yemek|sos|saglikli)?tarif(?:i|ler\w*|im|ini)?|malzemeler|yapilisi|hazirlanisi"
    r"|ogun\s*hazirligi|yemek\s*hazirlama|mutfakta|firinda|tavada|pisir\w*|kavur\w*"
    r"|(?:yemek|tatli|cay)\s*kasigi|su\s*bardagi)\b|(?<![a-z])(?:tbsp|tsp)s?\b"
)
UNSAFE = re.compile(
    r"\b(?:teasing\s*(?:my\s*)?husband|lingerie|bra\s*prank|clear\s*bra|bikini|spicy|nsfw"
    r"|onlyfans|sexy|thirst\s*trap|boobs|butt|bedroom\s*humor|dirty\s*humor|mustehcen|bel\s*alti)\b"
)
FOOD_ACCOUNT = re.compile("food|kitchen|cook|chef|recipe|eats|mealprep|mutfak|tarif|lezzet")
EXPERT_ACCOUNT = re.compile("dietitian|nutritionist|diyetisyen")


def exclusion(row):
    """Tek kayıt için ilk eleme nedenini döndür. Arama etiketi kanıt sayılmaz."""
    if artificial(row):
        return "ai"
    raw = "\n".join(str(row.get(k) or "") for k in
                    ("caption", "title", "videoTitle", "description", "desc", "text"))
    tags = row.get("hashtags") or []
    if isinstance(tags, str):
        tags = [tags]
    raw += "\n" + "\n".join(str(h.get("name", "") if isinstance(h, dict) else h)
                            for h in tags if isinstance(h, (str,dict)))
    text = "\n".join(" ".join(words(line)) for line in raw.splitlines())
    if COOKING.search(text):
        return "cooking"
    if UNSAFE.search(text) or re.search(r"(?<!\d)18\s*\+|\+\s*18(?!\d)", raw):
        return "nsfw"
    names = [row.get("ownerUsername"), row.get("ownerFullName")]
    for field in ("author", "authorMeta"):
        author = row.get(field)
        if isinstance(author, dict):
            names.extend(author.get(k) for k in ("name", "nickName", "nickname", "uniqueId"))
        elif isinstance(author, str):
            names.append(author)
    profile = " ".join("".join(words(name)) for name in names if name)
    if FOOD_ACCOUNT.search(profile) and not EXPERT_ACCOUNT.search(profile):
        return "cooking"
    return None


def format_age(hours):
    value, unit = (hours / 24, "gün") if hours >= 48 else (hours, "sa")
    rounded = Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{rounded} {unit}".replace(".", ",")


def relevant(row):
    if row.get("isAd") is True or row.get("hasTikTokShopProduct") is True or row.get("isSponsored") is True or "ad" in hashtags(row) or re.search(r"(?i)#ad\b", str(row.get("caption") or "")):
        return False
    tokens = words(row.get("caption") or "") + words(" ".join(hashtags(row)))
    return not any(t in BLOCKED or t.startswith(("matematik","kimmilyoner","cekilis","giveaway","sponsored",
                    "reklam","indirimkodu","promocode","betting","crypto","onlyfans","kazancgaranti"))
                   or t in ("spam","isbirligi","kpss","yks","forex") for t in tokens)


def classify(pool, views, hours, followers, median):
    _, speed, floor, viral, outlier, small = RULES[pool]
    velocity = views / max(hours, 2.0)
    ratio = views / median if median > 0 else None
    reasons = []
    if hours <= 72 and views >= floor and velocity >= speed:
        reasons.append("TRENDING")
    if views >= viral:
        reasons.append("VIRAL")
    if ratio is not None and ratio >= MIN_OUTLIER_SCORE and views >= outlier:
        reasons.append("OUTLIER")
    if followers is not None and 1000 <= followers <= 150000 and views >= small and views >= followers * 3:
        reasons.append("SMALL_CREATOR")
    return reasons, velocity, ratio


def print_funnel(tag_count, stats, platform="instagram"):
    print(f"Filtre Hunisi Özeti | {platform} | Taranan etiket: {tag_count} | no_items: {stats['no_items']}")
    for key, label in [("raw","Ham kayıt"),("valid","Geçerli API kaydı"),("video","Video/Reels"),
                       ("ai","AI/Animasyon elenen"),("nsfw","Marka uyumsuz / NSFW elenen"),
                       ("cooking","Yemek / Tarif elenen"),("matched","Kaynak ve kimlik eşleşmesi"),
                       ("unique","Kaynak içinde tekil"),("age","Yaş geçen"),("duration","Süre geçen"),
                       ("relevant","Konu/spam geçen"),("eligible","Kategori geçen"),("new","Tekil yeni")]:
        print(f"  {label}: {stats[key]}")
    print("Yaş dağılımı | " + " · ".join(f"{key}: {stats[key]}" for key in AGE_LABELS))
    print("Yeni rozetler | " + " · ".join(f"{k}: {stats[k]}" for k in REASONS))
    if not stats["new"]:
        stages = ["raw","valid","video","human","brand_safe","non_recipe","matched","unique","age","duration","relevant","eligible","new"]
        loss, key = max(((stats[a]-stats[b], b) for a,b in zip(stages,stages[1:])), key=lambda x:x[0])
        print(f"Kalibrasyon uyarısı: En çok eleme {key} ({loss})" if loss else "Kalibrasyon uyarısı: Ham kayıt yok.")


def audio_type(row):
    music = row.get("musicMeta") or row.get("musicInfo") or row.get("music") or {}
    if isinstance(music,dict):
        original = music.get("musicOriginal", music.get("uses_original_audio", music.get("isOriginal")))
        if original is True or row.get("audioType") == "original":
            return "original"
        if original is False or music.get("musicName") or music.get("song_name") or row.get("audioType") == "music":
            return "music"
    return "unknown"


def rank(rows, tag_bucket_map, seen, now, stats=None, platform="instagram"):
    if stats is None:
        stats = Counter()
    stats.clear()
    stats["raw"] = len(rows)
    stats["no_items"] = sum(isinstance(r,dict) and r.get("error")=="no_items" for r in rows)
    rows = [r for r in rows if isinstance(r,dict) and not r.get("error")]
    stats["valid"] = len(rows)
    groups = defaultdict(dict)
    seen = set(map(str, seen))
    codes = {}
    videos = []
    for row in rows:
        metrics = video_metrics(row)
        if metrics is None:
            continue
        stats["video"] += 1
        reason = exclusion(row)
        if reason:
            stats[reason] += 1
            continue
        videos.append((row,*metrics))
        code, uid = identity(row)
        if code and uid:
            codes[uid] = code
    stats["human"] = stats["video"] - stats["ai"]
    stats["brand_safe"] = stats["human"] - stats["nsfw"]
    stats["non_recipe"] = len(videos)
    for row, views, duration in videos:
        t = row.get("_sensor") or source(row, tag_bucket_map)
        code, uid = identity(row)
        key = code or codes.get(uid) or uid
        shortcode = code or codes.get(uid) or media_code(uid)
        if t not in tag_bucket_map or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", shortcode):
            continue
        if platform == "tiktok":
            key = "tt_" + shortcode
        stats["matched"] += 1
        if key not in groups[t] or views > groups[t][key][0]:
            groups[t][key] = (views,row,uid,duration,shortcode)

    best = {}
    for t,group in groups.items():
        stats["unique"] += len(group)
        pool = tag_bucket_map[t]
        eligible = []
        for key,(views,row,uid,duration,code) in group.items():
            age = measured_age(row,now,stats)
            if age is None or age > RULES[pool][0]:
                continue
            stats["age"] += 1
            if duration is not None and not MIN_DURATION_SEC <= duration <= MAX_DURATION_SEC:
                continue
            stats["duration"] += 1
            if not relevant(row):
                continue
            stats["relevant"] += 1
            eligible.append((key,views,row,uid,duration,code,age))
        median = statistics.median(v[1] for v in eligible) if len(eligible)>=3 and not t.startswith("@") else 0
        for key,views,row,uid,duration,code,age in eligible:
            followers = number(row.get("ownerFollowersCount"),None)
            reasons, velocity, ratio = classify(pool,views,age*24,followers,median)
            if not reasons:
                continue
            stats["eligible"] += 1
            if key in seen or (platform=="instagram" and (uid in seen or code in seen)):
                continue
            points = velocity * (1 + math.log1p(ratio or 0)) * (1.25 if "SMALL_CREATOR" in reasons else 1)
            if key in best and best[key]["rank_score"] >= points:
                continue
            likes, comments = (max(0,number(row.get(k))) for k in ("likesCount","commentsCount"))
            url = row["url"] if platform=="tiktok" else f"https://www.instagram.com/reel/{code}/"
            best[key] = dict(post_id=key, tag=t, bucket=pool, platform=platform, categories=reasons,
                audio_type=audio_type(row), views=views, duration=duration, timestamp=row["timestamp"],
                category=topic(row) or "Uyarlanabilir format", age_days=round(age,3), age_hours=round(age*24,2),
                outlier_score=round(ratio,2) if ratio is not None else None, views_per_hour=velocity,
                views_per_day=int(velocity*24), rank_score=points, ownerFollowersCount=followers,
                is_small_creator="SMALL_CREATOR" in reasons, engagement_rate=round((likes+comments*3)/views*100,2),
                username=str(row.get("ownerUsername") or "bilinmiyor")[:40],
                caption=str(row.get("caption") or ""), url=url, video_url=row.get("videoUrl"))
    stats["new"] = len(best)
    for item in best.values():
        stats.update(item["categories"])
    return sorted(best.values(),key=lambda r:-r["rank_score"])


def balanced(items):
    ranked = sorted(items,key=lambda r:-r["rank_score"])
    chosen, extra = [], []
    counts = Counter()
    for item in ranked:
        counts[item["bucket"]] += 1
        (chosen if counts[item["bucket"]] <= 2 else extra).append(item)
    return (chosen + extra)[:TOP_N_TO_TELEGRAM]


def download(url, file):
    parts = urlsplit(str(url))
    if parts.scheme != "https" or not (parts.hostname or "").endswith((".cdninstagram.com", ".fbcdn.net", ".instagram.com", ".tiktokcdn.com", ".tiktokcdn-us.com", ".tiktokv.com", ".tiktok.com")):
        return False
    with requests.get(url, headers=HTTP_HEADERS, stream=True, timeout=(10, 45), allow_redirects=False) as response:
        if response.status_code != 200:
            return False
        limit = 48 * 1024 * 1024
        if number(response.headers.get("Content-Length")) >= limit:
            return False
        for chunk in response.iter_content(65536):
            if file.tell() + len(chunk) >= limit:
                return False
            file.write(chunk)
        size = file.tell()
        file.seek(0)
        return size > 0


def verified_video(reply, chat, url):
    msg = reply.get("result") or {}
    video = msg.get("video") or {}
    return bool(reply.get("ok") and msg.get("message_id")
                and str(msg.get("chat", {}).get("id")) == str(chat)
                and video.get("mime_type") == "video/mp4" and video.get("file_id")
                and number(video.get("file_size")) > 0
                and any(entity.get("type") == "text_link" and entity.get("url") == url
                        for entity in msg.get("caption_entities", [])))


def telegram(item, token, chat):
    duration = f"{item['duration']:g} sn" if item["duration"] is not None else "süre bilinmiyor"
    tt = item["platform"] == "tiktok"
    code = item["post_id"] if tt else item["url"].rstrip("/").split("/")[-1]
    panel = f"https://yagib98.github.io/reels-outlier-radar/#{code}"
    badges = " + ".join(REASONS[k] for k in item["categories"])
    audio = {"original":"🎙 Orijinal Ses","music":"🎵 Müzik"}.get(item["audio_type"],"")
    label = "🎵 TikTok" if tt else "📸 IG"
    link = "TikTok Aç" if tt else "Reels Aç"
    message = (f"<b>{label} | {BADGES[item['bucket']]} | {badges}</b>\n"
               f"{item['views']:,} izlenme · ⚡ {item['views_per_hour']:,.0f}/saat · {format_age(item['age_hours'])} · {duration} {audio}\n"
               f"{html.escape(item['tag'] if item['tag'].startswith('@') else '#'+item['tag'])} · @{html.escape(item['username'])}\n"
               f"<a href=\"{item['url']}\">{link} ↗</a> · <a href=\"{panel}\">Prompt kartı</a>\n"
               f"Radar kodu <code>{code}</code>\n{html.escape(item['caption'][:180])}")
    base = f"https://api.telegram.org/bot{token}/"
    data = {"chat_id": chat, "parse_mode": "HTML"}
    try:
        with tempfile.TemporaryFile() as file:
            if download(item["video_url"], file):
                res = requests.post(base+"sendVideo", data=dict(data, caption=message),
                                    files={"video": (f"{code}.mp4", file, "video/mp4")}, timeout=120)
                if res.ok and verified_video(res.json(), chat, item["url"]):
                    print(f"Telegram doğrulandı | {code} | video/mp4 + {label} bağlantısı")
                    return "video"
    except (OSError, ValueError, AttributeError):
        pass
    try:
        res = requests.post(base+"sendMessage", data=dict(data, text=message), timeout=30)
        return "link" if res.ok and res.json().get("ok") else False
    except (OSError, ValueError, AttributeError):
        return False


def tiktok_enabled():
    return os.getenv("ENABLE_TIKTOK", "true").strip().lower() not in {"false", "0", "off", "no"}


def tiktok_actor(token):
    actor = (os.getenv("TIKTOK_ACTOR_ID") or "clockworks~tiktok-hashtag-scraper").replace("/", "~")
    if not re.fullmatch(r"[\w-]+~[\w-]+|[a-zA-Z0-9]{17}", actor):
        raise ValueError("actor")
    res = requests.get(f"https://api.apify.com/v2/acts/{actor}", headers={"Authorization": f"Bearer {token}"},
                       timeout=20, allow_redirects=False)
    res.raise_for_status()
    data = res.json()["data"]
    pricing = data["pricingInfos"][-1]
    if pricing["pricingModel"] != "PAY_PER_EVENT" or number(pricing.get("minimalMaxTotalChargeUsd")) > float(TT_CAP):
        raise ValueError("pricing")
    print("TikTok aktör erişimi ve kullandıkça ödeme modeli doğrulandı.")
    return actor


def tiktok_row(raw):
    if not isinstance(raw, dict) or raw.get("error"):
        return raw
    row = raw.copy()
    author = row.get("authorMeta") or row.get("author") or {}
    author = author if isinstance(author,dict) else {"name":author}
    meta = row.get("videoMeta") or {}
    url = str(row.get("webVideoUrl") or row.get("url") or "")
    if row.get("isSlideshow") or row.get("slideshowImageLinks") or "/photo/" in url or row.get("imagePost"):
        return {"type":"carousel"}
    match = re.search(r"@([\w.-]+)/video/(\d+)", url)
    name = str(match[1] if match else author.get("name") or author.get("uniqueId") or row.get("authorName") or "").lstrip("@")
    code = str(match[2] if match else row.get("id") or row.get("videoId") or "")
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", name) or not re.fullmatch(r"\d{1,32}", code):
        return {"error":"missing_identity"}
    stamp = row.get("createTimeISO") or row.get("timestamp") or row.get("createTime")
    if number(stamp):
        stamp = datetime.fromtimestamp(number(stamp)/(1000 if number(stamp)>1e11 else 1),timezone.utc).isoformat()
    tags = [h.get("name") if isinstance(h,dict) else h for h in row.get("hashtags") or []]
    media = row.get("mediaUrls") or []
    direct = media[0] if isinstance(media,list) and media else None
    search = row.get("searchHashtag")
    if isinstance(search, dict):
        search = search.get("name")
    row.update(url=f"https://www.tiktok.com/@{name}/video/{code}", shortCode=code, id=code,
               ownerUsername=name, ownerFollowersCount=author.get("fans") or author.get("followerCount") or row.get("ownerFollowersCount"),
               hashtag=search or row.get("hashtag") or row.get("input"), hashtags=tags,
               caption=row.get("text") or row.get("desc") or row.get("caption") or "",
               timestamp=stamp, videoDuration=meta.get("duration", row.get("duration",row.get("videoDuration"))),
               videoUrl=row.get("videoUrl") or direct or meta.get("originalDownloadAddr") or meta.get("downloadAddr") or meta.get("playAddr"),
               likesCount=row.get("diggCount") or row.get("likesCount"), commentsCount=row.get("commentCount") or row.get("commentsCount"))
    return row


def tt_rows(raw):
    rows = []
    for item in raw:
        try:
            rows.append(tiktok_row(item))
        except (ValueError, OSError, TypeError, AttributeError, OverflowError):
            rows.append({"error":"malformed"})
    return rows


def tiktok_scan(topics, now, token):
    if not tiktok_enabled():
        print("TikTok kapalı.")
        return {}, []
    slot = ((now.toordinal()-1) // 7)*3 + min(2,now.weekday()//2)
    active = {}
    for k in ("global_couple","global_expert"):
        candidates = topics[k][::2] if k=="global_expert" else topics[k]
        active[candidates[slot % len(candidates)]] = k.upper()
    print("TikTok etiketleri: " + ", ".join(active))
    try:
        actor = tiktok_actor(token)
        payload = {"hashtags":list(active), "resultsPerPage":15, "shouldDownloadVideos":False,
                   "shouldDownloadCovers":False, "shouldDownloadSlideshowImages":False}
        rows = tt_rows(scrape(actor, payload, token, TT_CAP)[:30])
        if not rows or not any(isinstance(r,dict) and not r.get("error") for r in rows):
            print("::warning::TikTok geçerli satır döndürmedi.")
        return active, rows
    except Exception as exc:
        warn_optional("TikTok", exc)
        return active, []


def warn_optional(name, exc):
    status = getattr(getattr(exc,"response",None),"status_code","")
    print(f"::warning::{name} atlandı ({type(exc).__name__} {status}). Instagram akışı devam ediyor.")


def sensor_scan(accounts, now, token):
    if not accounts:
        return None
    account = accounts[now.toordinal() % len(accounts)]
    name = account["username"].lstrip("@")
    pool = SEED_POOLS[account["pool"]]
    platform = account["platform"]
    if not re.fullmatch(r"[\w.]{1,40}", name):
        raise ValueError("username")
    if platform=="instagram":
        raw = scrape("instagram-reel-scraper", {"username":[name],"resultsLimit":5,"skipPinnedPosts":True,
                     "includeSharesCount":False,"includeTranscript":False,"includeDownloadedVideo":False},token,SENSOR_CAP)
    elif platform=="tiktok" and tiktok_enabled():
        raw = tt_rows(scrape("clockworks~free-tiktok-scraper", {"profiles":[name],"resultsPerPage":5,
                     "profileSorting":"latest","excludePinnedPosts":True,"shouldDownloadVideos":False}, token,SENSOR_CAP))
    else:
        return None
    source_key = "@"+name
    return platform, source_key, pool, [dict(r,_sensor=source_key) for r in raw[:5] if isinstance(r,dict)]


def mix_seeds(seeds, active, known, token):
    expanded = active.copy()
    add_seeds(seeds, expanded, known, token)
    for t,pool in expanded.items():
        if t not in active:
            old = next((k for k in active if active[k]==pool and k in known),None)
            if old:
                del active[old]
                active[t] = pool


def main():
    token = os.getenv("APIFY_TOKEN", "").strip()
    if not token:
        raise SystemExit("APIFY_TOKEN gerekli.")
    now = datetime.now(timezone.utc)
    topics = read("topics.json", dict)
    active, known = rotation(topics, now)
    accounts = read("sensor_accounts.json")
    seen, archive = read("seen.json"), read("docs/data.json")
    if not all(isinstance(r, dict) and r.get("post_id") for r in archive):
        raise ValueError("archive")
    seeds = read("seed_reels.json")
    check_only = os.getenv("RADAR_CHECK_ONLY") == "1"
    try:
        if not reserve_budget(token, now, check_only=check_only, cap=RUN_CAP + (Decimal("0.02") if accounts else 0)) or check_only:
            return
    except (requests.RequestException, KeyError, ValueError, TypeError, OSError, subprocess.CalledProcessError):
        raise SystemExit("Bütçe doğrulanamadı. Apify limits erişimini ve budget.json kaydını kontrol edin. Aktör başlatılmadı.") from None
    mix_seeds(seeds, active, known, token)
    print("Instagram etiketleri: " + ", ".join(active))
    rows = scrape("instagram-scraper", search_payload(active), token)[:90]
    sources = {"instagram": (active, rows), "tiktok": tiktok_scan(topics, now, token)}
    try:
        sensor = sensor_scan(accounts, now, token)
        if sensor:
            platform, key, pool, records = sensor
            sources[platform][0][key] = pool
            sources[platform][1].extend(records)
    except Exception as exc:
        warn_optional("Sensör", exc)
    items = []
    references = [seed_url(item.get("url") if isinstance(item, dict) else item) for item in seeds]
    history = seen + [r["post_id"] for r in archive] + [url.split("/")[-2] for url in references if url]
    for platform,(mapping,records) in sources.items():
        stats = Counter()
        try:
            found = rank(records, mapping, history, datetime.now(timezone.utc), stats, platform)
            print_funnel(sum(not k.startswith("@") for k in mapping), stats, platform)
            if platform=="instagram" and records and not stats["valid"] and stats["no_items"]!=len(records):
                raise ValueError("Apify")
            print(f"{platform} | MP4 adresi bulunan aday: {sum(bool(i['video_url']) for i in found)}")
            items.extend(found)
        except Exception as exc:
            if platform=="instagram":
                raise
            warn_optional("TikTok", exc)
    if not items:
        print("Telegram | Yeni aday yok.")
        return
    items.sort(key=lambda r:-r["rank_score"])
    bot, chat = (os.getenv(key, "").strip() for key in ("TG_BOT_TOKEN", "TG_CHAT_ID"))
    if bot and chat:
        for index, item in enumerate(balanced(items)):
            if index:
                time.sleep(3.1)
            item["delivery"] = telegram(item, bot, chat) or "failed"
            if item["delivery"] == "failed":
                print("Uyarı: Telegram gönderilemedi. Kayıt panelde saklandı.")
        sent = Counter(item.get("delivery") for item in items)
        print(f"Telegram | Video: {sent['video']} · Bağlantı: {sent['link']} · Hata: {sent['failed']}")
    public = [{k: v for k, v in r.items() if k != "video_url"} for r in items]
    save("docs/data.json", (public + archive)[:120])
    save("seen.json", (seen + [r["post_id"] for r in items])[-2500:])


if __name__ == "__main__":
    try:
        main()
    except requests.RequestException as exc:
        raise SystemExit(f"Apify isteği başarısız ({getattr(exc.response, 'status_code', 'bağlantı')}).") from None
    except (OSError, ValueError, KeyError, TypeError):
        raise SystemExit("JSON dosyalarını, havuzları, yazma iznini ve Apify yanıtını kontrol edin.") from None
