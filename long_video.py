"""
long_video.py
─────────────────────────────────────────────────────────────
One long (≈9 min, 16:9) Malayalam video: "60 things you didn't know
about cats and dogs", built from the cat & dog facts in facts_ml.py
(posted or not — a compilation can reuse them).

Long videos are what count toward the YouTube Partner Program's
watch-hours route (Shorts views don't), and they rely on a thumbnail,
so this also uploads a custom one (if the channel is allowed to).

Rendered fact by fact and joined with ffmpeg, so memory stays flat
however long the video is.

    python long_video.py            # build + upload
    python long_video.py --no-upload
─────────────────────────────────────────────────────────────
"""

import os
import random
import subprocess
import sys

import requests
from moviepy.editor import (VideoFileClip, ImageClip, AudioFileClip, CompositeVideoClip,
                            concatenate_videoclips)
from PIL import Image, ImageDraw, ImageFont
from pydub import AudioSegment

import youtube_bot as yb
from facts_ml import DEFAULT_QUOTES as ML_FACTS
from subscribers import ml_number

W, H     = 1280, 720
FPS      = 24
LANG     = "ml_facts"
N_EACH   = 30                      # cat facts, then dog facts
OUT_DIR  = "/tmp/long_video"
TITLE    = "പൂച്ചകളെയും നായ്ക്കളെയും കുറിച്ച് നിങ്ങൾ അറിയാത്ത 60 കാര്യങ്ങൾ 🐱🐶 | Malayalam"
# "60 things you didn't know about cats and dogs. Watch till the end!"
INTRO    = ["പൂച്ചകളെയും നായ്ക്കളെയും കുറിച്ച് നിങ്ങൾ അറിയാത്ത അറുപത് രസകരമായ കാര്യങ്ങൾ.",
            "ആദ്യം പൂച്ചകൾ, പിന്നെ നായ്ക്കൾ. അവസാനം വരെ കാണൂ!"]
# "Now, dogs!"
DOGS_START = ["ഇനി നായ്ക്കളുടെ കാര്യങ്ങൾ!"]
# "How many of these did you know? Tell us in the comments.
#  Subscribe for more videos like this. Thank you!"
OUTRO    = ["ഇതിൽ എത്രയെണ്ണം നിങ്ങൾക്ക് അറിയാമായിരുന്നു? കമന്റിൽ പറയൂ.",
            "ഇതുപോലുള്ള കൂടുതൽ വീഡിയോകൾക്കായി സബ്സ്ക്രൈബ് ചെയ്യൂ. നന്ദി!"]
CAT_KW   = ["cute cat", "kitten playing", "cat close up", "cat sleeping", "kittens"]
DOG_KW   = ["cute puppy", "dog playing", "dog running", "golden retriever", "puppies"]


