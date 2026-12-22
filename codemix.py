"""Optional code-mix spotter: runs after pipeline.py on its output folder.

Finds the language mixes Indian conversations really have, at three levels:
  clip     – English inside an Indian-language sentence (Hinglish, Tanglish, Kanglish, Manglish, Banglish, Gujlish ...)
             or two Indian languages in one clip (Bengali + Hindi, Gujarati + Hindi, Kannada + Hindi ...)
  speaker  – how much of a speaker's talk is mixed
  call     – one language / speakers use different languages / a speaker switches language between turns

  python codemix.py out            # fast: uses what the pipeline already measured (seconds)
  python codemix.py out --deep     # also listens to every clip in 2-second windows and asks the language
                                   # model which language each window is (judges by sound, not spelling)

Writes out/codemix_clips.csv, out/codemix_calls.csv and out/buckets/mixed/<mix>/ (clips + manifest per mix, e.g.
"Gujarati + Hindi", "Tanglish"), next to the per-language buckets. Does not change the pipeline's manifest.
"""
import argparse, csv, json, re, sys
from collections import Counter, defaultdict
from pathlib import Path

NAMES = {"hi": "Hinglish", "ta": "Tanglish", "kn": "Kanglish", "ml": "Manglish", "te": "Tenglish",
         "bn": "Banglish", "gu": "Gujlish", "mr": "Minglish", "pa": "Punglish", "ur": "Urdu-English",
         "or": "Odia-English", "as": "Assamese-English"}
LANG = {"hi": "Hindi", "ta": "Tamil", "kn": "Kannada", "ml": "Malayalam", "te": "Telugu", "bn": "Bengali",
        "gu": "Gujarati", "mr": "Marathi", "pa": "Punjabi", "ur": "Urdu", "or": "Odia", "as": "Assamese", "en": "English"}
INDIC = set(NAMES)
# language pairs the models confuse (same script / very similar sound): need stronger proof than one score
# sister languages: the sound model confuses them (a native Tamil speaker heard "Tamil + Telugu" clips as pure Tamil),
# so sound alone never confirms a mix inside one family: it is only marked "?" for a listener to check
FAMILY = {**{l: "dravidian" for l in ("ta", "te", "kn", "ml")},
          **{l: "indo-aryan" for l in ("hi", "bn", "gu", "mr", "pa", "ur", "or", "as", "ne")}}
sisters = lambda a, b: FAMILY.get(a, a) == FAMILY.get(b, b)
VOX_ONLY_MIN_S = 4.0  # a whole-clip score alone says nothing about a 1 s clip ("અ એદ ના" came out Gujarati + Telugu)
CLOSE = {frozenset(p) for p in [("gu", "mr"), ("bn", "as"), ("hi", "ur"), ("hi", "mr"), ("hi", "ne"), ("ta", "ml"), ("kn", "te")]}
OTHER_P = 0.35      # fast mode: a second Indian language this strong, and also spoken elsewhere in the same call
EN_SHARE = 0.2      # same threshold as pipeline.CODEMIX_EN
EN_WORDS = 2        # English words (Latin script) needed in an Indian-language transcript
WIN_S, HOP_S, WIN_P = 2.0, 1.0, 0.5   # language windows: length, step, confidence to count
OTHER_WINS = 2      # windows of a second Indian language needed to call it a mix ...
OTHER_SHARE = 0.3   # ... and their share of the clip's windows; single 2 s windows are noisy, so one also needs a
VOX_SECOND = 0.15   # second source: the whole-clip score for that language, or the language being spoken in the call


def mix_name(base, other):
    if other == "en":
        return NAMES.get(base, f"{base}-English")
    return f"{LANG.get(base, base)} + {LANG.get(other, other)}"


