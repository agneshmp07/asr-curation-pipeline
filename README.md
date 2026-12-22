# Multilingual ASR dataset curation pipeline

Turns unlabelled, multi-speaker, multilingual call audio into a supervised ASR dataset:
speaker-wise 16 kHz mono clips + validated transcripts + language + metadata + accept / review / reject flags.
It ran end to end on the shared sample set, on a laptop CPU (no GPU).

## What is different about this approach

1. **No single model is trusted.** Every decision (language, transcript, keep or drop) comes from at least two
   independent signals, and the rules for when they disagree are written down (see Q6).
2. **The model is chosen by language.** Whisper is good at English but writes Bengali and Gujarati in the wrong script and confuses
   Gujarati with Punjabi (seen on this data). So Indic segments go to **MMS-1b-all** (a CTC model: native-script output,
   no free-running hallucination), English goes to **Whisper**, and each checks the other only where the checker is known to be reliable.
3. **Built for Indian call-centre audio:** stereo agent/customer channels are split for free, code-mixed speech
   (`hi-en`, `bn-en`) gets its own label, text is normalised across scripts before comparing, and the language of short "haan / hmm" turns
   is taken from context.
4. **Measured on real data**, not just designed. The run's numbers are below; `spot_check.csv` is there to measure precision by hand.
5. **Human review is treated as a budget.** The review queue is ranked so the cheapest wins come first.

## Pipeline

```
raw wav (8-48 kHz, mono/stereo, 16/24-bit)
  │ 0. clean      resample → 16 kHz; stereo: if channels are uncorrelated → one speaker per channel, else downmix
  │ 1. segment    Silero VAD → 3 s windows → ECAPA voice prints → agglomerative clustering (unknown #speakers)
  │               → tiny clusters (<3 s) folded into nearest speaker → same-speaker windows merged into ≤15 s utterances
  │ 2. language   VoxLingua107 votes per segment + Whisper votes per speaker (30 s of speech)
  │               final = length-weighted mix (1 s clip trusts itself 12%, 4 s+ clip 50%); code-mix if English share ≥ 0.2
  │ 3. transcribe Indic → MMS-1b-all (+ Whisper cross-check for hi) · English → Whisper (+ MMS cross-check)
  │ 4. validate   hard vetoes + soft flags (below)
  │ 5. decide     accept / review / reject + review priority
  ▼ 6. export     segments/*.wav, manifest.jsonl/.csv, review_queue.csv, spot_check.csv, summary.md, config.json
```

## Answers to the seven questions

**Q1 – Segmentation.** VAD (Silero) finds speech, and speaker clustering on ECAPA embeddings works out who is talking without being told how many
speakers there are. Clips are cut to at most 15 s (a good training length), and anything under 0.5 s is dropped. If a recording is stereo with uncorrelated channels
(agent and customer on separate tracks), each channel is its own speaker. That is more accurate than diarization and lets us measure overlap
exactly (`overlap_ratio` = the share of the clip where the other channel is also speaking).

**Q2 – Language ID, even for short turns.** One model alone is unreliable on 1–2 s clips, so two independent models vote
(VoxLingua107 ECAPA per segment, and Whisper once per speaker on 30 s of their speech). A segment's own vote is weighted by
its length and the rest comes from its speaker's prior: a 1 s "haan" inherits the language of the conversation. When the
English share is high inside an Indic segment, the segment is labelled code-mixed (`bn-en`) instead of being forced into one language.

**Q3 – Transcripts.** The model is routed by language: MMS-1b-all with the matching language adapter for Indic, and Whisper for English. On a
GPU you would swap in Whisper large-v3 and IndicConformer, and the rest of the pipeline stays the same.

**Q4 – Is it accurate enough?** A clip is **accepted only if every signal is clean**: the model is confident (mean log-prob), the cross-check model agrees
(CER ≤ 0.25 after normalisation), the text is in the expected script, language confidence is ≥ 0.5, there is no overlap, SNR is ≥ 8 dB, and the speaking
rate is 3–25 chars/s.

**Q5 – Catching wrong, incomplete or hallucinated text.** Hard vetoes: known hallucination phrases ("thanks for watching",
"subscribe"…), repetition loops (compression ratio > 2.4 or few unique tokens), too many characters for the duration (hallucination),
too few characters (truncated), and empty output. Wrong-script output (for example Bengali audio written in Devanagari) is flagged.

