"""Etiket tabanlı Reels taraması. Python 3.11+."""
import html
import json
import math
import os
import re
import statistics
import subprocess
import tempfile
import unicodedata
from decimal import Decimal
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests

ROOT = Path(__file__).resolve().parent
MAX_AGE_DAYS = 7
MIN_DURATION_SEC, MAX_DURATION_SEC = 12, 65
MIN_OUTLIER_SCORE = 2.2
MIN_VIEWS_TR, MIN_VIEWS_GLOBAL = 20000, 45000
RESULTS_PER_TAG = 14
MONTH_LIMIT = Decimal("5.00")
SCAN_CAP = Decimal("0.31")
SEED_CAP = Decimal("0.01")
RUN_CAP = SCAN_CAP + SEED_CAP
MAX_RESULTS = 112
TAGS_PER_RUN = 8
TOP_N_TO_TELEGRAM = 6
STOP_TAGS = set("reels reel instagram fyp foryou kesfet keşfet viral trending explore instagood video funny comedy love life fitness diet".split())
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"}
BADGES = {"GLOBAL_COUPLE": "🌍 GLOBAL ÇİFT ARBİTRAJI",
          "GLOBAL_EXPERT": "🩺 GLOBAL UZMAN / FORMAT", "GLOBAL_LIFESTYLE": "✨ GLOBAL YAŞAM", "TR": "🇹🇷 TR TREND"}
QUOTAS = {"global_couple": 2, "global_expert": 2, "global_lifestyle": 2, "tr": 2}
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


