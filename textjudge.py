"""Text-only judge (mentor's idea): transcribe each clip ONCE, then judge all earlier steps from the text alone.
Only clips the judge flags go back to the expensive audio loops (re-transcription, language retries).

    python textjudge.py out --transcribe   # one-pass transcripts for every clip in out/manifest.jsonl (needs the venv)
    python textjudge.py out                # judge + compare with the full loop pipeline -> out/textjudge_eval.md

What the text can check, per earlier step:
  cutting      empty, starts half-way through a syllable, too many / too few letters for the clip's length
  speakers     clip's language differs from the rest of that speaker's clips (wrong speaker or wrong language)
  language     wrong script; too short to tell alone
  (tried and dropped: "words never seen in this language elsewhere in the data" – half its flags were fine clips,
   the vocabulary of 5 h of audio is too small; with a real dictionary or text LM it is worth retrying)
  transcript   repetition, stock phrases models invent ("thanks for watching")
"+asr" variant also uses the confidence numbers the ASR model returns with the text (free: no extra audio pass).
"""
import argparse, json, sys, time, unicodedata, zlib
from collections import Counter, defaultdict
from pathlib import Path

from pipeline import (CONF_OK, CPS_HARD_MAX, CPS_HARD_MIN, CPS_SOFT, EDGE_PAD_S, HALLU, SR, WORD_UNSURE,
                      cer, combine_lid, latin_share, norm, repetitive, script_ok, starts_mid_word)

UNSURE_MAX = 0.3    # +asr: share of words the model itself is unsure of
SHORT_S = 1.5       # same as pipeline: a shorter clip takes its speaker's language
CHANGED_CER = 0.15  # final transcript differs from the one-pass transcript by more than this -> the loops changed it


def one_pass_language(recs):
    """Round-1 language decision without any loop: clip's own LID vote mixed with its speaker's (pipeline formula)."""
    by_spk = defaultdict(list)
    for r in recs:
        by_spk[r["speaker_id"]].append(r)
    out = {}
    for us in by_spk.values():
        total = sum(r["duration_s"] for r in us)
        vox = Counter()
        for r in us:
            for l, p in r["lid_voxlingua"].items():
                vox[l] += p * r["duration_s"] / total
        prior = combine_lid(us[0]["lid_whisper_speaker"], vox)
        for r in us:
            w = 0.5 * min(r["duration_s"] / 4, 1.0)
            lid = Counter({l: w * r["lid_voxlingua"].get(l, 0) + (1 - w) * prior.get(l, 0)
                           for l in {*r["lid_voxlingua"], *prior}})
            out[r["id"]] = lid.most_common(1)[0][0]
    return out


def transcribe(out, threads):
    sys.path.insert(0, str(Path(__file__).parent))
    import soundfile as sf
    from pipeline import Models, maker_asr
    recs = [json.loads(l) for l in open(out / "manifest.jsonl", encoding="utf-8")]
    lang = one_pass_language(recs)
    dst = out / "singlepass.jsonl"
    done = {json.loads(l)["id"] for l in open(dst, encoding="utf-8")} if dst.exists() else set()
    todo = sorted((r for r in recs if r["id"] not in done), key=lambda r: lang[r["id"]])  # fewer adapter swaps
    M, t0 = Models(threads), time.time()
    t_asr = 0.0
    with open(dst, "a", encoding="utf-8") as f:
        for n, r in enumerate(todo, 1):
            a, _ = sf.read(str(out / r["audio_path"]), dtype="float32")
            if r.get("asr_fix") == "edge_pad":  # undo round 2's extra audio: one pass uses the plain cut
                p = int(EDGE_PAD_S * SR)
                a = a[p:-p] if len(a) > 4 * p else a
            t = time.time()
            x = maker_asr(M, a, lang[r["id"]])
            t_asr += time.time() - t
            f.write(json.dumps(dict(id=r["id"], lang=lang[r["id"]], text=x["text"], logprob=x["logprob"],
                                    model=x["model"], words=x.get("words"), secs=round(time.time() - t, 2)),
                               ensure_ascii=False) + "\n")
            if n % 50 == 0:
                print(f"{n}/{len(todo)} {time.time() - t0:.0f}s", flush=True)
    print(f"one pass: {len(todo)} clips, ASR time {t_asr:.0f}s, total {time.time() - t0:.0f}s")