**Q6 – When signals disagree.** Hard vetoes always win → **reject**. All signals clean → **accept**. Every signal bad at once
(very low confidence *and* strong disagreement) → **reject**. Anything mixed → **review**, with the reasons listed.
Code-mixed clips always go to review, because the script policy (Roman or native script for English words) is a product
decision, not a model decision.

**Q7 – Metadata.** id, audio path, source file + SHA-1, start/end/duration, sample rate (and original rate / channels),
channel mode, speaker id, speaker purity, overlap ratio, estimated SNR, language + confidence, raw and smoothed LID,
both LID voters, code-mixed flag, transcript (raw and normalised), checker transcript, CER between models, ASR
confidence, no-speech prob, compression ratio, chars/s, status, reasons, model names, pipeline version. `config.json` stores
every threshold, so any run can be reproduced.

## Human review loop

`review_queue.csv` is sorted by priority = (rarity of the language) + (1 if only one check failed). Rare-language data is
worth the most, and near-misses are the fastest to fix. Corrected clips then (a) join the training set, (b) re-tune the
thresholds in `config.json`, and (c) become fine-tuning data for the ASR models, so the share of clips that go to review drops with each round.

## Judge loops (v0.4) – before vs. after

Built from `Workflow_ASR_Curation.docx`: diarization, language ID and transcription each run a maker → checker → judge
loop, capped (5 / 5 / 3 rounds), then a human. Same 82 files, same 5-minute cap, same CPU.

| | v0.3 single pass | v0.4 judge loops |
|---|---|---|
| Accepted speech | 52% (46.0 min) | **59% (53.4 min)** |
| Needs review | 45% | 39% |
| Rejected | 4% | 3% |
| Segments with uncertain language | 169 | **16** |
| Runtime (CPU) | 88 min | 153 min |

| language | accepted v0.3 | accepted v0.4 |
|---|---|---|
| Kannada | 70% | 79% |
| Bengali | 72% | 78% |
| Hindi | 31% | **45%** |
| Gujarati | 45% | 50% |
| Tamil | 37% | 37% |

What each loop did:
- **Diarization:** 63 mono files stable in round 1, 12 needed a 2nd round (speakers moved / merged / folded), 1 hit the 5-round cap.
- **Language ID (932 segments):** 549 agreed in round 1 · 179 short clips took their speaker's language · 91 fixed by
  more context · 97 fixed by the ASR probe · **16 unresolved → human**.
- **Transcription:** 398 agreed in round 1; **72 more agreed only after a later round** – edge padding 47 (of 298 tries, 16%),
  split at pause 15 (of 45, 33%), other language 10 (language corrected).

What this tells us:
- The loops pay off most where a real **second model** exists (Hindi +14 points). Tamil did not move: no checker model on
  CPU and low MMS confidence on conversational Tamil – the fix there is a stronger Tamil model, not more rounds.
- Edge padding is the cheapest fix but helps only 16% of the time; the pause split helps 33%. With the round logs we can
  reorder or drop rounds by cost per fix.
- **More accepted is not the same as more correct.** Precision must be measured with `spot_check.csv` before trusting
  the higher accept rate.
- Cost: +74% runtime for +16% accepted speech on CPU. On a GPU the whole run is minutes.

Previous single-pass results are kept in `out_v03/`.

## Results on the shared sample (v0.3, single pass)

Run: 82 files (5.5 h in total; first 5 min of each long recording = **1.70 h processed**), laptop CPU (Ryzen 5 5600H), **88 min**.

| status | segments | hours of speech | share |
|---|---|---|---|
| ✅ accept | 369 | 0.77 | 52% |
| 🟡 review | 433 | 0.66 | 45% |
| ❌ reject | 129 | 0.06 | 4% |

- 931 utterances, 112 speakers; 224 stereo-channel segments (no diarization needed), 707 diarized mono segments
- 224 segments had their language corrected by speaker/conversation context; 17 flagged as code-mixed
- Rejects are short and junk (4% of speech): garbled CTC output, empty clips, repetition loops

| language | segments | accept (min) | review (min) | reject (min) | accepted share |
|---|---|---|---|---|---|
| Kannada | 127 | 15.0 | 6.2 | 0.1 | 70% |
| Bengali | 176 | 13.3 | 4.5 | 0.6 | 72% |
| Tamil | 205 | 6.0 | 9.4 | 0.7 | 37% |
| Gujarati | 189 | 6.8 | 7.8 | 0.7 | 45% |
| Hindi | 163 | 4.9 | 10.5 | 0.3 | 31% |
| other / unclear (short clips) | 71 | 0.1 | 1.4 | 1.0 | 2% |