def english_words(text):
    """English words inside an Indian-script transcript. Mostly-Latin text is romanised Indian speech
    (Whisper writes Bengali as "ekti choto"), not English, so it gives no evidence."""
    toks = [t for t in (text or "").split() if any(c.isalpha() for c in t)]  # whole words: Indic vowel signs aren't isalpha()
    if not toks or sum(t.isascii() for t in toks) / len(toks) > 0.5:
        return []
    # 3+ letters with a vowel: drops junk like "pfffc", "cc", "ss" that a model writes for noise
    return [w for w in re.findall(r"[A-Za-z']+", text) if len(w) >= 3 and re.search("[aeiouyAEIOUY]", w)]


def decide(base, en_vox, words, win_langs, vox=None, call_langs=(), dur=None):
    """-> (label, evidence list). win_langs = top language of each confident 2 s window;
    vox = the clip's language probabilities; call_langs = other Indian languages spoken in the same call."""
    if base not in INDIC:
        return "", []
    ev, other = [], ""
    if en_vox >= EN_SHARE:
        ev.append(f"language model hears {en_vox:.0%} English")
    if len(words) >= EN_WORDS:
        ev.append("English words: " + " ".join(words[:6]))
    if win_langs:
        en_win = win_langs.count("en") / len(win_langs)
        if win_langs.count("en") >= 2 and en_win >= 0.25:
            ev.append(f"{en_win:.0%} of 2 s windows are English")
        c = Counter(l for l in win_langs if l in INDIC and l != base)
        l, k = c.most_common(1)[0] if c else ("", 0)
        share, close = k / len(win_langs), frozenset((base, l)) in CLOSE
        second = (vox or {}).get(l, 0) >= VOX_SECOND or l in call_langs
        both = base in win_langs  # a mix has both languages; windows that are ALL the other one = a wrong language guess
        if k >= OTHER_WINS and share >= OTHER_SHARE and second and both and (not close or (k >= 3 and share >= 0.4)):
            other = l
            ev.append(f"{c[other]} windows of {LANG.get(other, other)}")
    if not other and vox and (dur is None or dur >= VOX_ONLY_MIN_S):
        # close languages (Gujarati/Marathi, Hindi/Urdu) confuse the model, so only trust it if the call has that language
        l, p = max(((l, p) for l, p in vox.items() if l in INDIC and l != base), key=lambda t: t[1], default=("", 0))
        if p >= OTHER_P and l in call_langs and frozenset((base, l)) not in CLOSE:
            other = l
            ev.append(f"language model hears {p:.0%} {LANG.get(l, l)}, also spoken in this call")
    if other and not ev[:-1]:
        if sisters(base, other):
            return mix_name(base, other) + "?", ev + ["sister languages: sound alone can't tell, check by ear"]
        return mix_name(base, other), ev
    return (mix_name(base, "en"), ev) if ev else ("", [])