def judge(c, spk_lang, use_asr=False):
    """c: one-pass clip {text, lang, dur, file, logprob, model, words}. Returns the list of flags (empty = pass)."""
    t, lang, dur = c["text"], c["lang"], c["dur"]
    na = norm(t)
    cps = len(na.replace(" ", "")) / max(dur, 1e-3)
    f = []
    # cutting
    if not na: return ["empty"]
    if starts_mid_word(t): f.append("starts_mid_word")
    if cps > CPS_HARD_MAX or (dur > 2 and cps < CPS_HARD_MIN): f.append("letters_dont_fit_duration")
    elif not CPS_SOFT[0] <= cps <= CPS_SOFT[1]: f.append("odd_speaking_rate")
    # transcript
    if any(norm(h) in na for h in HALLU): f.append("stock_phrase")
    if repetitive(na) or (len(na) > 40 and len(na.encode()) / len(zlib.compress(na.encode())) > 2.4):
        f.append("repetition")
    # language
    mixed = lang != "en" and 0.15 <= latin_share(t) <= 0.85
    if not script_ok(t, lang, mixed): f.append("wrong_script")
    # speakers: a clip in a different language than the rest of its speaker -> wrong speaker or wrong language
    sl = None
    if c["spk"] in spk_lang:  # the speaker's language from their OTHER clips, so a wrong clip can't vote for itself
        cnt, n = spk_lang[c["spk"]]
        cnt = Counter(cnt); cnt[lang] -= dur
        if n > 1 and sum(v for v in cnt.values() if v > 0) >= 4:
            sl = cnt.most_common(1)[0][0]
    if sl and sl != lang: f.append("differs_from_speaker")
    if dur < SHORT_S and not sl: f.append("too_short_alone")
    if use_asr:
        if c["logprob"] < CONF_OK[c["model"]]: f.append("low_asr_confidence")
        if c.get("words") and sum(p < WORD_UNSURE for _, p in c["words"]) / len(c["words"]) > UNSURE_MAX:
            f.append("many_unsure_words")
    return f


def speaker_languages(clips):
    """speaker -> (seconds per language, number of clips)."""
    by, n = defaultdict(Counter), Counter()
    for c in clips:
        by[c["spk"]][c["lang"]] += c["dur"]
        n[c["spk"]] += 1
    return {s: (by[s], n[s]) for s in by}


def loop_cost(r):
    """ASR runs the full pipeline spent on a clip (lower bound: an all-language probe is counted as 2)."""
    n = 2 if "asr probe:" in " ".join(r["lid_log"]) else 0
    for line in r["asr_log"]:
        k = 2 if "split at pause" in line else 1
        n += k * (2 if r["checker_model"] else 1)
    return n


