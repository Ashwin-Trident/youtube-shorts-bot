"""
subscribers.py
─────────────────────────────────────────────────────────────
Live subscriber count for the end-of-Short "road to N subscribers" ask.
Kept free of the video dependencies so it can be checked on its own:

    python subscribers.py
─────────────────────────────────────────────────────────────
"""

import os
import re
import requests

CHANNEL_ID = os.environ.get("CHANNEL_ID", "UCAwi0YRrGlTn7E46RaAdtmw")

_ML_UNITS = {1: "ഒന്ന്", 2: "രണ്ട്", 3: "മൂന്ന്", 4: "നാല്", 5: "അഞ്ച്",
             6: "ആറ്", 7: "ഏഴ്", 8: "എട്ട്", 9: "ഒമ്പത്"}
_ML_TEENS = {10: "പത്ത്", 11: "പതിനൊന്ന്", 12: "പന്ത്രണ്ട്", 13: "പതിമൂന്ന്", 14: "പതിനാല്",
             15: "പതിനഞ്ച്", 16: "പതിനാറ്", 17: "പതിനേഴ്", 18: "പതിനെട്ട്", 19: "പത്തൊമ്പത്"}
# (standalone, before a unit) — "ഇരുപത്" / "ഇരുപത്തി" + "യഞ്ച്" = "ഇരുപത്തിയഞ്ച്"
_ML_TENS = {2: ("ഇരുപത്", "ഇരുപത്തി"), 3: ("മുപ്പത്", "മുപ്പത്തി"), 4: ("നാൽപ്പത്", "നാൽപ്പത്തി"),
            5: ("അമ്പത്", "അമ്പത്തി"), 6: ("അറുപത്", "അറുപത്തി"), 7: ("എഴുപത്", "എഴുപത്തി"),
            8: ("എൺപത്", "എൺപത്തി"), 9: ("തൊണ്ണൂറ്", "തൊണ്ണൂറ്റി")}
# A unit that starts with a vowel joins with a "y" glide: അഞ്ച് → യഞ്ച്, ഏഴ് → യേഴ്
_ML_GLIDE = {"അ": "യ", "ആ": "യാ", "എ": "യെ", "ഏ": "യേ", "ഒ": "യൊ"}
_ML_HUNDREDS = {1: ("നൂറ്", "നൂറ്റി"), 2: ("ഇരുനൂറ്", "ഇരുനൂറ്റി"), 3: ("മുന്നൂറ്", "മുന്നൂറ്റി"),
                4: ("നാനൂറ്", "നാനൂറ്റി"), 5: ("അഞ്ഞൂറ്", "അഞ്ഞൂറ്റി"), 6: ("അറുനൂറ്", "അറുനൂറ്റി"),
                7: ("എഴുനൂറ്", "എഴുനൂറ്റി"), 8: ("എണ്ണൂറ്", "എണ്ണൂറ്റി"),
                9: ("തൊള്ളായിരം", "തൊള്ളായിരത്തി")}
_ML_THOUSANDS = {1: "ആയിരം", 2: "രണ്ടായിരം", 3: "മൂവായിരം", 4: "നാലായിരം", 5: "അയ്യായിരം",
                 6: "ആറായിരം", 7: "ഏഴായിരം", 8: "എണ്ണായിരം", 9: "ഒമ്പതിനായിരം"}


def _ml_below_100(n):
    if n < 10:
        return _ML_UNITS[n]
    if n < 20:
        return _ML_TEENS[n]
    t, u = divmod(n, 10)
    if not u:
        return _ML_TENS[t][0]
    unit = _ML_UNITS[u]
    return _ML_TENS[t][1] + (_ML_GLIDE[unit[0]] + unit[1:] if unit[0] in _ML_GLIDE else unit)


def ml_number(n):
    """Malayalam words for 1-9,999 (e.g. 325 → "മുന്നൂറ്റി ഇരുപത്തിയഞ്ച്"); digits otherwise."""
    if not 0 < n < 10000:
        return str(n)
    th, h, rest = n // 1000, n // 100 % 10, n % 100
    words = []
    if th:
        w = _ML_THOUSANDS[th]
        words.append(w[:-1] + "ത്തി" if (h or rest) else w)   # ആയിരം → ആയിരത്തി
    if h:
        words.append(_ML_HUNDREDS[h][1 if rest else 0])
    if rest:
        words.append(_ml_below_100(rest))
    return " ".join(words)


