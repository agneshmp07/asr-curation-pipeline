"""Builds out/dashboard.html from out/manifest.jsonl. Open it straight in a browser (no server needed);
clips play from out/segments/. Spot-check marks are kept in the browser and exported as CSV.
Run: python make_dashboard.py [out]"""
import json, sys
from pathlib import Path

out = Path(sys.argv[1] if len(sys.argv) > 1 else "out")
recs = [json.loads(l) for l in open(out / "manifest.jsonl", encoding="utf-8")]
keep = ["id", "audio_path", "source_file", "start_s", "end_s", "duration_s", "speaker_id", "channel_mode", "language",
        "base_language", "language_conf", "lid_raw", "lid_smoothed", "code_mixed", "transcript", "asr_model",
        "checker_transcript", "checker_model", "cer_between_models", "asr_confidence", "speaker_purity",
        "overlap_ratio", "est_snr_db", "chars_per_sec", "status", "reasons", "speech_type", "diar_rounds",
        "lid_rounds", "lid_resolution", "lid_log", "asr_rounds", "asr_fix", "asr_agreed", "asr_log",
        "language_switched_by_asr", "bucket", "split", "words", "unsure_words", "human_corrected", "model_transcript",
        "model_language", "model_status"]
data = [{k: r.get(k) for k in keep} for r in recs]
spot = []
if (out / "spot_check.csv").exists():
    import csv
    spot = [r["id"] for r in csv.DictReader(open(out / "spot_check.csv", encoding="utf-8-sig"))]
cfg = json.loads((out / "config.json").read_text()) if (out / "config.json").exists() else {}
buckets = []
if (out / "buckets" / "summary.csv").exists():
    import csv
    buckets = list(csv.DictReader(open(out / "buckets" / "summary.csv", encoding="utf-8")))
# optional: codemix.py output – a separate "mixed language" flag, not part of the accept/review/reject reasons
mix, calls = {}, []
if (out / "codemix_clips.csv").exists():
    import csv
    mix = {r["id"]: r for r in csv.DictReader(open(out / "codemix_clips.csv", encoding="utf-8-sig"))}
    calls = list(csv.DictReader(open(out / "codemix_calls.csv", encoding="utf-8-sig")))
for d in data:
    m = mix.get(d["id"])
    d["mix"], d["mix_evidence"] = (m["mix"], m["evidence"]) if m else ("", "")
# a clip that starts exactly where the previous one ended was cut inside speech: its first word may be partial
ends = {(r["source_file"], r.get("channel"), round(r["end_s"], 2)) for r in recs}
for d, r in zip(data, recs):
    d["cut_start"] = (r["source_file"], r.get("channel"), round(r["start_s"], 2)) in ends
payload = json.dumps(dict(clips=data, spot=spot, buckets=buckets, calls=calls, has_mix=bool(calls),
                          word_unsure=cfg.get("thresholds", {}).get("WORD_UNSURE", 0.8),
                          max_minutes=cfg.get("max_minutes")), ensure_ascii=False)
html = (Path(__file__).with_name("dashboard_template.html").read_text(encoding="utf-8")
        .replace("/*DATA*/null", payload.replace("</", "<\\/")))
(out / "dashboard.html").write_text(html, encoding="utf-8")
print(f"wrote {out / 'dashboard.html'} ({len(data)} clips)")
