"""
long_video.py
─────────────────────────────────────────────────────────────
Weekly long (≈5–8 min, 16:9) Malayalam video: "N things you didn't know
about <topic>", built from the facts in facts_ml.py (posted as Shorts or
not — a compilation can reuse them). Topics rotate (cats & dogs, food,
animals, Kerala): each week takes the one used longest ago that still has
LONG_MIN facts no earlier long video used. long_videos.json records every
long video and its fact ids, so no fact repeats across long videos.

Long videos are what count toward the YouTube Partner Program's
watch-hours route (Shorts views don't), and they rely on a thumbnail,
so this also uploads a custom one (if the channel is allowed to).

Rendered fact by fact and joined with ffmpeg, so memory stays flat
however long the video is.

    python long_video.py                  # next topic in the rotation
    python long_video.py --topic food     # a specific topic
    python long_video.py --no-upload      # build only
─────────────────────────────────────────────────────────────
"""

import datetime
import json
import os
import random
import subprocess
import sys

import requests
from moviepy.editor import VideoFileClip, ImageClip, AudioFileClip, CompositeVideoClip
from PIL import Image, ImageDraw, ImageFont
from pydub import AudioSegment

import youtube_bot as yb
from facts_ml import DEFAULT_QUOTES as ML_FACTS
from subscribers import ml_number

W, H      = 1280, 720
FPS       = 24
LANG      = "ml_facts"
LONG_MAX  = 60                      # facts per long video (≈ 7.5 min)
LONG_MIN  = 40                      # fewer unused than this → topic waits for new facts
OUT_DIR   = "/tmp/long_video"
HISTORY   = os.path.join(os.path.dirname(os.path.abspath(__file__)), "long_videos.json")
CAT_KW    = ["cute cat", "kitten playing", "cat close up", "cat sleeping", "kittens"]
DOG_KW    = ["cute puppy", "dog playing", "dog running", "golden retriever", "puppies"]
# "How many of these did you know? Tell us in the comments.
#  Subscribe for more videos like this. Thank you!"
OUTRO     = ["ഇതിൽ എത്രയെണ്ണം നിങ്ങൾക്ക് അറിയാമായിരുന്നു? കമന്റിൽ പറയൂ.",
             "ഇതുപോലുള്ള കൂടുതൽ വീഡിയോകൾക്കായി സബ്സ്ക്രൈബ് ചെയ്യൂ. നന്ദി!"]