def selftest():
    assert mix_name("kn", "en") == "Kanglish" and mix_name("ml", "en") == "Manglish"
    assert mix_name("kn", "hi") == "Kannada + Hindi" and mix_name("gu", "en") == "Gujlish"
    assert decide("ta", 0.3, [], [])[0] == "Tanglish"
    assert decide("hi", 0.0, ["office", "meeting"], [])[0] == "Hinglish"
    assert decide("hi", 0.0, ["ok"], [])[0] == ""                       # one stray word is not a mix
    assert decide("kn", 0.0, [], ["kn", "hi", "hi", "kn"], {"kn": 0.7, "hi": 0.2})[0] == "Kannada + Hindi"
    assert decide("ta", 0.0, [], ["te", "te"], {"te": 0.3})[0] == ""                       # no Tamil heard: not a mix
    assert decide("kn", 0.0, [], ["te", "te", "kn", "te", "te", "kn"], {"te": 0.3})[0] == "Kannada + Telugu?"
    assert decide("gu", 0.0, [], [], {"gu": 0.5, "te": 0.4}, {"te"}, dur=1.0)[0] == ""     # 1 s clip: no proof
    assert decide("kn", 0.0, [], ["kn", "hi", "hi", "kn"], {"kn": 0.9})[0] == ""            # windows alone are not proof
    assert decide("kn", 0.0, [], ["kn", "gu", "gu"] + ["kn"] * 9, {"gu": 0.3})[0] == ""    # 2 of 12 windows: too few
    assert decide("hi", 0.0, [], ["en"], {})[0] == ""                                       # one English window: noise
    assert decide("bn", 0.0, [], [], {"bn": 0.5, "hi": 0.4}, {"hi"})[0] == "Bengali + Hindi?"
    assert decide("gu", 0.0, [], [], {"gu": 0.5, "mr": 0.4}, {"hi"})[0] == ""   # Marathi not in this call: likely confusion
    assert decide("gu", 0.0, [], [], {"gu": 0.5, "mr": 0.4}, {"mr"})[0] == ""   # close pair: one score is not proof
    assert decide("gu", 0.0, [], ["gu", "mr", "mr", "gu", "gu", "gu", "gu"], {"mr": 0.3})[0] == ""
    assert decide("gu", 0.0, [], ["gu", "mr", "mr", "mr", "gu"], {"mr": 0.3})[0] == "Gujarati + Marathi?"
    assert decide("gu", 0.3, [], [], {"gu": 0.5, "hi": 0.4}, {"hi"})[0] == "Gujlish"  # English evidence wins the name
    assert decide("en", 0.9, ["x", "y"], [])[0] == ""                   # English clip itself is not a mix
    assert english_words("मैंने office में call किया") == ["office", "call"]
    assert english_words("मैंने pfffc cc ss किया है") == []
    assert english_words("niko parker nijosho ekti choto boating complex") == []   # romanised Bengali


