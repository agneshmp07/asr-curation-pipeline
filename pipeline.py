"""Multilingual ASR dataset curation pipeline (see Workflow_ASR_Curation.docx).

0 cleanup -> 1 diarization (+judge loop) -> 2 language ID (+judge loop) -> 3 transcription (maker-checker loop)
-> 4 quality gate (accept / review / reject) -> 5 language buckets -> 6 human review (dashboard)
Judge loop = maker answers, an independent checker answers, a judge rule decides; on disagreement the next round
changes the evidence (more context, other settings, other cut). Capped rounds, then a human.

Run:  python pipeline.py --input <dir of wavs> --out out [--max-minutes 5]
Test: python pipeline.py --selftest
"""
import argparse, hashlib, json, sys, time, unicodedata, warnings
from collections import Counter, defaultdict
from math import gcd
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")
VERSION = "0.6"
SR = 16000

# ---- thresholds (tune on a human-reviewed sample; see README) ----
MAX_UTT_S, MIN_UTT_S, MERGE_GAP_S, DIAR_WIN_S = 15.0, 0.5, 0.6, 3.0
DIAR_DIST = 0.65          # cosine distance for speaker clustering
PURITY_MIN = 0.45         # chunk vs. its speaker centroid; lower = likely overlap / wrong speaker
LID_MIN = 0.5             # final language confidence below this -> human review
MIN_SPK_S = 3.0           # speaker clusters with less speech than this are folded into the nearest speaker
DIAR_ROUNDS, LID_ROUNDS, ASR_ROUNDS = 5, 5, 3   # judge-loop caps (cost); transcription can go to 5 with --asr-rounds
# --mode fast (mentor's design, measured in textjudge.py): no judge loops; transcribe once; the second model only
# checks clips that would otherwise be accepted; everything flagged goes to a human
UNSURE_MAX = 0.3          # fast mode: share of words the model itself is unsure of -> review
DIAR_MARGIN = 0.05        # a segment changes speaker only if another speaker matches it clearly better
DIAR_MERGE_SIM = 0.80     # two speaker profiles this similar are the same person
CUT_SEARCH_S = 0.6        # a cut inside continuous speech moves to the quietest 20 ms within this distance
WORD_UNSURE = 0.8          # MMS word confidence below this: the dashboard asks the reviewer for the word
                           # (CTC is overconfident: on Kannada, 0.8 is about the weakest 10% of words)
CONTEXT_MIN_S = 4.0        # a speaker with less audio than this gives no usable language context
PROBE_ALL = ["kn", "hi", "bn", "ta", "gu", "te", "ml", "mr", "pa", "en"]  # tried when a lone clip's language is unclear
EDGE_PAD_S = 0.2          # extra audio at each edge in transcription round 2
SHORT_S = 1.5             # clips shorter than this take their speaker's language (too short to judge alone)
CODEMIX_EN = 0.2          # English share of LID probability that marks an Indic segment as code-mixed
CER_OK, SNR_OK = 0.25, 8.0
CONF_OK = {"whisper": -0.8, "mms": -0.15}   # mean log-prob per token / per CTC frame
CPS_SOFT, CPS_HARD_MAX, CPS_HARD_MIN = (3, 25), 35, 0.8

WHISPER_MODEL, MMS_MODEL = "small", "facebook/mms-1b-all"
MMS_CODE = {"en": "eng", "hi": "hin", "bn": "ben", "gu": "guj", "pa": "pan", "kn": "kan", "ta": "tam",
            "te": "tel", "ml": "mal", "mr": "mar", "or": "ory", "as": "asm", "ne": "npi", "ur": "urd-script_arabic"}
WHISPER_CHECKS = {"en", "hi"}  # languages where whisper-small is good enough to act as a cross-check
SCRIPT = {  # language -> unicode block of its native script
    "hi": (0x900, 0x97F), "mr": (0x900, 0x97F), "ne": (0x900, 0x97F), "sa": (0x900, 0x97F),
    "bn": (0x980, 0x9FF), "as": (0x980, 0x9FF), "pa": (0xA00, 0xA7F), "gu": (0xA80, 0xAFF),
    "or": (0xB00, 0xB7F), "ta": (0xB80, 0xBFF), "te": (0xC00, 0xC7F), "kn": (0xC80, 0xCFF),
    "ml": (0xD00, 0xD7F), "ur": (0x600, 0x6FF),
}
HALLU = ["thank you for watching", "thanks for watching", "subscribe", "like and share", "amara.org",
         "subtitles by", "please like", "देखने के लिए धन्यवाद", "सब्सक्राइब", "ご視聴", "字幕"]


# ---------------- text utilities ----------------
def norm(t):
    """Comparison form: NFKC, lowercase, any-script digits -> 0-9, punctuation/symbols -> space."""
    # shortcut: no number-word <-> digit conversion ("two" vs "2"); add proper ITN for production
    t = unicodedata.normalize("NFKC", t).lower()
    t = "".join(str(unicodedata.digit(c, c)) if c.isdigit() else
                " " if unicodedata.category(c)[0] in "PS" else c for c in t)
    return " ".join(t.split())


def cer(ref, hyp):
    a, b = ref.replace(" ", ""), hyp.replace(" ", "")
    if not a:
        return 0.0 if not b else 1.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] / len(a)


def latin_share(t):
    letters = [c for c in t if c.isalpha()]
    return sum(c.isascii() for c in letters) / len(letters) if letters else 0.0


def script_ok(text, lang, mixed):
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    if lang == "en":
        ok = lambda c: c.isascii()
    elif lang in SCRIPT:
        lo, hi = SCRIPT[lang]
        ok = lambda c: lo <= ord(c) <= hi or (mixed and c.isascii())
    else:
        return True  # no script rule for this language
    return sum(map(ok, letters)) / len(letters) >= 0.8


def ctc_words(ids, probs, id2tok, pad, sep):
    """Greedy CTC frames -> [[word, confidence, first_frame, last_frame]];
    confidence = mean of the best frame probability of each letter."""
    words, chars, ps, fr, prev = [], [], [], [], None
    def flush():
        if chars:
            words.append(["".join(chars), round(sum(ps) / len(ps), 3), fr[0], fr[-1]])
        chars.clear(); ps.clear(); fr.clear()
    for f, (i, p) in enumerate(zip(ids, probs)):
        if i == prev and i not in (pad, sep) and ps:
            ps[-1] = max(ps[-1], p)  # same letter held over several frames
            fr.append(f)
        elif i != prev:
            if i == sep:
                flush()
            elif i != pad:
                chars.append(id2tok(i)); ps.append(p); fr.append(f)
        prev = i
    flush()
    return words


def starts_mid_word(t):
    """Indic text that begins with a vowel sign or virama began half-way through a syllable."""
    t = (t or "").lstrip()
    return bool(t) and unicodedata.category(t[0]) in ("Mn", "Mc")


def repetitive(t):
    toks = t.split()
    return len(toks) >= 8 and len(set(toks)) / len(toks) < 0.3