# Each topic: its groups (label, fact filter, footage), shown in order with a
# chapter per half group. {n} = number of facts in digits, {n_ml} = in words.
LONG_TOPICS = {
    "pets": {
        "title":  "പൂച്ചകളെയും നായ്ക്കളെയും കുറിച്ച് നിങ്ങൾ അറിയാത്ത {n} കാര്യങ്ങൾ 🐱🐶 | Malayalam",
        # "{n} fun things you didn't know about cats and dogs. First cats, then dogs. Watch till the end!"
        "intro":  ["പൂച്ചകളെയും നായ്ക്കളെയും കുറിച്ച് നിങ്ങൾ അറിയാത്ത {n_ml} രസകരമായ കാര്യങ്ങൾ.",
                   "ആദ്യം പൂച്ചകൾ, പിന്നെ നായ്ക്കൾ. അവസാനം വരെ കാണൂ!"],
        "thumb":  "പൂച്ചയും നായയും",                                # Cats and dogs
        "groups": [("പൂച്ച", "പൂച്ചകൾ", lambda t: "പൂച്ച" in t and "നായ" not in t, CAT_KW, None),
                   # "Now, dogs!"
                   ("നായ", "നായ്ക്കൾ", lambda t: "നായ" in t and "പൂച്ച" not in t, DOG_KW,
                    ["ഇനി നായ്ക്കളുടെ കാര്യങ്ങൾ!"])],
        "category": "15",                                             # Pets & Animals
        "hashtags": "#malayalam #cats #dogs #pets #catfacts #dogfacts #malayalamfacts",
    },
    "food": {
        "title":  "നമ്മൾ കഴിക്കുന്ന ഭക്ഷണത്തെ കുറിച്ച് നിങ്ങൾ അറിയാത്ത {n} കാര്യങ്ങൾ 🍎 | Malayalam",
        # "{n} fun things you didn't know about the food we eat. Watch till the end!"
        "intro":  ["നമ്മൾ കഴിക്കുന്ന ഭക്ഷണത്തെ കുറിച്ച് നിങ്ങൾ അറിയാത്ത {n_ml} രസകരമായ കാര്യങ്ങൾ.",
                   "അവസാനം വരെ കാണൂ!"],
        "thumb":  "ഭക്ഷണം",                                          # Food
        "groups": [("ഭക്ഷണം", "ഭക്ഷണം", lambda t: True,
                    ["fresh fruits", "indian food", "spices", "cooking kitchen", "vegetables"], None)],
        "category": "27",                                             # Education
        "hashtags": "#malayalam #food #foodfacts #malayalamfacts #didyouknow",
    },
    "animals": {
        "title":  "ജീവികളെ കുറിച്ച് നിങ്ങൾ അറിയാത്ത {n} അത്ഭുത കാര്യങ്ങൾ 🐘 | Malayalam",
        # "{n} amazing things you didn't know about animals. Watch till the end!"
        "intro":  ["ജീവികളെ കുറിച്ച് നിങ്ങൾ അറിയാത്ത {n_ml} അത്ഭുത കാര്യങ്ങൾ.",
                   "അവസാനം വരെ കാണൂ!"],
        "thumb":  "ജീവലോകം",                                          # The living world
        "groups": [("ജീവികൾ", "ജീവികൾ", lambda t: True,
                    ["cute animals", "baby animals", "wildlife", "underwater", "birds"], None)],
        "category": "15",
        "hashtags": "#malayalam #animals #animalfacts #malayalamfacts #nature",
    },
    "kerala": {
        "title":  "നമ്മുടെ കേരളത്തെ കുറിച്ച് നിങ്ങൾ അറിയാത്ത {n} കാര്യങ്ങൾ 🌴 | Malayalam",
        # "{n} things you didn't know about our Kerala. Watch till the end!"
        "intro":  ["നമ്മുടെ കേരളത്തെ കുറിച്ച് നിങ്ങൾ അറിയാത്ത {n_ml} കാര്യങ്ങൾ.",
                   "അവസാനം വരെ കാണൂ!"],
        "thumb":  "നമ്മുടെ കേരളം",                                     # Our Kerala
        "groups": [("കേരളം", "കേരളം", lambda t: True,
                    ["kerala backwaters", "kerala landscape", "coconut trees", "kerala village",
                     "tea plantation"], None)],
        "category": "27",
        "hashtags": "#malayalam #kerala #keralafacts #malayalamfacts #godsowncountry",
    },
}