class Ears:
    """Only the language model the deep check needs (no ASR, no diarization)."""
    def __init__(self):
        import numpy as np, soundfile as sf, torch
        from speechbrain.inference.classifiers import EncoderClassifier
        from speechbrain.utils.fetching import LocalStrategy
        self.np, self.sf, self.torch = np, sf, torch
        self.lid = EncoderClassifier.from_hparams("speechbrain/lang-id-voxlingua107-ecapa", savedir="models/voxlingua",
                                                  local_strategy=LocalStrategy.COPY)
        self.codes = [l.split(":")[0] for l in self.lid.hparams.label_encoder.decode_ndim(list(range(107)))]

    def windows(self, path):
        a, sr = self.sf.read(path, dtype="float32")
        win, hop, langs = int(WIN_S * sr), int(HOP_S * sr), []
        if len(a) >= win + hop:
            batch = self.torch.from_numpy(self.np.stack([a[i:i + win] for i in range(0, len(a) - win + 1, hop)]))
            with self.torch.no_grad():
                p = self.lid.classify_batch(batch)[0].softmax(-1)
            top_p, top_i = p.max(-1)
            langs = [self.codes[i] for i, q in zip(top_i.tolist(), top_p.tolist()) if q >= WIN_P]
        return langs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default="out")
    ap.add_argument("--deep", action="store_true", help="listen again in 2 s language windows")
    args = ap.parse_args()
    selftest()
    out = Path(args.out)
    recs = [json.loads(l) for l in open(out / "manifest.jsonl", encoding="utf-8")]
    ears = Ears() if args.deep else None
    call_langs = defaultdict(set)
    for r in recs:
        if r["status"] != "reject" and r["duration_s"] >= 1.5:
            call_langs[r["source_file"]].add(r["base_language"])
    rows = []
    for n, r in enumerate(recs, 1):
        base = r["base_language"]
        # only Whisper writes English in Latin letters; Latin letters in an MMS transcript are noise, not English
        heard = [t for t, m in ((r["transcript"], r["asr_model"]), (r.get("checker_transcript"), r.get("checker_model")))
                 if t and m and m.startswith("whisper")]
        words, langs = [w for t in heard for w in english_words(t)], []
        if ears and base in INDIC and r["status"] != "reject" and r["duration_s"] >= 1.0:
            langs = ears.windows(out / r["audio_path"])
        if ears and n % 50 == 0:
            print(f"  {n}/{len(recs)} clips", flush=True)
        vox = r.get("lid_voxlingua") or {}
        label, ev = decide(base, vox.get("en", 0.0), words, langs, vox, call_langs[r["source_file"]] - {base}, r["duration_s"])
        if r.get("human_corrected"):  # a reviewer set this clip's language: their word beats the sound model
            label, ev = (mix_name(base, "en"), ["reviewer: mixed with English"]) if r["language"].endswith("-en") else ("", [])
        rows.append(dict(id=r["id"], source_file=r["source_file"], speaker_id=r["speaker_id"], base_language=base,
                         duration_s=r["duration_s"], status=r["status"], mix=label, evidence="; ".join(ev),
                         english_words=" ".join(words), window_languages=" ".join(langs), transcript=r["transcript"]))
    with open(out / "codemix_clips.csv", "w", newline="", encoding="utf-8-sig") as f:  # flagged clips only
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(x for x in rows if x["mix"])

    calls = defaultdict(list)
    for x in rows:
        calls[x["source_file"]].append(x)
    crow = []
    for src, xs in calls.items():
        secs = Counter(); spk = defaultdict(Counter)
        for x in xs:
            secs[x["base_language"]] += x["duration_s"]; spk[x["speaker_id"]][x["base_language"]] += x["duration_s"]
        main_lang = {s: c.most_common(1)[0][0] for s, c in spk.items() if sum(c.values()) >= 3}
        mixed_s = sum(x["duration_s"] for x in xs if x["mix"])
        total = sum(secs.values()) or 1
        kinds = []
        if mixed_s / total >= 0.1:
            kinds.append("code-mixed inside sentences")
        if len(set(main_lang.values())) > 1:
            kinds.append("speakers use different languages")
        if any(sum(1 for l, t in c.items() if t >= 3 and l != "en") > 1 for c in spk.values()):
            kinds.append("a speaker switches language between turns")
        crow.append(dict(source_file=src, clips=len(xs), languages=" ".join(f"{l}:{t:.0f}s" for l, t in secs.most_common()),
                         speakers_main_language=" ".join(f"{s.rsplit('_', 1)[-1]}={l}" for s, l in main_lang.items()),
                         mixed_share=round(mixed_s / total, 2), mixes=" ".join(sorted({x["mix"] for x in xs if x["mix"]})),
                         call_type="; ".join(kinds) or "one language"))
    with open(out / "codemix_calls.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(crow[0])); w.writeheader(); w.writerows(crow)

    # mixed-speech buckets: one folder per mix, rejects excluded (hard links: no extra disk space)
    import os, shutil
    root = out / "buckets" / "mixed"
    shutil.rmtree(root, ignore_errors=True)
    by_id = {r["id"]: r for r in recs}
    for m in sorted({x["mix"] for x in rows if x["mix"] and not x["mix"].endswith("?")}):  # "?" = unconfirmed
        xs = [x for x in rows if x["mix"] == m and x["status"] != "reject"]
        if not xs:
            continue
        d = root / m
        d.mkdir(parents=True, exist_ok=True)
        for x in xs:
            src = out / by_id[x["id"]]["audio_path"]
            try:
                os.link(src, d / src.name)
            except OSError:
                shutil.copy2(src, d / src.name)
        with open(d / "manifest.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(xs[0])); w.writeheader(); w.writerows(xs)

    found = Counter(x["mix"] for x in rows if x["mix"])
    print(f"clips checked: {len(rows)} ({'deep' if args.deep else 'fast'} mode)")
    print("mixed clips:", sum(found.values()), dict(found.most_common()))
    print("call types:", dict(Counter(c["call_type"] for c in crow).most_common()))
    print(f"wrote {out / 'codemix_clips.csv'} and {out / 'codemix_calls.csv'}")


if __name__ == "__main__":
    sys.exit(main())