def reserve_budget(token, now, *, check_only=False):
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
    if remaining < RUN_CAP:
        print("Bütçe sınırı: güvenli pay yetersiz. Apify aktörü çalıştırılmadı.")
        return False
    if check_only:
        print("Bütçe kontrolü geçti. Rezervasyon yapılmadı, aktör çağrılmadı.")
        return True
    recent.append({"at": now.isoformat(), "cents": int(RUN_CAP * 100)})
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
            "resultsLimit": min(RESULTS_PER_TAG, MAX_RESULTS // len(active))}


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
            runs = lookup(f"acts/apify~{actor}/runs?desc=true&limit=5")["items"]
            matches = [r for r in runs if datetime.fromisoformat(r["startedAt"]) >= started - timedelta(seconds=3)]
            if len(matches) != 1:
                raise ValueError("run")
            run_id = matches[0]["id"]
        run = lookup(f"actor-runs/{run_id}")
        cost = number(run.get("usageTotalUsd"), -1)
        if cost < 0 or run.get("status") != "SUCCEEDED":
            raise ValueError("cost")
        print(f"Apify çalışma maliyeti: {cost:.6f} USD")
    except (requests.RequestException, KeyError, TypeError, ValueError, AttributeError):
        print("Apify çalışma maliyeti doğrulanamadı.")


def scrape(actor, payload, token):
    url = f"https://api.apify.com/v2/acts/apify~{actor}/run-sync-get-dataset-items"
    started = datetime.now(timezone.utc)
    response = requests.post(url, headers={"Authorization": f"Bearer {token}"},
                             params={"maxTotalChargeUsd": str(SEED_CAP if payload["resultsType"] == "details" else SCAN_CAP)},
                             json=payload, timeout=300, allow_redirects=False)
    response.raise_for_status()
    if os.getenv("GITHUB_ACTIONS") == "true":
        report_charge(response, actor, token, started)
    rows = response.json()
    if not isinstance(rows, list):
        raise ValueError("Apify")
    valid = [r for r in rows if isinstance(r, dict) and not r.get("error")]
    if rows and not valid and payload["resultsType"] == "details":
        raise ValueError("Apify")
    if len(valid) != len(rows):
        print(f"{actor}: {len(rows)-len(valid)} hatalı kayıt atlandı.")
    return rows


SEED_POOLS = {"GLOBAL_LIFESTYLE": "GLOBAL_LIFESTYLE", "GLOBAL_COUPLE": "GLOBAL_COUPLE", "GLOBAL_EXPERT": "GLOBAL_EXPERT", "TR_TREND": "TR"}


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
    requested = {}
    for item in seeds:
        if isinstance(item, dict):
            url, pool = seed_url(item.get("url")), item.get("pool")
            if url and isinstance(pool, str) and pool in SEED_POOLS:
                requested[url] = pool
        elif url := seed_url(item):
            requested.setdefault(url, "GLOBAL_COUPLE")
    if not requested:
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
            if t and t not in STOP_TAGS and t not in active:
                counts[t] += 1
                votes[t][SEED_POOLS[entry["pool"]]] += 1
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
    "Beslenme": "diyetisyen diyet beslen protein kalori sagliklitarif highprotein sagliklibeslen kahvalti ogun "
                 "yemek salata atistirmalik mutfak registereddietitian dietitian dietician nutrition realisticnutrition mealprep mealplan "
                 "breakfast lunch dinner recipe healthyfood whatieatinaday wieiad snack grocery "
                 "receta nutricion ernahrung alimentation",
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
    return max(days, 0.25)


def print_funnel(tag_count, stats):
    stages = [
        ("raw", "Ham kayıt"), ("valid", "Geçerli API kaydı"), ("video", "Video/Reels"),
        ("matched", "Etiket ve kimlik eşleşmesi"), ("unique", "Etiket içinde tekil"),
        ("age", f"Yaş (son {MAX_AGE_DAYS} gün)"),
        ("relevant", "Aydan Bilgin konu eşleşmesi"),
        ("duration", f"Süre ({MIN_DURATION_SEC}–{MAX_DURATION_SEC} sn veya bilinmiyor)"),
        ("views", f"Minimum izlenme (TR {MIN_VIEWS_TR:,} / Global {MIN_VIEWS_GLOBAL:,})".replace(",", ".")),
        ("baseline", "Hesaplanabilir medyan"), ("outlier", f"Medyan (en az {MIN_OUTLIER_SCORE}x)"),
        ("unseen", "Daha önce görülmemiş"), ("new", "Tekil yeni outlier")]
    print(f"Filtre Hunisi Özeti | Taranan etiket: {tag_count}")
    losses = {}
    previous = stats["raw"]
    for key, label in stages:
        count = stats[key]
        losses[label] = previous - count
        print(f"  {label}: {count} (elenen {losses[label]})")
        previous = count
    print("Yaş dağılımı | " + " · ".join(f"{key}: {stats[key]}" for key in AGE_LABELS))
    if not stats["new"]:
        stage = max(losses, key=losses.get)
        reason = f"En çok eleme {stage} aşamasında ({losses[stage]} kayıt)." if stats["raw"] else "Apify ham kayıt döndürmedi."
        print(f"Kalibrasyon uyarısı: {reason}")


def rank(rows, tag_bucket_map, seen, now, stats=None):
    if stats is None:
        stats = Counter()
    stats.clear()
    stats["raw"] = len(rows)
    rows = [r for r in rows if isinstance(r, dict) and not r.get("error")]
    stats["valid"] = len(rows)
    groups = defaultdict(dict)
    seen = set(map(str, seen))
    videos = []
    codes = {}
    for row in rows:
        metrics = video_metrics(row)
        if metrics is None:
            continue
        videos.append((row, *metrics))
        code, uid = identity(row)
        if code and uid:
            codes[uid] = code
    stats["video"] = len(videos)
    for row, views, duration in videos:
        t = source(row, tag_bucket_map)
        code, uid = identity(row)
        key = code or codes.get(uid) or uid
        shortcode = code or codes.get(uid) or media_code(uid)
        if not t or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", shortcode):
            continue
        stats["matched"] += 1
        if key not in groups[t] or views > groups[t][key][0]:
            groups[t][key] = (views, row, uid, duration, shortcode)

    best = {}
    for t, group in groups.items():
        stats["unique"] += len(group)
        # Yaş ve eşik filtreleri medyanın örneklemini değiştirmemeli.
        median = statistics.median(entry[0] for entry in group.values()) if len(group) >= 3 else 0
        bucket = tag_bucket_map[t]
        for key, (views, row, uid, duration, shortcode) in group.items():
            age = measured_age(row, now, stats)
            if age is None or age > MAX_AGE_DAYS:
                continue
            stats["age"] += 1
            category = topic(row)
            if not category:
                continue
            stats["relevant"] += 1
            if duration is not None and not MIN_DURATION_SEC <= duration <= MAX_DURATION_SEC:
                continue
            stats["duration"] += 1
            if views < (MIN_VIEWS_TR if bucket == "TR" else MIN_VIEWS_GLOBAL):
                continue
            stats["views"] += 1
            if median <= 0:
                continue
            stats["baseline"] += 1
            score = round(views / median, 2)
            if score < MIN_OUTLIER_SCORE:
                continue
            stats["outlier"] += 1
            if key in seen or uid in seen or shortcode in seen:
                continue
            stats["unseen"] += 1
            daily = int(views / age)
            followers = number(row.get("ownerFollowersCount"), None)
            small = followers is not None and 0 <= followers < 150000
            points = daily * score * (1.25 if small else 1.0)
            if key in best and best[key]["rank_score"] >= points:
                continue
            likes, comments = (max(0, number(row.get(k))) for k in ("likesCount", "commentsCount"))
            url = f"https://www.instagram.com/reel/{shortcode}/"
            best[key] = dict(post_id=key, tag=t, bucket=bucket, views=views, duration=duration,
                             timestamp=row["timestamp"], category=category, age_days=round(age, 2), outlier_score=score,
                             views_per_day=daily, rank_score=points, ownerFollowersCount=followers,
                             is_small_creator=small, engagement_rate=round((likes + comments * 3) / max(views, 1) * 100, 2),
                             username=str(row.get("ownerUsername") or "bilinmiyor")[:40],
                             caption=str(row.get("caption") or ""), url=url, video_url=row.get("videoUrl"))
    stats["new"] = len(best)
    return sorted(best.values(), key=lambda r: -r["rank_score"])


def balanced(items):
    groups = defaultdict(list)
    for item in items:
        groups[item["bucket"]].append(item)
    chosen = []
    for index in range(TOP_N_TO_TELEGRAM):
        layer = [g[index] for g in groups.values() if len(g) > index]
        chosen.extend(sorted(layer, key=lambda r: -r["rank_score"]))
        if len(chosen) >= TOP_N_TO_TELEGRAM:
            break
    return sorted(chosen[:TOP_N_TO_TELEGRAM], key=lambda r: -r["rank_score"])


def download(url, file):
    parts = urlsplit(str(url))
    if parts.scheme != "https" or not (parts.hostname or "").endswith((".cdninstagram.com", ".fbcdn.net", ".instagram.com")):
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
    code = item["url"].rstrip("/").split("/")[-1]
    panel = f"https://yagib98.github.io/reels-outlier-radar/#{code}"
    message = (f"<b>{BADGES[item['bucket']]}</b>\n"
               f"{item['outlier_score']}x · {item['views_per_day']:,}/gün · {duration}\n"
               f"#{item['tag']} · @{html.escape(item['username'])}\n"
               f"<a href=\"{item['url']}\">Reels Aç ↗</a> · <a href=\"{panel}\">Prompt kartı</a>\n"
               f"Radar kodu <code>{code}</code>\n{html.escape(item['caption'][:180])}")
    base = f"https://api.telegram.org/bot{token}/"
    data = {"chat_id": chat, "parse_mode": "HTML"}
    try:
        with tempfile.TemporaryFile() as file:
            if download(item["video_url"], file):
                res = requests.post(base+"sendVideo", data=dict(data, caption=message),
                                    files={"video": (f"{code}.mp4", file, "video/mp4")}, timeout=120)
                if res.ok and verified_video(res.json(), chat, item["url"]):
                    print(f"Telegram doğrulandı | {code} | video/mp4 + Reels bağlantısı")
                    return "video"
    except (OSError, ValueError, AttributeError):
        pass
    try:
        res = requests.post(base+"sendMessage", data=dict(data, text=message), timeout=30)
        return "link" if res.ok and res.json().get("ok") else False
    except (OSError, ValueError, AttributeError):
        return False


def main():
    token = os.getenv("APIFY_TOKEN", "").strip()
    if not token:
        raise SystemExit("APIFY_TOKEN gerekli.")
    now = datetime.now(timezone.utc)
    active, known = rotation(read("topics.json", dict), now)
    seen, archive = read("seen.json"), read("docs/data.json")
    if not all(isinstance(r, dict) and r.get("post_id") for r in archive):
        raise ValueError("archive")
    seeds = read("seed_reels.json")
    check_only = os.getenv("RADAR_CHECK_ONLY") == "1"
    try:
        if not reserve_budget(token, now, check_only=check_only) or check_only:
            return
    except (requests.RequestException, KeyError, ValueError, TypeError, OSError, subprocess.CalledProcessError):
        raise SystemExit("Bütçe doğrulanamadı. Apify limits erişimini ve budget.json kaydını kontrol edin. Aktör başlatılmadı.") from None
    add_seeds(seeds, active, known, token)
    print(f"Arama: {', '.join(active)}")
    rows = scrape("instagram-scraper", search_payload(active), token)
    stats = Counter()
    items = rank(rows, active, seen + [r["post_id"] for r in archive], datetime.now(timezone.utc), stats)
    print_funnel(len(active), stats)
    if rows and not stats["valid"]:
        raise ValueError("Apify")
    if not items:
        return
    bot, chat = (os.getenv(key, "").strip() for key in ("TG_BOT_TOKEN", "TG_CHAT_ID"))
    if bot and chat:
        for item in balanced(items):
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