The "other" row is 71 clips with an average length of 2.1 s ("hmm", "haan", laughter). Language ID guesses wildly on these, so they go to review or reject,
which is the right call.

Hindi has the lowest accept rate because it is the only Indic language with a second strong ASR model (Whisper) cross-checking it: stricter checks mean more reviews, but higher trust in what gets accepted.

Top reasons for review: low ASR confidence (417), uncertain language (169), models disagree (135), possible overlap (78).

What the validators caught on this data:
- Whisper wrote Bengali and Gujarati audio in **Devanagari** and called Gujarati "Punjabi" → `wrong_script`; this is why Indic routes to MMS
- A 1 s "응" (Korean for "hmm") on a Bengali listener channel → `unexpected_language`, sent to review
- Repetition loops and empty outputs → rejected automatically

## Limitations (honest list)

- Thresholds were set by eye on a handful of clips. The next step is to fill in `spot_check.csv` (30 accepted clips) and
  measure real precision, then tune.
- For Indic languages other than Hindi there is no second strong ASR model on CPU, so MMS confidence + format checks decide alone.
  In production, add IndicConformer as the cross-check.
- Speaker IDs are per file (no cross-call speaker linking). Mono overlap is only estimated (speaker purity).
- Long turns are cut at 15 s on 3 s window edges, which can split a word. Cutting at the longest pause would be better.
- Number normalisation only maps digits across scripts ("२५" = "25"). It does not do "twenty five" = "25" (needs ITN).
- The run processed the first 5 min of each long recording (`--max-minutes 5`) to fit a laptop CPU. Run with
  `--max-minutes 0` for everything; finished files are cached, so the run can resume.

## v0.5 – fixes from a native Kannada reviewer

Listening to review clips, a Kannada speaker found two problems the automatic checks had missed:

1. **The first word was wrong or missing.** 96 clips (58 Kannada) began exactly where the previous clip ended:
   the cut (15 s limit or speaker change) fell on a fixed 3 s grid, inside a word. Their text began with a stray vowel
   sign ("ಾಚಿಕ್ಕದರಿಂದ…"), and 70 of them were still accepted.
   - **Fix:** the speech model marks where each word starts and ends, and the cut moves into the gap between two words
     (energy as a fallback). The first try, "quietest 20 ms", made some clips worse: it found the silent closure
     *inside* words like "ಟ". On the Kannada test call, mid-word starts went from 4 to 1.
   - **New check:** `starts_mid_word` (text begins with a vowel sign or virama) means the clip is never auto-accepted.
2. **A Kannada clip ("photos ilva") was rejected as Bengali.** It is a 1.4 s recording on its own: no speaker
   context, and Kannada was not even in the language model's top 5.
   - **Fix:** a lone, unsure clip is transcribed in every expected language by *one* model (MMS) so the scores compare
     (Whisper confidently invented "Okay, that is great." for it), and a clip with an unsure language goes to review,
     never reject.
   - Even so, 1.4 s is too short for the models, so **the dashboard asks the reviewer**.

**Ask the human instead of guessing.** MMS now gives a confidence score for every word. Words under 0.8 (CTC is
overconfident: 0.8 ≈ the weakest 10% of words), words starting with half a syllable, and the first word after a cut
are **highlighted with "?"** in the dashboard. Click one, type the right word, and it's saved. **✎ Fix** corrects the
whole sentence, the language (including "mixed with English"), or marks the clip as not usable speech. Fixes go to
`out/corrections.json`; `pipeline.py` applies them as ground truth on its next run (cached files: about 1 second),
moves the clip to the right language bucket, and skips a fix if a re-run changed that clip's boundaries.

## Do we need the audio judge loops? A text-only judge (`textjudge.py`)

Mentor's question: judge loops before and during transcription are costly; could one judge, reading only the
transcript, check all earlier steps instead? Test on all 932 clips: transcribe each clip **once** (first language
guess, no loops, no second model), judge the text, and compare with what the full loop pipeline did.

| design | ASR runs | problem clips caught | good clips flagged |
|---|---|---|---|
| today: all audio loops | ≥ 2,737 (2.9 per clip) | – | – |
| one pass + text judge → flagged clips back to the audio loops | 2,758 (same) | 85% | 12% |
| **one pass + text judge → flagged clips straight to a human** | **932 (66% fewer)** | **85%** | **12%** |

- **The loops rarely pay off:** they changed a clip *and* got it accepted for only **22 of 932 (2.4%)**; every other
  clip they worked on still went to a human or was rejected. The text judge flags 18 of those 22.