def combine_lid(*dists):
    """Average several language-probability dicts (each voter may only know some languages)."""
    out = Counter()
    for d in dists:
        for l, p in d.items():
            out[l] += p / len(dists)
    return out


def selftest_pad():
    a, b, c = dict(s=0, e=SR, ch=0), dict(s=SR, e=2 * SR, ch=0), dict(s=3 * SR, e=4 * SR, ch=0)
    neighbours([c, a, b])
    p = int(EDGE_PAD_S * SR)
    assert pad_bounds(a) == (0, SR)           # touches b: no padding into b; file start at 0
    assert pad_bounds(b) == (SR, 2 * SR + p)  # pads only into the 1 s pause before c
    assert pad_bounds(c) == (3 * SR - p, 4 * SR + p)


def selftest_corrections():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        Path(d, "corrections.json").write_text(json.dumps({"a": {"language": "ta"}, "b": {"language": "kn"},
                                                           "c": {"transcript": "x"}}), encoding="utf-8")
        mk = lambda i, rs: dict(id=i, start_s=0, end_s=1, transcript="t", language="ta", base_language="ta",
                                status="review", reasons=rs)
        a, b, c = mk("a", ["code_mixed_needs_script_policy"]), mk("b", ["uncertain_language"]), mk("c", ["noisy"])
        e = mk("e", ["uncertain_language", "low_asr_confidence"])
        Path(d, "spot_marks.json").write_text(json.dumps({"c": "no", "f": "yes", "g": "no"}), encoding="utf-8")
        f, g = mk("f", ["low_asr_confidence"]), dict(mk("g", []), status="accept")
        apply_corrections([a, b, c, e, f, g], Path(d))
        assert f["status"] == "accept" and f["reasons"] == [] and f["human_checked"]
        assert g["status"] == "review" and g["reasons"] == ["reviewer_says_wrong"]
        assert a["status"] == "accept"                                            # only doubt was the language
        assert b["status"] == "review" and b["reasons"] == ["needs_retranscription"]
        assert c["status"] == "accept" and c["transcript"] == "x"  # the typed fix wins over the ✕
        assert e["status"] == "review" and not e["human_corrected"]


def selftest_v05():
    # CTC: ids 0=pad 1=sep, letters a=2 b=3 ; "aa_b|_b" -> ["ab", "b"]
    w = ctc_words([2, 2, 0, 3, 1, 0, 3], [.9, .95, .5, .7, .9, .5, .4], {2: "a", 3: "b"}.get, 0, 1)
    assert [x[0] for x in w] == ["ab", "b"] and w[0][1] == round((.95 + .7) / 2, 3) and w[1][1] == .4
    assert w[0][2:] == [0, 3] and w[1][2:] == [6, 6]  # frames each word spans
    assert starts_mid_word("ಾಚಿಕ್ಕದರಿಂದ ನವು") and starts_mid_word(" ುಇದಕ್ಕೆ") and not starts_mid_word("ಅನುಭವ ಬೇರೆ")
    assert not starts_mid_word("") and not starts_mid_word("hello")
    # snap_cuts: a cut inside speech moves to the silent gap nearby
    x = np.ones(3 * SR, np.float32); x[int(1.3 * SR): int(1.4 * SR)] = 0
    us = [dict(s=0, e=SR, ch=-1), dict(s=SR, e=3 * SR, ch=-1)]
    snap_cuts(us, lambda c: x)
    assert 1.3 * SR <= us[0]["e"] == us[1]["s"] <= 1.4 * SR
    us = [dict(s=0, e=SR, ch=-1), dict(s=2 * SR, e=3 * SR, ch=-1)]
    assert snap_cuts(us, lambda c: x) == [] and us[0]["e"] == SR  # a real pause: untouched
    # word spans are relative to the search window (starts 0.1 s in): the word gap wins over the energy dip
    us = [dict(s=0, e=SR, ch=-1), dict(s=SR, e=3 * SR, ch=-1)]
    snap_cuts(us, lambda c: x, lambda a, u: [(0, int(.8 * SR)), (int(1.0 * SR), int(2 * SR))])
    assert us[0]["e"] == us[1]["s"] == SR // 10 + int(.9 * SR)