def evaluate(out):
    recs = {(r := json.loads(l))["id"]: r for l in open(out / "manifest.jsonl", encoding="utf-8")}
    sp = [json.loads(l) for l in open(out / "singlepass.jsonl", encoding="utf-8")]
    clips = [dict(s, dur=recs[s["id"]]["duration_s"], file=recs[s["id"]]["source_file"],
                  spk=recs[s["id"]]["speaker_id"]) for s in sp]
    spk_lang = speaker_languages(clips)
    rows = []
    for c in clips:
        r = recs[c["id"]]
        need = []
        if r["base_language"] != c["lang"]: need.append("language changed")
        if cer(norm(r["transcript"]), norm(c["text"])) > CHANGED_CER: need.append("transcript changed")
        if r["status"] != "accept": need.append("sent to human / rejected")
        rows.append(dict(id=c["id"], need=need, text=judge(c, spk_lang), asr=judge(c, spk_lang, True),
                         cost=loop_cost(r), lang=c["lang"], final_lang=r["base_language"], status=r["status"]))
    n = len(rows)
    pos = [x for x in rows if x["need"]]
    neg = [x for x in rows if not x["need"]]
    full = sum(x["cost"] for x in rows)
    secs = sum(s["secs"] for s in sp)
    L = [f"# Text-only judge vs. the audio judge loops ({n} clips)", "",
         "**Setup.** Each clip transcribed once (language from the first LID vote, no loops, no checker model). "
         "The text judge reads only that transcript (+ the clip's length and speaker id). Compared with what the "
         "full pipeline (all judge loops, second model) ended up doing on the same clip.", "",
         f"- Clips where the full pipeline changed something or did not accept: **{len(pos)}** "
         f"(language changed {sum('language changed' in x['need'] for x in pos)}, transcript changed "
         f"{sum('transcript changed' in x['need'] for x in pos)}, not accepted {sum('sent to human / rejected' in x['need'] for x in pos)})",
         f"- Clips where one pass was already enough (accepted, same language, same text): **{len(neg)}**", "",
         "| judge | flags (escalated) | catches clips that needed more | flags clips that were fine | ASR runs vs. today |",
         "|---|---|---|---|---|"]
    for k, name in (("text", "text only"), ("asr", "text + ASR confidence")):
        esc = [x for x in rows if x[k]]
        caught = sum(bool(x[k]) for x in pos)
        cost = n + sum(x["cost"] for x in esc)  # one pass for all + today's loops for the escalated clips
        L.append(f"| {name} | {len(esc)} ({len(esc)/n:.0%}) | {caught}/{len(pos)} ({caught/max(len(pos),1):.0%}) | "
                 f"{sum(bool(x[k]) for x in neg)}/{len(neg)} ({sum(bool(x[k]) for x in neg)/max(len(neg),1):.0%}) | "
                 f"{cost} vs {full} (**{1 - cost/full:.0%} fewer**) |")
    esc = [x for x in rows if x["asr"]]
    rescued = [x for x in rows if x["need"] and x["status"] == "accept"]
    L.append(f"| text + ASR confidence, flagged → **human, no audio loops** | {len(esc)} ({len(esc)/n:.0%}) | "
             f"{sum(bool(x['asr']) for x in pos)}/{len(pos)} | {sum(bool(x['asr']) for x in neg)}/{len(neg)} | "
             f"{n} vs {full} (**{1 - n/full:.0%} fewer**) |")
    L += ["", f"**What the audio loops actually buy:** only {len(rescued)} of {n} clips ({len(rescued)/n:.1%}) were changed "
          f"by the loops *and then accepted*. Every other clip the loops worked on still ended with a human or was rejected. "
          f"Of those {len(rescued)}, the text judge flags {sum(bool(x['asr']) for x in rescued)} – so with "
          f"flagged → human they are not lost, just reviewed by a person instead of fixed automatically."]
    L += ["", f"ASR runs today: at least {full} ({full/n:.1f} per clip; an all-language probe counted as 2). "
          f"One pass: {n} runs, measured {secs/60:.1f} min of ASR on this laptop.", "",
          "## Recall by problem type", "", "| what the loops found | clips | text only | text + ASR confidence |", "|---|---|---|---|"]
    for kind in ("language changed", "transcript changed", "sent to human / rejected"):
        xs = [x for x in pos if kind in x["need"]]
        L.append(f"| {kind} | {len(xs)} | {sum(bool(x['text']) for x in xs)/max(len(xs),1):.0%} | "
                 f"{sum(bool(x['asr']) for x in xs)/max(len(xs),1):.0%} |")
    L += ["", "## Which text checks fire", "", "| check | clips | of which needed more |", "|---|---|---|"]
    cnt, hit = Counter(), Counter()
    for x in rows:
        for fl in x["asr"]:
            cnt[fl] += 1
            hit[fl] += bool(x["need"])
    L += [f"| {fl} | {c} | {hit[fl]} ({hit[fl]/c:.0%}) |" for fl, c in cnt.most_common()]
    miss = [x for x in pos if not x["asr"]]
    L += ["", f"## Missed by the text judge ({len(miss)} clips)", "", "| what the loops did | clips |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in Counter(", ".join(x["need"]) for x in miss).most_common()]
    ex = [x for x in miss if "language changed" in x["need"]][:8]
    if ex:
        L += ["", "Language changes it missed: " + ", ".join(f"{x['id']} ({x['lang']}→{x['final_lang']})" for x in ex)]
    x59 = next((x for x in rows if x["id"] == "audio_059_0000"), None)
    if x59:
        L += ["", f"Reviewer's case audio_059_0000 (\"photos ilva\", Kannada): one pass said {x59['lang']}; "
              f"text judge flags: {', '.join(x59['asr']) or 'none'}"]
    (out / "textjudge_eval.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    with open(out / "textjudge_flags.jsonl", "w", encoding="utf-8") as f:
        for x in rows:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    print("\n".join(L))


def selftest():
    c = dict(text="ನಮಸ್ಕಾರ ಹೇಗಿದ್ದೀರಾ ಚೆನ್ನಾಗಿದ್ದೀನಿ", lang="kn", dur=2.0, file="c", spk="s", logprob=-0.1,
             model="mms", words=[["x", 0.9]] * 3)
    kn = {"s": (Counter(kn=10.0), 3)}
    assert judge(c, kn, True) == [], judge(c, kn, True)
    assert "wrong_script" in judge(dict(c, text="केसरक झोह"), {})
    assert "starts_mid_word" in judge(dict(c, text="ಾಚಿಕ್ಕದರಿಂದ ನಮಸ್ಕಾರ"), {})
    assert "differs_from_speaker" in judge(c, {"s": (Counter(te=10.0, kn=2.0), 3)})
    assert "differs_from_speaker" not in judge(c, {"s": (Counter(kn=2.0), 1)})  # only itself: no evidence
    assert "too_short_alone" in judge(dict(c, dur=1.2), {})
    assert judge(dict(c, text=" "), {}) == ["empty"]
    assert "repetition" in judge(dict(c, text="ಹೌದು " * 12), {})
    assert "stock_phrase" in judge(dict(c, text="thanks for watching", lang="en"), {})
    assert "many_unsure_words" in judge(dict(c, words=[["x", 0.5]] * 3), kn, True)
    print("textjudge selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default="out")
    ap.add_argument("--transcribe", action="store_true")
    ap.add_argument("--threads", type=int, default=10)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    selftest()
    if not a.selftest:
        if a.transcribe:
            transcribe(Path(a.out), a.threads)
        evaluate(Path(a.out))