- Text judge checks: empty, half a syllable at the start, letters vs. clip length, repetition, stock phrases, wrong
  script, language differs from the speaker's other clips, clip too short to judge alone; plus the confidence numbers
  the ASR model returns with the text (free). Text alone (no confidence) catches only 34%.
- **What text cannot see (79 missed):** 47 are fluent but wrong (only a second model listening catches them),
  15 are noise / overlap / unclear speaker (the cheap one-pass audio checks still catch these), 17 other.
- Dropped: "words never seen in this language elsewhere in the data" flagged half the good clips – 5 h of audio
  is too small a vocabulary; worth retrying with a real dictionary or text language model.

**Proposed design:** cheap single-pass audio checks (speech detection, speaker fingerprints, one language guess)
→ transcribe once → text judge → pass = accept, flagged = human. Add the second-model check only on clips about to
be accepted, to catch "fluent but wrong". Full numbers: `out/textjudge_eval.md`.

## Scaling (v0.6): measured on this laptop

New in `pipeline.py`: every file records time per stage and ASR runs (`out/timing/`, summary in `summary.md`);
`--mode fast` = the text-judge design (no loops, transcribe once, second model only on clips about to be accepted,
flagged → human); `--shard i/n` = process every n-th file, run n of these on n machines into one `--out`, then run once
without `--shard` to merge. Test: 10 recordings, 2 min each (12.3 min of audio; Kannada, Gujarati, Hindi, Bengali;
mono and stereo), CPU, 10 threads.

| | full (all loops) | **fast** |
|---|---|---|
| time | 23.6 min | **9.7 min (2.4× faster)** |
| speed | 1.92× real time | **0.79× real time** |
| ASR runs per clip | 3.1 | **1.3** |
| accepted / review / rejected | 55 / 53 / 16 | 39 / 71 / 14 |

- **Fast mode accepts nothing bad:** all 39 clips it accepts were also accepted by full mode with the same text and
  language. Price: 22% less audio auto-accepted (5.8 vs 7.4 min) – those go to a human.
- **Where the time goes (full):** transcription 71%, language 23%, speakers 4%, cutting 2% → GPU and batching go to
  transcription first.
- **Sharding works:** 2 shards + merge gave exactly the same 124 clips, statuses and texts as one run.
- **Memory is the per-machine limit:** one worker peaks at **2.5 GB RAM**. Two in parallel ran out on this 7.4 GB
  laptop, so shards here must run one after another; parallelism comes from more machines (a 32 GB machine fits ~8).

**Projection to thousands of hours (estimates, not measured):** fast mode on CPU processes ~1.3 h of audio per hour
of one machine → 5,000 h ≈ 3,900 machine-hours, e.g. ~100 CPU machines for 1.6 days. On a GPU the transcription stage
(71%+ of the time) is typically tens of times faster; with batching, one GPU might do roughly 50–100 h of audio per
hour → 5,000 h in ~2–4 days on one GPU, or hours on 10–20 GPUs. To be confirmed with one GPU test run.

**Human review must scale too:** 45% of clips flagged is unworkable at 5,000 h. Plan: a ~2 h human-transcribed gold
set to set the accept threshold by measured error rate; review only a random sample plus the clips that matter most
(rare languages, mixed speech); feed reviewer fixes back into the models so fewer clips get flagged.

## v0.5.1 – reviewer feedback round 2

- **Clips overlapped by 0.2 s.** The transcription retry added 0.2 s at each edge, even where the next clip starts
  right away, so a syllable could land in two clips. Now the extra audio stops at the neighbour's cut. The 82 clips
  already affected were re-cut and re-transcribed with `fix_overlaps.py` (minutes, instead of re-running 18 files).
