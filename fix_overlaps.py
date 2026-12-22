"""One-off repair for runs made before v0.5.1: a clip whose transcription retry added 0.2 s of edge audio could
reach into the neighbouring clip, so a syllable appeared in both. Instead of re-running whole recordings (~2.5 h),
re-cut only those clips at the neighbour's boundary and transcribe them once more (~10 min).

    python fix_overlaps.py --input <audio dir> --out out
then: python pipeline.py --input <audio dir> --out out   (cached: just rebuilds the report)
"""
import argparse, json
from collections import defaultdict
from pathlib import Path

from pipeline import (SR, WORD_UNSURE, Models, checker_asr, judge_text, load, maker_asr, norm, cer,
                      starts_mid_word)

ASR_REASONS = {"empty", "hallucination_phrase", "repetition", "too_many_chars_for_duration", "no_speech",
               "too_few_chars_for_duration", "models_disagree", "low_asr_confidence", "wrong_script",
               "starts_mid_word", "odd_speaking_rate"}


def new_bounds(recs):
    """id -> (start_s, end_s) for padded clips that overlap a neighbour. Both padded: cut at the middle of the
    overlap (= the original cut); one padded: it gives way to the other."""
    out = {}
    by = defaultdict(list)
    for r in recs:
        by[r["channel"]].append(r)
    for rs in by.values():
        rs.sort(key=lambda r: r["start_s"])
        for a, b in zip(rs, rs[1:]):
            if b["start_s"] >= a["end_s"] - 0.01:
                continue
            pa, pb = a["asr_fix"] == "edge_pad", b["asr_fix"] == "edge_pad"
            cut = (a["end_s"] + b["start_s"]) / 2 if pa and pb else b["start_s"] if pa else a["end_s"] if pb else None
            if cut is None:
                continue
            if pa:
                out[a["id"]] = (out.get(a["id"], (a["start_s"],))[0], cut)
            if pb:
                out[b["id"]] = (cut, out.get(b["id"], (None, b["end_s"]))[1])
    return {i: (s if s is not None else next(r["start_s"] for r in recs if r["id"] == i), e) for i, (s, e) in out.items()}


def selftest():
    mk = lambda i, s, e, fix: dict(id=i, channel=None, start_s=s, end_s=e, asr_fix=fix)
    nb = new_bounds([mk("a", 0, 5.2, "edge_pad"), mk("b", 5.0, 9.0, "base"),
                     mk("c", 8.8, 12.2, "edge_pad"), mk("d", 12.0, 15.0, "edge_pad")])
    assert nb == {"a": (0, 5.0), "c": (9.0, 12.1), "d": (12.1, 15.0)}, nb


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", default="out")
    ap.add_argument("--threads", type=int, default=10)
    args = ap.parse_args()
    selftest()
    import soundfile as sf
    out, M, changed = Path(args.out), None, {}
    for cache in sorted((out / "cache").glob("*.json")):
        recs = json.loads(cache.read_text(encoding="utf-8"))
        nb = new_bounds(recs)
        if not nb:
            continue
        M = M or Models(args.threads)
        x, _ = load(Path(args.input) / recs[0]["source_file"])
        for r in recs:
            if r["id"] not in nb:
                continue
            s, e = (round(v * SR) for v in nb[r["id"]])
            audio = x[s:e, r["channel"]] if r["channel_mode"] == "split" else x[s:e].mean(1)
            lang, dur = r["base_language"], (e - s) / SR
            a = maker_asr(M, audio, lang)
            b = checker_asr(M, audio, lang, a["model"])
            hard, soft, c, cps, na = judge_text(a, b, lang, r["code_mixed"], dur)
            if starts_mid_word(a["text"]): soft.append("starts_mid_word")
            from pipeline import CPS_SOFT
            if not CPS_SOFT[0] <= cps <= CPS_SOFT[1]: soft.append("odd_speaking_rate")
            reasons = [x_ for x_ in r["reasons"] if x_ not in ASR_REASONS] + hard + soft
            changed[r["id"]] = cer(norm(r["transcript"]), na)
            sf.write(out / r["audio_path"], audio, SR, subtype="PCM_16")
            r.update(start_s=round(s / SR, 2), end_s=round(e / SR, 2), duration_s=round(dur, 2),
                     transcript=a["text"], transcript_norm=na, words=a.get("words"),
                     unsure_words=sum(p < WORD_UNSURE or starts_mid_word(w) for w, p in a.get("words") or []),
                     checker_transcript=b["text"] if b else None, cer_between_models=None if c is None else round(c, 3),
                     asr_confidence=round(a["logprob"], 3), chars_per_sec=round(cps, 1), asr_fix="recut",
                     asr_log=r["asr_log"] + ["recut: overlap with the neighbouring clip removed"],
                     reasons=reasons, status="reject" if hard else "review" if reasons else "accept")
        cache.write_text(json.dumps(recs, ensure_ascii=False), encoding="utf-8")
        print(f"{cache.stem}: {len(nb)} clips re-cut", flush=True)
    # reviewer data: a ✓/✕ was about the old text, so keep it only if the text did not change; fixes follow the clip
    mp, fp = out / "spot_marks.json", out / "corrections.json"
    marks = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
    dropped = [i for i in marks if changed.get(i, 0) > 0.05]
    for i in dropped:
        del marks[i]
    mp.write_text(json.dumps(marks, indent=0), encoding="utf-8")
    if fp.exists():
        fixes = json.loads(fp.read_text(encoding="utf-8"))
        all_recs = {r["id"]: r for c in (out / "cache").glob("*.json") for r in json.loads(c.read_text(encoding="utf-8"))}
        for i, f in fixes.items():
            if i in changed and "at" in f:
                f["at"] = [all_recs[i]["start_s"], all_recs[i]["end_s"]]
        fp.write_text(json.dumps(fixes, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"re-cut {len(changed)} clips; text changed (>5% letters) in {sum(v > 0.05 for v in changed.values())}; "
          f"marks to redo: {dropped}")


if __name__ == "__main__":
    main()