def pick_facts():
    """30 cat facts and 30 dog facts, in file order."""
    pets = [f for f in ML_FACTS if f["topic"] == "pets"]
    cats = [f for f in pets if "പൂച്ച" in f["text"] and "നായ" not in f["text"]]
    dogs = [f for f in pets if "നായ" in f["text"] and "പൂച്ച" not in f["text"]]
    if len(cats) < N_EACH or len(dogs) < N_EACH:
        sys.exit(f"❌ Need {N_EACH} cat and {N_EACH} dog facts (have {len(cats)} / {len(dogs)})")
    return cats[:N_EACH], dogs[:N_EACH]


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
# Thumbnail: a cat frame and a dog frame side by side + big title
# ─────────────────────────────────────────────
def make_thumbnail(cat_clip, dog_clip):
    def frame(path):
        c = VideoFileClip(path)
        img = Image.fromarray(c.get_frame(min(2.0, c.duration / 2)))
        s = max((W // 2) / img.width, H / img.height)
        img = img.resize((int(img.width * s) + 1, int(img.height * s) + 1))
        x, y = (img.width - W // 2) // 2, (img.height - H) // 2
        return img.crop((x, y, x + W // 2, y + H))
    thumb = Image.new("RGB", (W, H))
    thumb.paste(frame(cat_clip), (0, 0))
    thumb.paste(frame(dog_clip), (W // 2, 0))
    draw = ImageDraw.Draw(thumb, "RGBA")
    draw.rectangle([0, H * 0.58, W, H], fill=(0, 0, 0, 150))
    big   = ImageFont.truetype(yb.MALAYALAM_FONT, 150)
    small = ImageFont.truetype(yb.MALAYALAM_FONT, 64)
    for text, font, y, color in [("60 രഹസ്യങ്ങൾ", big, H * 0.60, (255, 221, 0)),
                                  ("പൂച്ചയും നായയും", small, H * 0.86, (255, 255, 255))]:
        w = draw.textlength(text, font=font)
        draw.text(((W - w) / 2, y), text, font=font, fill=color,
                  stroke_width=6, stroke_fill=(0, 0, 0))
    path = f"{OUT_DIR}/thumbnail.jpg"
    thumb.save(path, quality=90)
    return path


def upload(video_path, thumb_path, description):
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
        "snippet": {"title": TITLE, "description": description,
                    "tags": ["malayalam", "cat facts", "dog facts", "cats and dogs",
                             "pets malayalam", "പൂച്ച", "നായ", "malayalam facts"],
                    "categoryId": "15",            # Pets & Animals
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


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    cats, dogs = pick_facts()
    gender = random.choice(["male", "female"])
    voice  = yb._pick_voice(gender, LANG)
    music  = sum((AudioSegment.from_file(m) for m in ("music1.mp3", "music2.mp3", "music3.mp3")),
                 AudioSegment.empty()).apply_gain(-20)
    used, sections, chapters, t, pos = set(), [], [], 0.0, 0
    thumb_clips = {}                       # first cat clip / first dog clip, for the thumbnail

    def add(segments, label, keywords, chapter=None, kind=None):
        nonlocal t, pos
        if chapter:
            chapters.append((t, chapter))
        path, dur, pos, clip = render_section(len(sections), segments, label, keywords,
                                              used, voice, music, pos)
        if kind:
            thumb_clips.setdefault(kind, clip)
        sections.append(path)
        t += dur

    add(INTRO, "പൂച്ചയും നായയും | 60 കാര്യങ്ങൾ", ["cats and dogs"] + CAT_KW + DOG_KW,
        chapter="തുടക്കം")                                          # Start
    split = yb.split_into_segments
    total_n, half = 2 * N_EACH, N_EACH // 2
    # Chapters: cats 1–15, cats 16–30, dogs 31–45, dogs 46–60
    starts = {1: ("പൂച്ചകൾ", N_EACH // 2), half + 1: ("പൂച്ചകൾ", N_EACH),
              N_EACH + 1: ("നായ്ക്കൾ", N_EACH + half), N_EACH + half + 1: ("നായ്ക്കൾ", total_n)}
    for n, f in enumerate(cats + dogs, 1):
        chapter = f"{starts[n][0]}: {n} – {starts[n][1]}" if n in starts else None
        if n == N_EACH + 1:
            add(DOGS_START, "നായ്ക്കൾ", DOG_KW, chapter=chapter)
            chapter = None
        segs = [f"{ml_number(n)}."] + split(f["text"], uppercase=False)
        if n == min(20, total_n):                      # like + subscribe, once, mid-video
            segs += yb.subscribe_ask(LANG, "spoken")
        is_cat = n <= N_EACH
        add(segs, f"{'പൂച്ച' if is_cat else 'നായ'} | {n} / {total_n}",
            [f["footage"]] + (CAT_KW if is_cat else DOG_KW), chapter=chapter,
            kind="cat" if is_cat else "dog")
    add(OUTRO, "നന്ദി!", ["cats and dogs", "cute puppy", "cute cat"], chapter="അവസാനം")  # End

    concat = f"{OUT_DIR}/concat.txt"
    with open(concat, "w") as fh:
        fh.writelines(f"file '{p}'\n" for p in sections)
    out = f"{OUT_DIR}/long_video.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat,
                    "-c", "copy", "-movflags", "+faststart", out], check=True,
                   capture_output=True)
    print(f"✅ Video: {out}  ({fmt_time(t)})")

    thumb = make_thumbnail(thumb_clips["cat"], thumb_clips["dog"])

    chapter_lines = "\n".join(f"{fmt_time(s)} {name}" for s, name in chapters)
    description = (f"{yb.subscribe_ask(LANG, 'description')}\n\n"
                   "പൂച്ചകളെയും നായ്ക്കളെയും കുറിച്ച് നിങ്ങൾ അറിയാത്ത 60 രസകരമായ കാര്യങ്ങൾ!\n\n"
                   f"{chapter_lines}\n\n"
                   "#malayalam #cats #dogs #pets #catfacts #dogfacts #malayalamfacts")
    print(description)
    if "--no-upload" not in sys.argv:
        upload(out, thumb, description)


if __name__ == "__main__":
    main()