def load_history():
    try:
        with open(HISTORY, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return []


def pick_facts(topic, history):
    """Per group, the facts no earlier long video used (file order), as many as
    fit in LONG_MAX split evenly over the groups — or None if under LONG_MIN."""
    cfg   = LONG_TOPICS[topic]
    done  = {i for v in history for i in v["fact_ids"]}
    facts = [f for f in ML_FACTS if f["topic"] == topic and f["id"] not in done]
    pools = [[f for f in facts if keep(f["text"])] for _, _, keep, _, _ in cfg["groups"]]
    each  = min([LONG_MAX // len(pools)] + [len(p) for p in pools])
    if each * len(pools) < LONG_MIN:
        return None
    return [p[:each] for p in pools]


def choose_topic(history, forced=None):
    """The forced topic, else the one whose last long video is oldest
    (never used first) among topics with enough unused facts."""
    last = {}
    for v in history:
        last[v["topic"]] = max(last.get(v["topic"], ""), v["date"])
    for topic in ([forced] if forced else sorted(LONG_TOPICS, key=lambda t: last.get(t, ""))):
        groups = pick_facts(topic, history)
        if groups:
            return topic, groups
        print(f"⏭  {topic}: fewer than {LONG_MIN} facts unused by earlier long videos")
    return None, None


# ─────────────────────────────────────────────
# Landscape footage from Pexels
# ─────────────────────────────────────────────
_url_cache, _file_cache = {}, {}


def landscape_urls(keyword):
    if keyword in _url_cache:
        return _url_cache[keyword]
    urls = []
    try:
        r = requests.get("https://api.pexels.com/videos/search",
                         headers={"Authorization": os.environ.get("PEXELS_API_KEY", "")},
                         params={"query": keyword, "per_page": 15,
                                 "orientation": "landscape", "size": "medium"},
                         timeout=15)
        for video in (r.json().get("videos", []) if r.status_code == 200 else []):
            # Smallest mp4 that is still at least 720p (decoding is the slow part)
            files = [f for f in video.get("video_files", [])
                     if f.get("file_type") == "video/mp4" and (f.get("height") or 0) >= H]
            if files:
                urls.append(min(files, key=lambda f: f["height"])["link"])
    except Exception as e:
        print(f"⚠️ Pexels error for '{keyword}': {e}")
    random.shuffle(urls)
    _url_cache[keyword] = urls
    print(f"   🎨 '{keyword}': {len(urls)} clips")
    return urls


def next_clip(keywords, used):
    """A downloaded clip for these searches that this video hasn't used yet."""
    for kw in keywords:
        for url in landscape_urls(kw):
            if url in used:
                continue
            used.add(url)
            try:
                if url not in _file_cache:
                    _file_cache[url] = yb.download_video(url)
                return _file_cache[url]
            except Exception as e:
                print(f"   ⚠️  Download failed: {e}")
    # Out of fresh clips: reuse one
    return random.choice(list(_file_cache.values()))


def background(path, duration):
    """(clip, reader): the clip cropped to 16:9 and trimmed or looped to duration."""
    raw = VideoFileClip(path)
    scale = max(W / raw.w, H / raw.h)
    clip = raw.resize((int(raw.w * scale) + 1, int(raw.h * scale) + 1))
    clip = clip.crop(x_center=clip.w / 2, y_center=clip.h / 2, width=W, height=H)
    start = 1.0 if clip.duration > duration + 1.5 else 0.0
    if clip.duration - start >= duration:
        return clip.subclip(start, start + duration), raw
    return clip.loop(duration=duration), raw


# ─────────────────────────────────────────────
# One section = one fact (or the intro / outro)
# ─────────────────────────────────────────────
def render_section(idx, segments, label, keywords, used, voice, music, music_pos):
    tts, durs = [], []
    for j, seg in enumerate(segments):
        path = f"{OUT_DIR}/tts_{idx:03d}_{j:02d}.wav"
        durs.append(yb._synth_one(seg, path, voice, None))
        tts.append(path)
    pause = 150
    voice_track = AudioSegment.empty()
    for p in tts:
        voice_track += AudioSegment.from_file(p).apply_gain(5) + AudioSegment.silent(pause)
    voice_track += AudioSegment.silent(250)              # a beat between facts
    length_ms = len(voice_track)
    bed = music[music_pos:music_pos + length_ms]
    if len(bed) < length_ms:
        bed += music[:length_ms - len(bed)]
    audio_path = f"{OUT_DIR}/audio_{idx:03d}.wav"
    voice_track.overlay(bed).export(audio_path, format="wav")
    total = length_ms / 1000.0

    starts, seg_durs, t = [], [], 0.0
    for d in durs:
        starts.append(t)
        seg_durs.append(d + pause / 1000.0)
        t += d + pause / 1000.0

    clip_path = next_clip(keywords, used)
    bg, reader = background(clip_path, total)
    slides = yb.build_quote_slides(segments, starts, seg_durs, size=(W, H), lang=LANG)
    top = ImageClip(yb.create_author_image(label, size=(W, H), font_path=yb.MALAYALAM_FONT,
                                           uppercase=False, prefix="")).set_duration(total)
    out = f"{OUT_DIR}/section_{idx:03d}.mp4"
    (CompositeVideoClip([bg] + slides + [top], size=(W, H))
     .set_duration(total).set_audio(AudioFileClip(audio_path))
     .write_videofile(out, fps=FPS, codec="libx264", audio_codec="aac", audio_fps=44100,
                      preset="veryfast", threads=2, logger=None))
    reader.close()
    print(f"🎬 Section {idx}: {total:.1f}s  ({label})")
    return out, total, music_pos + length_ms, clip_path


def fmt_time(s):
    s = int(s)
    return f"{s // 60}:{s % 60:02d}"


# ─────────────────────────────────────────────
# Thumbnail: two frames side by side + big title
# ─────────────────────────────────────────────
def make_thumbnail(left_clip, right_clip, total_n, subtitle):
    def frame(path):
        c = VideoFileClip(path)
        img = Image.fromarray(c.get_frame(min(2.0, c.duration / 2)))
        s = max((W // 2) / img.width, H / img.height)
        img = img.resize((int(img.width * s) + 1, int(img.height * s) + 1))
        x, y = (img.width - W // 2) // 2, (img.height - H) // 2
        return img.crop((x, y, x + W // 2, y + H))
    thumb = Image.new("RGB", (W, H))
    thumb.paste(frame(left_clip), (0, 0))
    thumb.paste(frame(right_clip), (W // 2, 0))
    draw = ImageDraw.Draw(thumb, "RGBA")
    draw.rectangle([0, H * 0.58, W, H], fill=(0, 0, 0, 150))
    big   = ImageFont.truetype(yb.MALAYALAM_FONT, 150)
    small = ImageFont.truetype(yb.MALAYALAM_FONT, 64)
    # "<N> secrets" / topic
    for text, font, y, color in [(f"{total_n} രഹസ്യങ്ങൾ", big, H * 0.60, (255, 221, 0)),
                                  (subtitle, small, H * 0.86, (255, 255, 255))]:
        w = draw.textlength(text, font=font)
        draw.text(((W - w) / 2, y), text, font=font, fill=color,
                  stroke_width=6, stroke_fill=(0, 0, 0))
    path = f"{OUT_DIR}/thumbnail.jpg"
    thumb.save(path, quality=90)
    return path


def upload(video_path, thumb_path, title, description, category):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    import google.auth.transport.requests

    creds = Credentials(None, refresh_token=os.environ.get("REFRESH_TOKEN"),
                        token_uri="https://oauth2.googleapis.com/token",
                        client_id=os.environ.get("CLIENT_ID"),
                        client_secret=os.environ.get("CLIENT_SECRET"),
                        scopes=["https://www.googleapis.com/auth/youtube.upload"])
    creds.refresh(google.auth.transport.requests.Request())
    youtube = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {"title": title, "description": description,
                    "tags": ["malayalam", "malayalam facts", "did you know", "facts"]
                            + [h.lstrip("#") for h in description.split() if h.startswith("#")],
                    "categoryId": category,
                    "defaultLanguage": "ml", "defaultAudioLanguage": "ml"},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
    }
    vid = (youtube.videos()
           .insert(part="snippet,status", body=body,
                   media_body=MediaFileUpload(video_path, chunksize=-1, resumable=True))
           .execute())["id"]
    print(f"✅ Uploaded! https://youtube.com/watch?v={vid}")
    try:
        youtube.thumbnails().set(videoId=vid, media_body=MediaFileUpload(thumb_path)).execute()
        print("🖼  Custom thumbnail set")
    except Exception as e:
        # Needs a phone-verified channel; YouTube's auto thumbnail is used otherwise
        print(f"⚠️  Custom thumbnail not set: {str(e)[:200]}")
    return vid


def record(topic, video_id, fact_ids):
    """Append this video to long_videos.json and push it (so next week's run
    knows which facts are used). Safe outside a git checkout."""
    history = load_history()
    history.append({"date": datetime.date.today().isoformat(), "topic": topic,
                    "video_id": video_id, "fact_ids": fact_ids})
    with open(HISTORY, "w", encoding="utf-8") as fh:
        json.dump(history, fh, ensure_ascii=False, indent=1)
    run = lambda *cmd: subprocess.run(list(cmd), capture_output=True, text=True,
                                      cwd=os.path.dirname(HISTORY))
    run("git", "config", "user.name", "github-actions[bot]")
    run("git", "config", "user.email", "github-actions[bot]@users.noreply.github.com")
    run("git", "add", os.path.basename(HISTORY))
    run("git", "commit", "-m", f"chore: record long video {video_id} ({topic}) [skip ci]")
    run("git", "pull", "--rebase")
    push = run("git", "push")
    print("📝 long_videos.json pushed" if push.returncode == 0
          else f"⚠️  Could not push long_videos.json: {push.stderr.strip()}")


def main():
    forced = sys.argv[sys.argv.index("--topic") + 1] if "--topic" in sys.argv else None
    topic, groups = choose_topic(load_history(), forced)
    if not topic:
        print("⏸  No topic has enough new facts for a long video this week — add facts to facts_ml.py.")
        return
    cfg     = LONG_TOPICS[topic]
    total_n = sum(len(g) for g in groups)
    print(f"🎞  Long video: {topic}, {total_n} facts")

    os.makedirs(OUT_DIR, exist_ok=True)
    gender = random.choice(["male", "female"])
    voice  = yb._pick_voice(gender, LANG)
    music  = sum((AudioSegment.from_file(m) for m in ("music1.mp3", "music2.mp3", "music3.mp3")),
                 AudioSegment.empty()).apply_gain(-20)
    used, sections, chapters, t, pos = set(), [], [], 0.0, 0
    thumb_clips = []                       # first clip of each group, for the thumbnail

    def add(segments, label, keywords, chapter=None, first_of_group=False):
        nonlocal t, pos
        if chapter:
            chapters.append((t, chapter))
        path, dur, pos, clip = render_section(len(sections), segments, label, keywords,
                                              used, voice, music, pos)
        if first_of_group:
            thumb_clips.append(clip)
        sections.append(path)
        t += dur

    all_kw = [kw for g in cfg["groups"] for kw in g[3]]
    add([line.format(n_ml=ml_number(total_n)) for line in cfg["intro"]],
        f"{cfg['thumb']} | {total_n} കാര്യങ്ങൾ", all_kw, chapter="തുടക്കം")      # Start
    split = yb.split_into_segments
    n = 0
    for (label, chapter_name, _, keywords, opener), facts in zip(cfg["groups"], groups):
        half = (len(facts) + 1) // 2
        if opener:
            add(opener, chapter_name, keywords)
        for i, f in enumerate(facts):
            n += 1
            chapter = None
            if i in (0, half):                                   # a chapter per half group
                end = n + (half if i == 0 else len(facts) - half) - 1
                chapter = f"{chapter_name}: {n} – {end}"
            segs = [f"{ml_number(n)}."] + split(f["text"], uppercase=False)
            if n == min(20, total_n):                  # like + subscribe, once, mid-video
                segs += yb.subscribe_ask(LANG, "spoken")
            add(segs, f"{label} | {n} / {total_n}", [f["footage"]] + keywords,
                chapter=chapter, first_of_group=(i == 0))
    add(OUTRO, "നന്ദി!", all_kw[:3], chapter="അവസാനം")                        # End

    concat = f"{OUT_DIR}/concat.txt"
    with open(concat, "w") as fh:
        fh.writelines(f"file '{p}'\n" for p in sections)
    out = f"{OUT_DIR}/long_video.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat,
                    "-c", "copy", "-movflags", "+faststart", out], check=True,
                   capture_output=True)
    print(f"✅ Video: {out}  ({fmt_time(t)})")

    if len(thumb_clips) < 2:                       # one group: its first and middle clips
        thumb_clips.append(list(_file_cache.values())[len(_file_cache) // 2])
    thumb = make_thumbnail(thumb_clips[0], thumb_clips[1], total_n, cfg["thumb"])

    chapter_lines = "\n".join(f"{fmt_time(s)} {name}" for s, name in chapters)
    title = cfg["title"].format(n=total_n)
    description = (f"{yb.subscribe_ask(LANG, 'description')}\n\n"
                   f"{cfg['intro'][0].format(n_ml=total_n)}\n\n"
                   f"{chapter_lines}\n\n{cfg['hashtags']}")
    print(title); print(description)
    if "--no-upload" not in sys.argv:
        vid = upload(out, thumb, title, description, cfg["category"])
        record(topic, vid, [f["id"] for g in groups for f in g])


if __name__ == "__main__":
    main()
