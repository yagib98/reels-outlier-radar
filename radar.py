"""Etiket tabanlı Reels taraması. Python 3.11+."""
import html
import json
import math
import os
import re
import statistics
import tempfile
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
RESULTS_PER_TAG = 20
TAGS_PER_RUN = 8
TOP_N_TO_TELEGRAM = 6
STOP_TAGS = set("reels reel instagram fyp foryou kesfet keşfet viral trending explore instagood video funny comedy love life fitness diet".split())
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"}
BADGES = {"GLOBAL_COUPLE": "🌍 GLOBAL ÇİFT ARBİTRAJI",
          "GLOBAL_EXPERT": "🩺 GLOBAL UZMAN / FORMAT", "TR": "🇹🇷 TR TREND"}
QUOTAS = {"global_couple": 3, "global_expert": 3, "tr": 2}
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


def scrape(actor, payload, token):
    url = f"https://api.apify.com/v2/acts/apify~{actor}/run-sync-get-dataset-items"
    response = requests.post(url, headers={"Authorization": f"Bearer {token}"},
                             json=payload, timeout=300, allow_redirects=False)
    response.raise_for_status()
    rows = response.json()
    if not isinstance(rows, list):
        raise ValueError("Apify")
    valid = [r for r in rows if isinstance(r, dict) and not r.get("error")]
    if rows and not valid and actor != "instagram-hashtag-scraper":
        raise ValueError("Apify")
    if len(valid) != len(rows):
        print(f"{actor}: {len(rows)-len(valid)} hatalı kayıt atlandı.")
    return rows


SEED_POOLS = {"GLOBAL_COUPLE": "GLOBAL_COUPLE", "GLOBAL_EXPERT": "GLOBAL_EXPERT", "TR_TREND": "TR"}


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
    fresh = fetch_seeds(missing, token) if missing else {}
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


def print_funnel(tag_count, stats):
    stages = [
        ("raw", "Ham kayıt"), ("valid", "Geçerli API kaydı"), ("video", "Video/Reels"),
        ("matched", "Etiket ve kimlik eşleşmesi"), ("unique", "Etiket içinde tekil"),
        ("age", f"Yaş (son {MAX_AGE_DAYS} gün)"),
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
            try:
                dt = datetime.fromisoformat(str(row.get("timestamp")))
                dt = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
            except (ValueError, OverflowError):
                continue
            age = max((now - dt).total_seconds() / 86400.0, 0.25)
            if dt > now or age > MAX_AGE_DAYS:
                continue
            stats["age"] += 1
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
                             timestamp=dt.isoformat(), age_days=round(age, 2), outlier_score=score,
                             views_per_day=daily, rank_score=points, ownerFollowersCount=followers,
                             is_small_creator=small, engagement_rate=round((likes + comments * 3) / max(views, 1) * 100, 2),
                             username=str(row.get("ownerUsername") or "bilinmiyor")[:40],
                             caption=str(row.get("caption") or ""), url=url, video_url=row.get("videoUrl"))
    stats["new"] = len(best)
    return sorted(best.values(), key=lambda r: -r["rank_score"])


def balanced(items):
    chosen = []
    for bucket in BADGES:
        chosen.extend([r for r in items if r["bucket"] == bucket][:2])
    chosen.extend([r for r in items if r not in chosen][:max(0, TOP_N_TO_TELEGRAM-len(chosen))])
    return sorted(chosen, key=lambda r: -r["rank_score"])[:TOP_N_TO_TELEGRAM]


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


def telegram(item, token, chat):
    duration = f"{item['duration']:g} sn" if item["duration"] is not None else "süre bilinmiyor"
    message = (f"<b>{BADGES[item['bucket']]}</b>\n"
               f"{item['outlier_score']}x · {item['views_per_day']:,}/gün · {duration}\n"
               f"#{item['tag']} · @{html.escape(item['username'])}\n"
               f"<a href=\"{item['url']}\">Reels Aç ↗</a>\n{html.escape(item['caption'][:180])}")
    base = f"https://api.telegram.org/bot{token}/"
    data = {"chat_id": chat, "parse_mode": "HTML"}
    try:
        with tempfile.TemporaryFile() as file:
            if download(item["video_url"], file):
                res = requests.post(base+"sendVideo", data=dict(data, caption=message),
                                    files={"video": ("reel.mp4", file, "video/mp4")}, timeout=120)
                if res.ok and res.json().get("ok"):
                    return True
    except (OSError, ValueError, AttributeError):
        pass
    try:
        res = requests.post(base+"sendMessage", data=dict(data, text=message), timeout=30)
        return res.ok and res.json().get("ok")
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
    add_seeds(read("seed_reels.json"), active, known, token)
    rows = scrape("instagram-hashtag-scraper", {"hashtags": list(active), "resultsType": "reels",
                                               "resultsLimit": RESULTS_PER_TAG}, token)
    stats = Counter()
    items = rank(rows, active, seen + [r["post_id"] for r in archive], datetime.now(timezone.utc), stats)
    print_funnel(len(active), stats)
    if rows and not stats["valid"]:
        raise ValueError("Apify")
    if not items:
        return
    public = [{k: v for k, v in r.items() if k != "video_url"} for r in items]
    save("docs/data.json", (public + archive)[:120])
    save("seen.json", (seen + [r["post_id"] for r in items])[-2500:])
    bot, chat = (os.getenv(key, "").strip() for key in ("TG_BOT_TOKEN", "TG_CHAT_ID"))
    if bot and chat:
        for item in balanced(items):
            if not telegram(item, bot, chat):
                print("Uyarı: Telegram gönderilemedi. Kayıt panelde saklandı.")


if __name__ == "__main__":
    try:
        main()
    except requests.RequestException as exc:
        raise SystemExit(f"Apify isteği başarısız ({getattr(exc.response, 'status_code', 'bağlantı')}).") from None
    except (OSError, ValueError, KeyError, TypeError):
        raise SystemExit("JSON dosyalarını, havuzları, yazma iznini ve Apify yanıtını kontrol edin.") from None