- **Your ✓ / ✕ count.** ✓ = the reviewer heard it and the text is right → accepted; ✕ → review ("type the right
  text"). A typed fix beats a mark; a language-only fix clears language doubts but not transcript doubts.
- **Sister languages are not a mix by sound.** A native speaker heard "Tamil + Telugu" clips as pure Tamil. Now a mix
  needs both languages heard, and a mix inside one family (Tamil/Telugu/Kannada/Malayalam; Hindi/Gujarati/Bengali/
  Marathi/Punjabi) only gets a "?" to check by ear and stays out of the mixed buckets.
- **Loanwords are not mixing.** "ಅಲರ್ಜಿ" (allergy) inside a Kannada sentence is Kannada; label Kanglish only for
  English phrases or several English words. Limitation: MMS writes English words in Kannada script, so the text
  side cannot see them; only the sound side can.

## Language mixing (optional: `codemix.py`)

Indian conversations mix languages, so mixing gets its **own flag**, separate from accept / review / reject:

- **English inside an Indian language:** Hinglish, Tanglish, Kanglish, Manglish, Banglish, Gujlish, Tenglish, Minglish, Punglish …
- **Two Indian languages together:** Bengali + Hindi, Gujarati + Hindi, Kannada + Hindi …
- **Per recording:** one language · speakers use different languages · a speaker switches language between turns

```
python codemix.py out          # fast: reuses the pipeline's language scores and Whisper's Hindi text (seconds)
python codemix.py out --deep   # also re-listens in 2-second windows: which language does each window sound like?
```

Mixed clips also get their own bucket folders: `out/buckets/mixed/<mix>/` (e.g. "Gujarati + Hindi", "Tanglish").
Covered: any two of Hindi, Bengali, Gujarati, Punjabi, Marathi, Odia, Assamese, Urdu (north / east / west) and Tamil,
Kannada, Telugu, Malayalam (south), plus each of them with English.

Evidence for a clip: the language model hears ≥ 20% English · English words inside native-script text (≥ 2 real words) ·
English or another Indian language in the 2-second windows. Writes `out/codemix_clips.csv` (flagged clips with
evidence) and `out/codemix_calls.csv` (per recording).

Traps it avoids, found while testing:
- **Romanised speech is not English.** Whisper writes Bengali as "ekti choto boating"; mostly-Latin text counts as no evidence.
- **Model noise is not English.** MMS writes junk like "pfffc cc" for noise; only 3+ letter words with a vowel count, and only from Whisper.
- **Look-alike languages are not a mix.** Gujarati/Marathi, Bengali/Assamese, Hindi/Urdu, Tamil/Malayalam, Kannada/Telugu
  get confused by the models, so a mix of those needs ≥ 40% of the windows, not one score.

Limitation: MMS writes English words in the native script (e.g. "ವಾಟ್ಸಪ್" for WhatsApp), so for non-Hindi languages
mixing is found by sound (windows), not by text. A transliteration dictionary would add text evidence.

## Dashboard (app)

Double-click **`Open Dashboard.bat`** (or `python dashboard_app.py out`). It rebuilds the dashboard, starts a small
server on this computer only (127.0.0.1), and opens the browser. Standard library only. Five tabs:

- **Overview:** headline numbers, minutes by language, why clips were flagged, judge loops, language buckets
- **Clips:** filter by status / language / reason / language mix, search, ▶ play or pause, both transcripts, the judge trail
- **Listen & check:** one clip at a time for the spot-check, or the list **"The model asks you"** (unsure words or language). Big player, auto-plays the next clip, keys
  `Space` play/pause · `R` replay · `Y` correct · `N` wrong · `← →` move, with a progress bar. Lists: spot-check sample,
  needs review, mixed language, accepted, rejected, or the Clips tab's filters
- **Mixed language:** mixes by type, recordings by how they use languages, every mixed clip with play and evidence
- **＋ Check new audio:** drop in any recording (.wav / .mp3 / .flac / .ogg, up to 200 MB; the first 10 min are checked). It runs
  `pipeline.py --mode fast` on it and shows accept / review / reject per clip, with the reasons in plain words and a player.
  One file at a time; ~4.5 min to load the models on a laptop CPU, then ~0.8× real time. Uploads stay on this computer
  (`%TEMP%/asr_uploads`, or set `ASR_UPLOADS`). Start the app with the Python that has the pipeline's packages, or set `ASR_PYTHON`.

✓ / ✕ marks are saved to `out/spot_marks.json` (written safely: temp file, then rename) with the browser as backup,
and give the live "accepted clips correct" number. Opening `dashboard.html` directly shows a banner, because browsers
can't load the audio that way.

## Run it

```
pip install -r requirements.txt
python pipeline.py --selftest
python pipeline.py --input path/to/wavs --out out --max-minutes 5   # --asr-rounds 1-5 (default 3)
python pipeline.py --input path/to/wavs --out out_fast --mode fast  # one pass + text judge (2.4x faster)
python pipeline.py --input path/to/wavs --out out --shard 1/4       # on 4 machines: 1/4 .. 4/4, same --out ...
python pipeline.py --input path/to/wavs --out out                   # ... then once more to merge
python codemix.py out --deep                                        # optional: language mixing
python dashboard_app.py out                                         # or double-click Open Dashboard.bat
```