_PAGE_PATTERNS = (
    r'"([\d.,]+)\s*([KM]?) subscribers"',                       # "544 subscribers"
    r'"subscriberCountText":\{[^}]*?"(?:simpleText|content|label)":"([\d.,]+)\s*([KM]?) subscribers',
    r'"content":"([\d.,]+)\s*([KM]?) subscribers',                 # new page header
    r'"label":"([\d.,]+)\s*([KM]?) subscribers',
    r'>\s*([\d.,]+)\s*([KM]?) subscribers\s*<',                     # mobile page HTML
)


def _count_from_page(html):
    """Subscriber count from a channel page's HTML, or None."""
    for pat in _PAGE_PATTERNS:
        m = re.search(pat, html)
        if m:
            return int(float(m.group(1).replace(",", "")) *
                       {"": 1, "K": 1000, "M": 1000000}[m.group(2)])
    return None


_subscriber_count = "unset"


def get_subscriber_count():
    """The channel's current subscriber count, or None if it can't be read.
    Tries the YouTube API with the upload credentials (works if the refresh
    token also has a read scope), then an optional YOUTUBE_API_KEY, then the
    public channel page."""
    global _subscriber_count
    if _subscriber_count != "unset":
        return _subscriber_count
    _subscriber_count = None
    api = "https://www.googleapis.com/youtube/v3/channels"
    attempts = []
    if os.environ.get("REFRESH_TOKEN"):
        def oauth():
            tok = requests.post("https://oauth2.googleapis.com/token", timeout=15, data={
                "grant_type": "refresh_token", "refresh_token": os.environ["REFRESH_TOKEN"],
                "client_id": os.environ.get("CLIENT_ID"),
                "client_secret": os.environ.get("CLIENT_SECRET")}).json()["access_token"]
            return requests.get(api, params={"part": "statistics", "id": CHANNEL_ID}, timeout=15,
                                headers={"Authorization": f"Bearer {tok}"})
        attempts.append(("YouTube API", oauth))
    if os.environ.get("YOUTUBE_API_KEY"):
        attempts.append(("API key", lambda: requests.get(api, timeout=15, params={
            "part": "statistics", "id": CHANNEL_ID, "key": os.environ["YOUTUBE_API_KEY"]})))
    for url in (f"https://www.youtube.com/channel/{CHANNEL_ID}?hl=en&gl=US",
                f"https://www.youtube.com/channel/{CHANNEL_ID}/about?hl=en&gl=US",
                f"https://m.youtube.com/channel/{CHANNEL_ID}?hl=en&gl=US"):
        attempts.append(("channel page", lambda url=url: requests.get(
            url, timeout=15, cookies={"CONSENT": "YES+1", "SOCS": "CAI"},
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
                     "Accept-Language": "en-US,en;q=0.9"})))
    for name, call in attempts:
        try:
            r = call()
            if "googleapis" in r.url:
                r.raise_for_status()
                count = int(r.json()["items"][0]["statistics"]["subscriberCount"])
            else:
                count = _count_from_page(r.text)
                if count is None:
                    title = re.search(r"<title>(.*?)</title>", r.text, re.S)
                    raise ValueError(f"count not found on the page (HTTP {r.status_code}, "
                                     f"{r.url[:60]}, title {title.group(1)[:40] if title else '-'!r})")
            print(f"👥 Subscribers: {count} (via {name})")
            _subscriber_count = count
            return count
        except Exception as e:
            print(f"⚠️  Subscriber count via {name} failed: {str(e)[:200]}")
    return None


def subscriber_goal():
    """(goal, still needed): current subscribers + 5, rounded up to the next 5
    (313 → 320, 7 more), or (None, None) if the count can't be read."""
    count = get_subscriber_count()
    if count is None:
        return None, None
    goal = -(-(count + 5) // 5) * 5
    return goal, goal - count


if __name__ == "__main__":
    print("Goal, still needed:", subscriber_goal())