def selftest():
    selftest_v05()
    selftest_corrections()
    selftest_pad()
    assert norm("Hello, WORLD!!  ₹२५०") == "hello world 250"
    assert norm("नमस्ते।") == "नमस्ते"  # matras survive, danda removed
    assert cer("abc", "abc") == 0 and abs(cer("abcd", "abxd") - 0.25) < 1e-9 and cer("", "") == 0
    assert script_ok("નમસ્તે મિત્ર", "gu", False) and not script_ok("नमस्ते दोस्त", "gu", False)
    assert script_ok("मेरा account balance", "hi", True) and not script_ok("hello there", "hi", False)
    assert 0.3 < latin_share("मेरा account") < 0.8
    assert repetitive("ok ok ok ok ok ok ok ok ok") and not repetitive("this is a normal sentence with words")
    assert combine_lid({"gu": 0.2, "pa": 0.8}, {"gu": 0.9, "pa": 0.1}).most_common(1)[0][0] == "gu"
    # diarization judge: one mislabelled segment is moved back, a 1 s fake speaker is folded in
    rng = np.random.default_rng(0)
    A, B = np.array([1.0, 0, 0]), np.array([0, 1.0, 0])
    E = np.stack([A + rng.normal(0, .05, 3) for _ in range(4)] + [B + rng.normal(0, .05, 3) for _ in range(4)])
    E /= np.linalg.norm(E, axis=1, keepdims=True)
    lab, match, rnd = diar_judge(E, np.array([3.0] * 7 + [1.0]), [0, 0, 0, 1, 1, 1, 1, 2])
    assert list(lab) == [0, 0, 0, 0, 1, 1, 1, 1] and rnd >= 2 and match.min() > 0.9
    # longest pause is found inside the silent middle part
    tone = np.sin(np.arange(SR) / 3).astype("float32")
    cut = longest_pause(np.concatenate([tone, np.zeros(SR // 2, "float32"), tone]))
    assert SR <= cut <= SR + SR // 2
    j = join([dict(model="mms", text="ab", logprob=-0.1, no_speech=0, comp=0), dict(model="mms", text="cd", logprob=-0.3, no_speech=0, comp=0)])
    assert j["text"] == "ab cd" and abs(j["logprob"] + 0.2) < 1e-9 and join([None]) is None
    h, so, c, cps, na = judge_text(dict(model="mms", text="ಹೌದು ಸರಿ", logprob=-0.05, no_speech=0, comp=1), None, "kn", False, 1.0)
    assert not h and not so and c is None
    print("selftest ok")


# ---------------- audio utilities ----------------
def load(path):
    import soundfile as sf
    from scipy.signal import resample_poly
    x, sr = sf.read(str(path), dtype="float32", always_2d=True)  # handles 24-bit / extensible WAV
    if sr != SR:
        g = gcd(sr, SR)
        x = resample_poly(x, SR // g, sr // g, axis=0).astype("float32")
    return x, sr


def channel_mode(x):
    if x.shape[1] == 1 or np.allclose(x[:, 0], x[:, 1]):
        return "mono"
    c = np.corrcoef(x[::10, 0], x[::10, 1])[0, 1]
    return "mono" if c > 0.8 else "split"  # uncorrelated channels = agent / customer on separate tracks


def snr_db(seg):
    f = seg[: len(seg) // 320 * 320].reshape(-1, 320)
    e = (f ** 2).mean(1) + 1e-10
    return float(10 * np.log10(np.percentile(e, 90) / np.percentile(e, 10))) if len(e) > 3 else 0.0


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ---------------- models ----------------
class Models:
    def __init__(self, threads):
        import torch
        from faster_whisper import WhisperModel
        from silero_vad import load_silero_vad
        from speechbrain.inference.classifiers import EncoderClassifier as LangID
        from speechbrain.inference.speaker import EncoderClassifier
        from speechbrain.utils.fetching import LocalStrategy
        from transformers import AutoProcessor, Wav2Vec2ForCTC
        torch.set_num_threads(threads)
        self.torch = torch
        self.vad = load_silero_vad(onnx=True)
        self.spk = EncoderClassifier.from_hparams("speechbrain/spkrec-ecapa-voxceleb", savedir="models/ecapa",
                                                  local_strategy=LocalStrategy.COPY)
        self.lid = LangID.from_hparams("speechbrain/lang-id-voxlingua107-ecapa", savedir="models/voxlingua",
                                       local_strategy=LocalStrategy.COPY)
        self.lid_codes = [l.split(":")[0] for l in self.lid.hparams.label_encoder.decode_ndim(list(range(107)))]
        self.wh = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8", cpu_threads=threads)
        self.mms_proc = AutoProcessor.from_pretrained(MMS_MODEL)
        m = Wav2Vec2ForCTC.from_pretrained(MMS_MODEL).eval()
        # int8 everything except the per-language adapter + head, which are swapped per language
        q = {n: torch.ao.quantization.default_dynamic_qconfig for n, mod in m.named_modules()
             if isinstance(mod, torch.nn.Linear) and "adapter" not in n and "lm_head" not in n}
        self.mms = torch.ao.quantization.quantize_dynamic(m, q)
        self.mms_lang, self.adapters = None, {}
        self.calls, self.secs = Counter(), Counter()  # ASR runs and seconds per model, for the speed report

    def speech(self, wav):
        from silero_vad import get_speech_timestamps
        ts = get_speech_timestamps(self.torch.from_numpy(wav), self.vad, sampling_rate=SR,
                                   min_silence_duration_ms=300, min_speech_duration_ms=250, speech_pad_ms=100)
        return [(t["start"], t["end"]) for t in ts]

    def embed(self, seg):
        with self.torch.no_grad():
            e = self.spk.encode_batch(self.torch.from_numpy(seg)[None]).squeeze().numpy()
        return e / (np.linalg.norm(e) + 1e-9)

    def whisper_lid(self, audio):
        return dict(self.wh.detect_language(audio[: 30 * SR])[2][:5])

    def voxlingua(self, audio):
        with self.torch.no_grad():
            lp = self.lid.classify_batch(self.torch.from_numpy(audio)[None])[0][0]
        vp = lp.softmax(-1).numpy()
        top = np.argsort(vp)[::-1][:5]
        return {self.lid_codes[i]: float(vp[i]) for i in top}

    def whisper(self, audio, lang):
        t0 = time.time()
        try:
            return self._whisper(audio, lang)
        finally:
            self.calls["whisper"] += 1; self.secs["whisper"] += time.time() - t0

    def mms_asr(self, audio, lang):
        t0 = time.time()
        try:
            return self._mms_asr(audio, lang)
        finally:
            self.calls["mms"] += 1; self.secs["mms"] += time.time() - t0

    def _whisper(self, audio, lang):
        from faster_whisper.tokenizer import _LANGUAGE_CODES
        segs, _ = self.wh.transcribe(audio, language=lang if lang in _LANGUAGE_CODES else None, beam_size=5, temperature=0.0, without_timestamps=True,
                                     condition_on_previous_text=False, vad_filter=False)
        segs = list(segs)
        w = [max(len(s.text), 1) for s in segs]
        return dict(model="whisper", text=" ".join(s.text.strip() for s in segs).strip(),
                    logprob=float(np.average([s.avg_logprob for s in segs], weights=w)) if segs else -10.0,
                    no_speech=float(max((s.no_speech_prob for s in segs), default=1.0)),
                    comp=float(max((s.compression_ratio for s in segs), default=0.0)))

    def _mms_asr(self, audio, lang):
        from huggingface_hub import hf_hub_download
        from safetensors.torch import load_file
        code = MMS_CODE[lang]
        if code != self.mms_lang:  # manual adapter swap: transformers' load_adapter can't load into int8 layers
            if code not in self.adapters:  # keep adapters in memory: the judge loops switch languages often
                self.adapters[code] = load_file(hf_hub_download(MMS_MODEL, f"adapter.{code}.safetensors"))
            sd = self.adapters[code]
            w = sd["lm_head.weight"]
            if self.mms.lm_head.weight.shape != w.shape:
                self.mms.lm_head = self.torch.nn.Linear(w.shape[1], w.shape[0])
            for k, v in sd.items():
                mod, p = k.rsplit(".", 1)
                getattr(self.mms.get_submodule(mod), p).data.copy_(v)
            self.mms_proc.tokenizer.set_target_lang(code)
            self.mms_lang = code
        with self.torch.no_grad():
            lp = self.mms(**self.mms_proc(audio, sampling_rate=SR, return_tensors="pt")).logits[0].log_softmax(-1)
        best = lp.max(-1)
        tok = self.mms_proc.tokenizer
        keep = best.indices != tok.pad_token_id
        ws = ctc_words(best.indices.tolist(), best.values.exp().tolist(), tok.convert_ids_to_tokens,
                       tok.pad_token_id, tok.convert_tokens_to_ids(tok.word_delimiter_token))
        spf = len(audio) / max(len(best.indices), 1)  # samples per CTC frame (~320 = 20 ms)
        return dict(model="mms", text=self.mms_proc.decode(best.indices).strip(),
                    logprob=float(best.values[keep].mean()) if keep.any() else -10.0, no_speech=0.0, comp=0.0,
                    words=[[w, p] for w, p, _, _ in ws], spans=[(int(f0 * spf), int((f1 + 1) * spf)) for *_, f0, f1 in ws])


# ---------------- judge-loop helpers ----------------
def profiles(E, d, lab, ks):
    P = np.stack([np.average(E[lab == k], axis=0, weights=d[lab == k]) for k in ks])
    return P / (np.linalg.norm(P, axis=1, keepdims=True) + 1e-9)


def diar_judge(E, d, lab, max_rounds=DIAR_ROUNDS):
    """Stage 1 judge loop. Maker = clustering labels. Checker = each 3 s segment's voice print against every speaker
    profile. Judge = own speaker must be the best match unless another beats it by DIAR_MARGIN.
    Each round: move mismatched segments -> merge near-identical speakers -> fold tiny speakers. Stop when nothing changes."""
    lab = np.asarray(lab).copy()
    for rnd in range(1, max_rounds + 1):
        ks = sorted(set(lab.tolist()))
        idx = {k: i for i, k in enumerate(ks)}
        P = profiles(E, d, lab, ks)
        S = E @ P.T
        own = S[np.arange(len(lab)), [idx[k] for k in lab]]
        new = np.where(S.max(1) - own > DIAR_MARGIN, np.array(ks)[S.argmax(1)], lab)
        for i, a in enumerate(ks):
            for b in ks[i + 1:]:
                if P[idx[a]] @ P[idx[b]] > DIAR_MERGE_SIM:
                    new[new == b] = a
        tot = Counter()
        for k, dd in zip(new.tolist(), d):
            tot[k] += dd
        big = [k for k in tot if tot[k] >= MIN_SPK_S] or [max(tot, key=tot.get)]
        for i in np.where(~np.isin(new, big))[0]:
            new[i] = max(big, key=lambda k: S[i, idx[k]])
        if (new == lab).all():
            break
        lab = new
    ks = sorted(set(lab.tolist()))
    P = profiles(E, d, lab, ks)
    match = (E * P[[ks.index(k) for k in lab]]).sum(1)
    return np.unique(lab, return_inverse=True)[1], match, rnd


def top(d):
    return max(d.items(), key=lambda t: t[1])[0]


def can_asr(lang):
    return lang == "en" or lang in MMS_CODE


def maker_asr(M, audio, lang):
    return M.whisper(audio, lang) if lang == "en" or lang not in MMS_CODE else M.mms_asr(audio, lang)


def checker_asr(M, audio, lang, maker_model):
    if maker_model == "whisper":
        return M.mms_asr(audio, "en") if lang == "en" else None
    return M.whisper(audio, lang) if lang in WHISPER_CHECKS else None


def join(rs):
    """Combine ASR results of consecutive pieces into one."""
    if not rs or any(r is None for r in rs):
        return None
    w = [max(len(r["text"]), 1) for r in rs]
    return dict(model=rs[0]["model"], text=" ".join(r["text"] for r in rs).strip(),
                logprob=float(np.average([r["logprob"] for r in rs], weights=w)),
                no_speech=min(r["no_speech"] for r in rs), comp=max(r["comp"] for r in rs),
                words=sum((r["words"] for r in rs), []) if all(r.get("words") is not None for r in rs) else None)


def longest_pause(audio):
    """Sample index of the quietest 200 ms in the middle half of the clip."""
    f = audio[: len(audio) // 320 * 320].reshape(-1, 320)
    e = np.convolve((f ** 2).mean(1), np.ones(10) / 10, mode="same")
    lo, hi = len(e) // 4, 3 * len(e) // 4
    return int((lo + np.argmin(e[lo:hi])) * 320)


def judge_text(a, b, lang, mixed, dur):
    """Stage 3 judge: hard = never trainable, soft = maker and checker do not agree well enough."""
    na = norm(a["text"])
    c = cer(na, norm(b["text"])) if b else None
    cps = len(na.replace(" ", "")) / max(dur, 1e-3)
    hard = []
    if not na: hard.append("empty")
    if any(norm(h) in na for h in HALLU): hard.append("hallucination_phrase")
    if a["comp"] > 2.4 or repetitive(na): hard.append("repetition")
    if cps > CPS_HARD_MAX: hard.append("too_many_chars_for_duration")
    if dur > 2 and cps < CPS_HARD_MIN: hard.append("too_few_chars_for_duration")
    if a["no_speech"] > 0.8 and a["logprob"] < -1: hard.append("no_speech")
    soft = []
    if c is not None and c > CER_OK and not mixed: soft.append("models_disagree")
    if a["logprob"] < CONF_OK[a["model"]]: soft.append("low_asr_confidence")
    if na and not script_ok(a["text"], lang, mixed): soft.append("wrong_script")
    return hard, soft, c, cps, na


# ---------------- stage 1: segmentation ----------------
def windows(regions):
    out, win = [], int(DIAR_WIN_S * SR)
    for s, e in regions:
        n = max(1, round((e - s) / win))
        step = (e - s) / n
        out += [(int(s + i * step), int(s + (i + 1) * step)) for i in range(n)]
    return out


def merge(chunks):
    """Consecutive chunks of the same speaker -> utterances of at most MAX_UTT_S."""
    utts = []
    for s, e, spk, pur, ch in sorted(chunks):
        u = utts[-1] if utts else None
        if u and u["spk"] == spk and u["ch"] == ch and s - u["e"] <= MERGE_GAP_S * SR and e - u["s"] <= MAX_UTT_S * SR:
            u["e"] = e
            u["pur"].append(pur)
        else:
            utts.append(dict(s=s, e=e, spk=spk, ch=ch, pur=[pur]))
    return [u for u in utts if u["e"] - u["s"] >= MIN_UTT_S * SR]


def snap_cuts(utts, sig, spans_fn=None):
    """A cut inside continuous speech (15 s limit, speaker change) lands on a fixed 3 s grid, often mid-word.
    Move it into the gap between two words: spans_fn(audio, utt) gives word spans from the speech model.
    Fallback: the quietest 100 ms (a plain 20 ms minimum hits the silent closure inside words like 'ಟ')."""
    hop, r = SR // 50, int(CUT_SEARCH_S * SR)
    moved = []
    for ch in {u["ch"] for u in utts}:
        us = sorted((u for u in utts if u["ch"] == ch), key=lambda u: u["s"])
        for a, b in zip(us, us[1:]):
            if b["s"] - a["e"] > hop:
                continue  # a real pause already separates them
            lo, hi = max(a["s"] + 5 * hop, b["s"] - 2 * r), min(b["e"] - 5 * hop, b["s"] + 2 * r)
            if hi - lo < 10 * hop:
                continue
            seg, cut = sig(ch)[lo:hi], None
            if spans_fn:
                sp = spans_fn(seg, b)
                gaps = [((e1 + s2) // 2, s2 - e1) for (_, e1), (s2, _) in zip(sp, sp[1:]) if s2 > e1]
                near = [g for g in gaps if abs(lo + g[0] - b["s"]) <= r]
                if near:  # the widest word gap near the old cut
                    cut = lo + max(near, key=lambda g: g[1])[0]
            if cut is None:
                n = len(seg) // hop
                e = np.convolve((seg[: n * hop].reshape(n, hop) ** 2).mean(1), np.ones(5) / 5, "same")
                cut = lo + int(e.argmin()) * hop + hop // 2
            if cut != b["s"]:
                a["e"] = b["s"] = cut
                moved += [a, b]
    return moved


def segment(M, x, mode, diar_rounds=DIAR_ROUNDS):
    from sklearn.cluster import AgglomerativeClustering
    if mode == "split":  # one speaker per channel; overlap = the other channel talking at the same time
        regs = [M.speech(np.ascontiguousarray(x[:, c])) for c in (0, 1)]
        mask = [np.zeros(len(x) // 160 + 1, bool) for _ in (0, 1)]
        for c in (0, 1):
            for s, e in regs[c]:
                mask[c][s // 160: e // 160] = True
        utts = merge([(s, e, c, 1.0, c) for c in (0, 1) for s, e in windows(regs[c])])
        for u in utts:  # stereo: the channel is the speaker, no diarization loop needed
            u["overlap"] = float(mask[1 - u["ch"]][u["s"] // 160: u["e"] // 160].mean())
            u["diar_rounds"] = 0
        return utts
    wav = x.mean(1)
    ch = windows(M.speech(wav))
    if not ch:
        return []
    E = np.stack([M.embed(wav[s:e]) for s, e in ch])
    lab = np.zeros(1, int) if len(ch) == 1 else AgglomerativeClustering(
        n_clusters=None, metric="cosine", linkage="average", distance_threshold=DIAR_DIST).fit_predict(E)
    d = np.array([(e - s) / SR for s, e in ch])
    lab, match, rounds = diar_judge(E, d, lab, diar_rounds)
    utts = merge([(s, e, int(k), float(m), -1) for (s, e), k, m in zip(ch, lab, match)])
    for u in utts:
        u["overlap"], u["diar_rounds"] = None, rounds
    return utts


# ---------------- stage 2: language ID judge loop ----------------
def lid_judge(M, us, max_rounds=LID_ROUNDS):
    """us = one speaker's utterances in time order. Maker = VoxLingua per segment, checker = Whisper on the speaker's
    30 s. Disagreement -> wider context -> ASR probe in the top-2 languages -> code-mix check -> unresolved."""
    lid_w = M.whisper_lid(np.concatenate([u["audio"] for u in us]))
    total = sum(len(u["audio"]) for u in us)
    vox = Counter()
    for u in us:
        for l, p in u["lid_v"].items():
            vox[l] += p * len(u["audio"]) / total
    prior = combine_lid(lid_w, vox)
    context = total >= CONTEXT_MIN_S * SR  # a lone 1 s clip has no speaker to borrow a language from
    for j, u in enumerate(us):
        w = 0.5 * min(len(u["audio"]) / (4 * SR), 1.0)  # a 1 s clip trusts its own vote 12%, a 4 s+ clip 50%
        u["lid"] = Counter({l: w * u["lid_v"].get(l, 0) + (1 - w) * prior.get(l, 0) for l in {*u["lid_v"], *prior}})
        u["lid_w"], u["probe"] = lid_w, {}
        u["lid_raw"], u["lid_raw_p"] = max(u["lid_v"].items(), key=lambda t: t[1])
        lang = u["lid"].most_common(1)[0][0]
        rounds, res, log = 1, "agree", []
        if len(u["audio"]) < SHORT_S * SR and context:
            res = "speaker_prior"
            log.append(f"r1 clip under {SHORT_S} s: language taken from the speaker ({lang})")
        elif not (top(u["lid_v"]) == top(lid_w) and u["lid"][lang] >= LID_MIN and (context or u["lid"][lang] >= 0.8)):
            res = "unresolved"
            log.append(f"r1 segment says {top(u['lid_v'])}, speaker says {top(lid_w)}")
            steps = (["context"] if len(us) > 1 else []) + ["asr_probe", "code_mix"]
            for step in steps[: max_rounds - 1]:
                rounds += 1
                if step == "context":
                    ctx = np.concatenate([v["audio"] for v in us[max(0, j - 1): j + 2]])
                    v2, w2 = M.voxlingua(ctx), M.whisper_lid(ctx)
                    log.append(f"r{rounds} with neighbours: {top(v2)} vs {top(w2)}")
                    if top(v2) == top(w2):
                        lang, res = top(v2), "context"
                        break
                elif step == "asr_probe":
                    cands = [l for l, _ in u["lid"].most_common() if can_asr(l)][:2]
                    if not context:  # no speaker context and unsure: the right language may not even be in the top 5
                        cands += [l for l in PROBE_ALL if l not in cands]
                    if len(cands) < 2:
                        log.append(f"r{rounds} asr probe skipped (one candidate)")
                        continue
                    sc = {}
                    for l in cands:
                        # all-language probe: one model (MMS) for every language, so the scores are comparable
                        a = M.mms_asr(u["audio"], l) if not context else maker_asr(M, u["audio"], l)
                        if a["model"] == ("mms" if l in MMS_CODE and l != "en" else "whisper"):
                            u["probe"][l] = a
                        # ASR confidence alone barely separates close languages (gu vs mr): add the LID evidence
                        sc[l] = (a["logprob"] - CONF_OK[a["model"]] + 0.5 * u["lid"].get(l, 0)
                                 + (0.3 if script_ok(a["text"], l, False) else 0))
                    b1, b2 = sorted(cands, key=sc.get, reverse=True)[:2]
                    log.append(f"r{rounds} asr probe: {b1} {sc[b1]:.2f} vs {b2} {sc[b2]:.2f}")
                    if sc[b1] - sc[b2] > 0.1:
                        lang, res = b1, "asr_probe"
                        break
                else:
                    if lang != "en" and u["lid"].get("en", 0) >= CODEMIX_EN:
                        log.append(f"r{rounds} english share {u['lid']['en']:.2f}: code-mixed")
                        res = "code_mixed"
                        break
                    log.append(f"r{rounds} not code-mixed")
        u.update(lang=lang, lang_p=u["lid"].get(lang, 0.0), has_context=context, lid_rounds=rounds, lid_resolution=res, lid_log=log,
                 lid_cands=[l for l, _ in u["lid"].most_common(3)], smoothed=lang != u["lid_raw"])


# ---------------- stage 3: transcription maker-checker loop ----------------
def pad_bounds(u):
    """Round 2's extra audio, stopped at the neighbouring clips (lo/hi) so no audio ends up in two clips."""
    p = int(EDGE_PAD_S * SR)
    return max(u["s"] - p, u.get("lo", 0)), min(u["e"] + p, u.get("hi", u["e"] + p))


def neighbours(utts):
    for ch in {u["ch"] for u in utts}:
        us = sorted((u for u in utts if u["ch"] == ch), key=lambda u: u["s"])
        for a, b in zip(us, us[1:]):
            a["hi"], b["lo"] = max(a["e"], b["s"]), min(b["s"], a["e"])


def asr_judge(M, u, clip, n_rounds, check=True):
    lang = u["lang"]
    second = (next((l for l in u["lid_cands"] if l != lang and can_asr(l)), None)
              if u["lid_resolution"] != "agree" else None)
    dur0 = (u["e"] - u["s"]) / SR
    pad = pad_bounds(u)
    plan = ["base"] + (["edge_pad"] if pad != (u["s"], u["e"]) else []) + (["alt_language"] if second else []) + (["split_at_pause"] if dur0 > 4 else [])
    tries, log = [], []
    for name in plan[:n_rounds]:
        s, e, lng = u["s"], u["e"], lang
        if name == "edge_pad":
            s, e = pad
        if name == "alt_language":
            lng = second
        audio, s, e = clip(s, e)
        if name == "split_at_pause":
            cut = longest_pause(audio)
            parts = [audio[:cut], audio[cut:]]
            a = join([maker_asr(M, p, lng) for p in parts])
            b = join([checker_asr(M, p, lng, a["model"]) for p in parts])
        else:
            a = (u["probe"].get(lng) if name in ("base", "alt_language") else None) or maker_asr(M, audio, lng)
            b = checker_asr(M, audio, lng, a["model"]) if check else None
        latin = latin_share(b["text"] if b and a["model"] == "mms" else a["text"])
        mixed = lng != "en" and (u["lid_resolution"] == "code_mixed" or u["lid"].get("en", 0) >= CODEMIX_EN
                                 or 0.15 <= latin <= 0.85)
        hard, soft, c, cps, na = judge_text(a, b, lng, mixed, (e - s) / SR)
        tries.append(dict(name=name, s=s, e=e, lang=lng, audio=audio, a=a, b=b, hard=hard, soft=soft, c=c,
                          cps=cps, na=na, mixed=mixed))
        log.append(f"r{len(tries)} {name.replace('_', ' ')}: " + ("agree" if not hard + soft else ", ".join(hard + soft)))
        if not hard + soft:
            break
    # a different language is only adopted if it passed the judge; otherwise keep the best try in the LID language
    agreed = [t for t in tries if not t["hard"] + t["soft"]]
    best = agreed[0] if agreed else min((t for t in tries if t["lang"] == lang),
                                        key=lambda t: (len(t["hard"]), len(t["soft"]), -t["a"]["logprob"]))
    best.update(rounds=len(tries), log=log, agreed=not best["hard"] + best["soft"])
    return best


# ---------------- stages 2-5 per file ----------------
def process_file(M, path, args, seg_dir):
    import soundfile as sf
    x, orig_sr = load(path)
    speech_type = "read" if len(x) < 60 * SR else "conversational"
    if args.max_minutes:
        x = x[: int(args.max_minutes * 60 * SR)]
    mode = channel_mode(x)
    fast = args.mode == "fast"
    tm, t0, c0 = Counter(), time.time(), Counter(M.calls)
    utts = segment(M, x, mode, 1 if fast else DIAR_ROUNDS)
    tm["1_segment_speakers"] = time.time() - t0
    stem = path.stem

    def clip(s, e, ch):
        s, e = max(0, s), min(len(x), e)
        a = x[s:e, ch] if mode == "split" else x[s:e].mean(1)
        return np.ascontiguousarray(a), s, e

    by_spk = defaultdict(list)
    for u in utts:
        u["audio"] = clip(u["s"], u["e"], u["ch"])[0]
        u["lid_v"] = M.voxlingua(u["audio"])
        by_spk[u["spk"]].append(u)
    for us in by_spk.values():
        lid_judge(M, us, 1 if fast else LID_ROUNDS)
    tm["2_language"] = time.time() - t0 - sum(tm.values())
    mono = x.mean(1) if mode != "split" else None
    spans = lambda a, u: M.mms_asr(a, u["lang"] if u["lang"] in MMS_CODE else "hi")["spans"]
    for u in snap_cuts(utts, lambda c: x[:, c] if mode == "split" else mono, spans):
        u["probe"], u["cut_moved"] = {}, True  # probe transcripts were made on the old boundaries

    neighbours(utts)
    tm["3_cut_at_word_gaps"] = time.time() - t0 - sum(tm.values())
    recs = []
    for i, u in sorted(enumerate(utts), key=lambda t: t[1]["lang"]):  # grouped by language: fewer MMS adapter swaps
        t = asr_judge(M, u, lambda s, e, ch=u["ch"]: clip(s, e, ch), 1 if fast else args.asr_rounds, check=not fast)
        a, b, lang, dur = t["a"], t["b"], t["lang"], (t["e"] - t["s"]) / SR
        snr = snr_db(t["audio"])
        purity = float(min(u["pur"]))
        hard, soft = list(t["hard"]), list(t["soft"])
        # stage 4 quality gate: transcript judge + everything else we know about the clip
        if u["lid_resolution"] == "unresolved" or (not u["has_context"] and u["lid_resolution"] != "agree"):
            soft.append("uncertain_language")
        if starts_mid_word(a["text"]): soft.append("starts_mid_word")
        if not can_asr(lang) and lang not in SCRIPT: soft.append("unexpected_language")
        if t["mixed"]: soft.append("code_mixed_needs_script_policy")
        if (u["overlap"] or 0) > 0.3: soft.append("possible_overlap")
        if mode != "split" and purity < PURITY_MIN: soft.append("speaker_uncertain")
        if snr < SNR_OK: soft.append("noisy")
        if not CPS_SOFT[0] <= t["cps"] <= CPS_SOFT[1]: soft.append("odd_speaking_rate")
        if fast:  # text-judge check from textjudge.py; the checker model only for clips about to be accepted
            ws = a.get("words") or []
            if ws and sum(p < WORD_UNSURE for _, p in ws) / len(ws) > UNSURE_MAX: soft.append("many_unsure_words")
            if not hard and not soft:
                b = checker_asr(M, t["audio"], lang, a["model"])
                if b:
                    t["c"] = cer(t["na"], norm(b["text"]))
                    if t["c"] > CER_OK and not t["mixed"]: soft.append("models_disagree")
        if hard: status = "reject"
        elif not soft: status = "accept"
        # very low confidence means noise only if the language is trusted; otherwise it may be the wrong language
        elif (a["logprob"] < 3 * CONF_OK[a["model"]] and (t["c"] is None or t["c"] > 0.6)
              and "uncertain_language" not in soft): status = "reject"
        else: status = "review"

        rid = f"{stem}_{i:04d}"
        sf.write(seg_dir / f"{rid}.wav", t["audio"], SR, subtype="PCM_16")
        recs.append(dict(
            id=rid, audio_path=f"segments/{rid}.wav", source_file=path.name, source_sha1=args.sha[path.name],
            speech_type=speech_type, start_s=round(t["s"] / SR, 2), end_s=round(t["e"] / SR, 2), duration_s=round(dur, 2),
            sample_rate=SR, orig_sample_rate=orig_sr, orig_channels=x.shape[1], channel_mode=mode,
            channel=u["ch"] if mode == "split" else None,
            speaker_id=f"{stem}_{'ch' if mode == 'split' else 'spk'}{u['spk']}", speaker_purity=round(purity, 3),
            overlap_ratio=None if u["overlap"] is None else round(u["overlap"], 3), est_snr_db=round(snr, 1),
            language=f"{lang}-en" if t["mixed"] else lang, base_language=lang, language_conf=round(u["lang_p"], 3),
            lid_raw=u["lid_raw"], lid_raw_conf=round(u["lid_raw_p"], 3), lid_smoothed=u["smoothed"],
            lid_whisper_speaker=u["lid_w"], lid_voxlingua=u["lid_v"], code_mixed=t["mixed"],
            transcript=a["text"], transcript_norm=t["na"], asr_model=a["model"], words=a.get("words"),
            unsure_words=sum(p < WORD_UNSURE or starts_mid_word(w) for w, p in a.get("words") or []),
            checker_transcript=b["text"] if b else None, checker_model=b["model"] if b else None,
            cer_between_models=None if t["c"] is None else round(t["c"], 3), asr_confidence=round(a["logprob"], 3),
            no_speech_prob=round(a["no_speech"], 3), compression_ratio=round(a["comp"], 2),
            chars_per_sec=round(t["cps"], 1),
            diar_rounds=u["diar_rounds"], lid_rounds=u["lid_rounds"], lid_resolution=u["lid_resolution"],
            lid_log=u["lid_log"], asr_rounds=t["rounds"], asr_fix=t["name"], asr_agreed=t["agreed"], asr_log=t["log"],
            language_switched_by_asr=lang != u["lang"],
            status=status, reasons=hard + soft, pipeline_version=VERSION, pipeline_mode=args.mode,
        ))
    tm["4_transcribe_and_judge"] = time.time() - t0 - sum(tm.values())
    timing = dict(audio_s=round(len(x) / SR, 1), stages={k: round(v, 1) for k, v in sorted(tm.items())},
                  total_s=round(time.time() - t0, 1), asr_runs=dict(Counter(M.calls) - c0), mode=args.mode, threads=args.threads)
    return sorted(recs, key=lambda r: r["id"]), timing


# ---------------- stage 5: language buckets ----------------
def make_buckets(df, out):
    import os, shutil
    df["bucket"] = [l if l.split("-")[0] in MMS_CODE else "unknown" for l in df.language]
    # split by speaker, never by clip, so a voice is never in both train and test
    df["split"] = [{0: "test", 1: "dev"}.get(int(hashlib.md5(s.encode()).hexdigest(), 16) % 10, "train")
                   for s in df.speaker_id]
    root = out / "buckets"
    shutil.rmtree(root, ignore_errors=True)
    for (bk, st), g in df[df.status != "reject"].groupby(["bucket", "status"]):
        d = root / bk / ("accepted" if st == "accept" else "review")
        d.mkdir(parents=True, exist_ok=True)
        for p in g.audio_path:
            src, dst = out / p, d / Path(p).name
            try:
                os.link(src, dst)  # hard link: no extra disk space
            except OSError:
                shutil.copy2(src, dst)
        g.assign(audio_path=[f"{Path(p).name}" for p in g.audio_path]).to_csv(
            d / "manifest.csv", index=False, encoding="utf-8-sig")
    rows = []
    for bk, g in df[df.status != "reject"].groupby("bucket"):
        acc = g[g.status == "accept"]
        rows.append(dict(bucket=bk, accepted_clips=len(acc), accepted_min=round(acc.duration_s.sum() / 60, 1),
                         review_clips=int((g.status == "review").sum()),
                         review_min=round(g[g.status == "review"].duration_s.sum() / 60, 1),
                         speakers=g.speaker_id.nunique(),
                         conversational_share=round((g.speech_type == "conversational").mean(), 2),
                         **{f"{s}_min": round(acc[acc.split == s].duration_s.sum() / 60, 1) for s in ("train", "dev", "test")}))
    import pandas as pd
    summary = pd.DataFrame(rows).sort_values("accepted_min", ascending=False)
    summary.to_csv(root / "summary.csv", index=False)
    return summary


# ---------------- reports ----------------
LANG_REASONS = {"uncertain_language", "unexpected_language", "code_mixed_needs_script_policy"}


def apply_corrections(recs, out):
    """Reviewer fixes from the dashboard (out/corrections.json) override the model: they are ground truth."""
    p = out / "corrections.json"
    fixes = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    stale = 0
    for r in recs:
        r["model_status"] = r["status"]  # before any human input: what the spot-check measures
    for r in recs:
        f = fixes.get(r["id"])
        # clip ids can point at different audio after a re-run with new cuts: apply a fix only to the clip it was made on
        if f and "at" in f and (abs(f["at"][0] - r["start_s"]) > 0.3 or abs(f["at"][1] - r["end_s"]) > 0.3):
            f, stale = None, stale + 1
        r["human_corrected"] = bool(f)
        if f:
            r["model_transcript"], r["model_language"] = r["transcript"], r["language"]
            r["transcript"] = f.get("transcript", r["transcript"]).strip()
            r["language"] = f.get("language") or r["language"]
            r["base_language"] = r["language"].split("-")[0]
            if f.get("reject"):
                r["status"], r["reasons"] = "reject", ["reviewer_rejected"]
            elif "transcript" in f:  # reviewer typed / confirmed the text: ground truth
                r["status"], r["reasons"] = "accept", []
            else:  # language only: clears the language doubts, not the transcript's
                r["reasons"] = [x for x in r["reasons"] if x not in LANG_REASONS]
                if r["base_language"] != r["model_language"].split("-")[0]:
                    r["reasons"].append("needs_retranscription")  # text was written in the wrong language
                r["status"] = "accept" if not r["reasons"] else "reject" if r["status"] == "reject" else "review"
    # spot-check marks: ✓ = the reviewer heard the text and it is right -> accept; ✕ = it is wrong -> a human must fix it
    mp = out / "spot_marks.json"
    marks = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
    for r in recs:
        m = None if r["human_corrected"] else marks.get(r["id"])  # a typed fix beats a mark
        r["human_checked"] = m in ("yes", "no")
        if m == "yes":
            r["status"], r["reasons"] = "accept", []
        elif m == "no":
            r["reasons"] = [*r["reasons"], "reviewer_says_wrong"]
            r["status"] = "reject" if r["status"] == "reject" else "review"
    if stale:
        print(f"note: {stale} correction(s) skipped – their clip has different boundaries now; re-check those clips")
    return len(fixes) - stale


def speed_lines(out, n_clips):
    """From out/timing/*.json (written when a file is processed; cached files keep theirs)."""
    ts = [json.loads(p.read_text()) for p in (out / "timing").glob("*.json")] if (out / "timing").exists() else []
    if not ts:
        return ["- Speed: not measured (made before v0.6)"]
    audio, total = sum(t["audio_s"] for t in ts), sum(t["total_s"] for t in ts)
    st, runs = Counter(), Counter()
    for t in ts:
        st.update(t["stages"]); runs.update(t["asr_runs"])
    L = [f"- Speed ({len(ts)} files timed, mode {ts[0]['mode']}, {ts[0]['threads']} CPU threads): "
         f"{total / 60:.1f} min for {audio / 60:.1f} min of audio = **{total / audio:.2f}× real time** "
         f"({audio / total:.2f} h of audio per hour); ASR runs {sum(runs.values())} "
         f"({sum(runs.values()) / max(n_clips, 1):.1f} per clip: {dict(runs)})",
         "- Time by stage: " + ", ".join(f"{k[2:].replace('_', ' ')} {v / total:.0%}" for k, v in sorted(st.items()))]
    return L


def report(recs, out, n_files, in_hours, proc_hours, runtime):
    import pandas as pd
    n_fix = apply_corrections(recs, out)
    df = pd.DataFrame(recs)
    buckets = make_buckets(df, out)
    df.to_csv(out / "manifest.csv", index=False, encoding="utf-8-sig")
    df.to_json(out / "manifest.jsonl", orient="records", lines=True, force_ascii=False)
    hrs = df.groupby("base_language").duration_s.sum()
    share = (hrs / hrs.sum()).to_dict()
    rv = df[df.status == "review"].copy()
    # cheapest wins first: rare languages and near-misses (only one failed check)
    rv["review_priority"] = [round((1 - share[l]) + (len(r) == 1), 3) for l, r in zip(rv.base_language, rv.reasons)]
    rv.sort_values("review_priority", ascending=False).to_csv(out / "review_queue.csv", index=False, encoding="utf-8-sig")
    acc = df[df.status == "accept"]
    spot = acc.sample(min(30, len(acc)), random_state=0)[["id", "audio_path", "language", "transcript"]]
    spot.assign(is_correct_yes_no="", notes="").to_csv(out / "spot_check.csv", index=False, encoding="utf-8-sig")

    tot = df.duration_s.sum()
    by_status = df.groupby("status").duration_s.agg(["count", "sum"])
    by_lang = df.pivot_table(index="language", columns="status", values="duration_s", aggfunc="sum", fill_value=0) / 3600
    by_lang = by_lang.loc[by_lang.sum(1).sort_values(ascending=False).index]
    reasons = Counter(r for rs in df.reasons for r in rs)
    L = [f"# Pipeline run summary (v{VERSION})", "",
         f"- Input: {n_files} files, {in_hours:.2f} h of audio ({proc_hours:.2f} h processed in this run)",
         f"- Segments: {len(df)} utterances, {tot / 3600:.2f} h of speech after VAD",
         f"- Speakers found: {df.speaker_id.nunique()}  |  reviewer corrections applied: {n_fix}  |  code-mixed segments: {int(df.code_mixed.sum())}"
         f"  |  language changed by context: {int(df.lid_smoothed.sum())}"
         f"  |  language corrected by the transcription loop: {int(df.language_switched_by_asr.sum())}",
         *speed_lines(out, len(df)), "", "## Outcome", "",
         "| status | segments | hours | % of speech |", "|---|---|---|---|"]
    for s, r in by_status.iterrows():
        L.append(f"| {s} | {int(r['count'])} | {r['sum'] / 3600:.2f} | {100 * r['sum'] / tot:.0f}% |")
    L += ["", "## Hours by language", "", "| language | " + " | ".join(by_lang.columns) + " |",
          "|---" * (len(by_lang.columns) + 1) + "|"]
    for l, r in by_lang.iterrows():
        L.append(f"| {l} | " + " | ".join(f"{v:.2f}" for v in r) + " |")
    L += ["", "## Why segments were flagged (a segment can have several reasons)", "", "| reason | segments |",
          "|---|---|"] + [f"| {k} | {v} |" for k, v in reasons.most_common()]
    files = df.drop_duplicates("source_file")
    mono = files[files.channel_mode == "mono"]
    L += ["", "## Judge loops", "",
          "**Diarization** (mono files; stereo files need no loop): converged after "
          + ", ".join(f"{k} round(s): {v} files" for k, v in sorted(Counter(mono.diar_rounds).items())), "",
          "**Language ID** – how each segment was settled:", "", "| resolution | segments | rounds used (avg) |", "|---|---|---|"]
    for k, g in df.groupby("lid_resolution"):
        L.append(f"| {k} | {len(g)} | {g.lid_rounds.mean():.1f} |")
    L += ["", "**Transcription** – round that produced the kept transcript:", "",
          "| kept from | segments | maker & checker agreed |", "|---|---|---|"]
    for k, g in df.groupby("asr_fix"):
        L.append(f"| {k.replace('_', ' ')} | {len(g)} | {int(g.asr_agreed.sum())} |")
    L += ["", "## Language buckets (rejects excluded)", "",
          "| " + " | ".join(buckets.columns) + " |", "|---" * len(buckets.columns) + "|"]
    L += ["| " + " | ".join(str(v) for v in r) + " |" for r in buckets.itertuples(index=False)]
    (out / "summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--out", default="out")
    ap.add_argument("--max-minutes", type=float, default=0, help="only the first N minutes of each file (0 = all)")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--asr-rounds", type=int, default=ASR_ROUNDS, choices=range(1, 6), help="transcription judge rounds (max 5)")
    ap.add_argument("--mode", choices=["full", "fast"], default="full",
                    help="full = all judge loops; fast = one pass + text judge (use a separate --out per mode)")
    ap.add_argument("--shard", help="i/n: process only every n-th file starting at i (run n of these side by side or "
                                    "on n machines with the same --out), then once without --shard to merge")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    selftest()
    if args.selftest:
        return
    import soundfile as sf
    files = sorted(p for p in Path(args.input).iterdir() if p.suffix.lower() in (".wav", ".flac", ".ogg", ".mp3"))
    all_files = files
    if args.shard:
        i, n = map(int, args.shard.split("/"))
        files = files[i - 1::n]
    out = Path(args.out)
    (out / "segments").mkdir(parents=True, exist_ok=True)
    (out / "cache").mkdir(exist_ok=True)
    (out / "timing").mkdir(exist_ok=True)
    (out / "config.json").write_text(json.dumps(dict(version=VERSION, max_minutes=args.max_minutes, thresholds={
        k: v for k, v in globals().items() if k.isupper() and k not in ("SCRIPT", "HALLU")}), indent=2, default=str))
    args.sha = {f.name: sha1(f) for f in files}
    durs = [sf.info(str(f)).duration for f in files]
    in_hours = sum(durs) / 3600
    proc_hours = sum(min(d, args.max_minutes * 60 or d) for d in durs) / 3600
    M = None  # loaded only if some file is not cached yet: re-running just to apply corrections is instant
    t0, recs = time.time(), []
    for n, f in enumerate(files, 1):
        cache = out / "cache" / f"{f.stem}.json"  # resume: finished files are not redone
        if cache.exists():
            r = json.loads(cache.read_text(encoding="utf-8"))
        else:
            t = time.time()
            M = M or Models(args.threads)
            r, timing = process_file(M, f, args, out / "segments")
            (out / "timing" / f"{f.stem}.json").write_text(json.dumps(timing), encoding="utf-8")
            cache.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
            print(f"[{n}/{len(files)}] {f.name}: {len(r)} segs {dict(Counter(x['status'] for x in r))} "
                  f"{time.time() - t:.0f}s", flush=True)
        recs += r
    if args.shard:
        print(f"shard {args.shard} done: {len(files)} files in {(time.time() - t0) / 60:.1f} min. "
              f"Merge: run again without --shard once every shard has finished.")
        return
    report(recs, out, len(files), in_hours, proc_hours, time.time() - t0)


if __name__ == "__main__":
    main()
