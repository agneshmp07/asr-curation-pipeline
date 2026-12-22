// Deck: language-bucket chart up front, then the six-step workflow, results, limits.
const pptxgen = require("pptxgenjs");
const { applyTheme } = require(process.env.SKILL + "/scripts/apply_theme.js");

const THEME = { name: "ASR Curation", headFontFace: "Arial", bodyFontFace: "Arial",
  colors: { dk1: "1D2733", lt1: "FFFFFF", dk2: "16324F", lt2: "EEF3F8", accent1: "1F4E79", accent2: "D98E04",
    accent3: "2E7D4F", accent4: "B3412E", accent5: "6B7B8C", accent6: "2E6DB4", hlink: "2E6DB4", folHlink: "6B7B8C" } };

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.33 x 7.5
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor;

pres.defineSlideMaster({ title: "CONTENT", background: { color: "FFFFFF" },
  objects: [{ placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.35, w: 12.1, h: 0.9,
    fontSize: 32, bold: true, color: C.text2, valign: "middle", align: "left", margin: 0 }, text: "" } }],
  slideNumber: { x: 12.4, y: 7.0, w: 0.6, h: 0.3, fontSize: 10, color: C.accent5 } });
pres.defineSlideMaster({ title: "DARK", background: { color: THEME.colors.dk2 },
  objects: [{ placeholder: { options: { name: "title", type: "title", x: 0.8, y: 2.2, w: 11.7, h: 1.4,
    fontSize: 40, bold: true, color: C.background1, valign: "bottom", align: "left", margin: 0 }, text: "" } }] });

const T = (s, text, o) => s.addText(text, { isTextBox: true, fontSize: 15, color: C.text1, margin: 0, valign: "top", ...o });
const card = (s, x, y, w, h, fill = C.background2) =>
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.12, fill: { color: fill }, line: { color: fill } });
const stat = (s, x, y, w, big, small, col = C.accent1) => {
  card(s, x, y, w, 1.55);
  T(s, big, { x: x + 0.25, y: y + 0.18, w: w - 0.5, h: 0.75, fontSize: 40, bold: true, color: col });
  T(s, small, { x: x + 0.25, y: y + 0.95, w: w - 0.5, h: 0.5, fontSize: 13, color: C.text1 });
};

// 1 Title
pres.addSection({ title: "Intro" });
let s = pres.addSlide({ masterName: "DARK", sectionTitle: "Intro" });
s.addText("Multilingual ASR Dataset Curation Pipeline", { placeholder: "title" });
T(s, "From unlabelled conversation audio to validated, speaker-wise, language-tagged training clips", { x: 0.8, y: 3.8, w: 11.7, h: 0.6, fontSize: 20, color: "CADCFC" });
T(s, [{ text: "Live site:  ", options: { color: "CADCFC" } },
  { text: "asr-curation-pipeline.vercel.app", options: { color: C.background1, bold: true, hyperlink: { url: "https://asr-curation-pipeline.vercel.app", tooltip: "Open the live site" } } }],
  { x: 0.8, y: 5.6, w: 11.7, h: 0.45, fontSize: 18 });
T(s, "Gnani.ai intern task  ·  22 December 2026", { x: 0.8, y: 6.3, w: 11.7, h: 0.4, fontSize: 14, color: "CADCFC" });

// 2 Buckets: the headline
pres.addSection({ title: "Result" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Result" });
s.addText("52.8 minutes of training-ready speech, by language", { placeholder: "title" });
const langs = ["Kannada", "Bengali", "Gujarati", "Hindi", "Tamil", "Other (13)"];
s.addChart(pres.charts.BAR, [{ name: "Accepted minutes", labels: langs, values: [18.4, 13.6, 8.1, 6.4, 6.0, 0.3] }], {
  x: 0.6, y: 1.4, w: 8.1, h: 5.4, barDir: "bar", catAxisOrientation: "maxMin", chartColors: [THEME.colors.accent6],
  barGapWidthPct: 45, showValue: true, dataLabelPosition: "outEnd", dataLabelFontSize: 14, dataLabelColor: THEME.colors.dk1,
  dataLabelFormatCode: "0.0", dataLabelFontFace: "+mn-lt", catAxisLabelFontSize: 15, catAxisLabelColor: THEME.colors.dk1,
  catAxisLabelFontFace: "+mn-lt", valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" },
  showLegend: false, showTitle: true, title: "Accepted minutes per language bucket", titleFontSize: 14,
  titleColor: THEME.colors.accent5, titleFontFace: "+mn-lt" });
stat(s, 9.1, 1.5, 3.6, "424 / 932", "all 932 clips checked: 424 accepted · 429 sent to a person · 79 rejected");
stat(s, 9.1, 3.25, 3.6, "112", "speakers across 82 recordings (first 5 min each)");
stat(s, 9.1, 5.0, 3.6, "+36 min", "more in the review queue, ready for a human pass", C.accent2);

// 2b Every bucket
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Result" });
s.addText("Every bucket: where the 853 kept clips went", { placeholder: "title" });
const hdr = ["Bucket", "Accepted clips", "Accepted min", "Review clips", "Review min", "Speakers", "Train min", "Dev min", "Test min"];
const brows = [["Kannada", 103, 18.4, 23, 2.7, 19, 16.5, 1.9, 0.0], ["Bengali", 102, 13.6, 46, 4.7, 18, 8.1, 0.0, 5.4],
  ["Gujarati", 78, 8.1, 93, 7.2, 21, 6.7, 0.0, 1.3], ["Hindi", 56, 6.4, 92, 9.3, 20, 5.9, 0.2, 0.3],
  ["Tamil", 79, 6.0, 116, 10.1, 20, 2.1, 1.3, 2.7], ["English", 0, 0.0, 35, 1.0, 11, 0.0, 0.0, 0.0],
  ["Punjabi, Marathi, Telugu, Urdu", 6, 0.3, 8, 0.2, 12, 0.0, 0.2, 0.0],
  ["Mixes with English (5) + others (3)", 0, 0.0, 16, 0.6, 13, 0.0, 0.0, 0.0],
  ["Total", 424, 52.8, 429, 35.8, "", 39.3, 3.6, 9.7]];
const cellOpt = (i, j) => ({ fontSize: 14, color: C.text1, align: j ? "right" : "left", bold: i === brows.length - 1 || j === 0,
  fill: { color: i === brows.length - 1 ? THEME.colors.lt2 : "FFFFFF" }, border: { type: "solid", pt: 0.75, color: "D8E0E8" }, margin: 0.06 });
s.addTable([hdr.map((h, j) => ({ text: h, options: { fontSize: 12, bold: true, color: C.background1, fill: { color: THEME.colors.accent1 },
    align: j ? "right" : "left", margin: 0.06, border: { type: "solid", pt: 0.75, color: "D8E0E8" } } })),
  ...brows.map((r, i) => r.map((v, j) => ({ text: typeof v === "number" ? (j === 2 || j === 4 || j > 5 ? v.toFixed(1) : String(v)) : v, options: cellOpt(i, j) })))],
  { x: 0.6, y: 1.45, w: 12.1, colW: [3.5, 1.15, 1.1, 1.1, 1.05, 1.0, 1.05, 1.05, 1.1], rowH: 0.42 });
T(s, "18 buckets in all, one per language and per language mix. Train / dev / test is split by speaker, so no voice is in two splits. The 79 rejected clips are left out.",
  { x: 0.6, y: 6.35, w: 12.1, h: 0.6, fontSize: 13, color: C.accent5 });

// 3 Workflow
pres.addSection({ title: "Workflow" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Workflow" });
s.addText("Six steps, each a maker, a checker and a capped judge", { placeholder: "title" });
const steps = [["Clean-up", "single pass"], ["Speaker identification", "judge ≤ 5"], ["Language identification", "judge ≤ 5"],
  ["Transcript", "maker–checker ≤ 3"], ["Language categorization", "single pass"], ["Human review", "ground truth"]];
steps.forEach(([name, tag], i) => {
  const x = 0.6 + i * 2.07;
  card(s, x, 1.9, 1.8, 2.2);
  s.addShape(pres.shapes.OVAL, { x: x + 0.2, y: 2.1, w: 0.55, h: 0.55, fill: { color: C.accent1 }, line: { color: C.accent1 } });
  T(s, String(i + 1), { x: x + 0.2, y: 2.1, w: 0.55, h: 0.55, fontSize: 18, bold: true, color: C.background1, align: "center", valign: "middle" });
  T(s, name, { x: x + 0.15, y: 2.8, w: 1.6, h: 0.75, fontSize: 15, bold: true, color: C.text2 });
  T(s, tag, { x: x + 0.15, y: 3.6, w: 1.6, h: 0.35, fontSize: 12, bold: true, color: i === 5 || tag === "single pass" ? C.accent3 : C.accent2 });
  if (i < 5) T(s, "→", { x: x + 1.8, y: 2.7, w: 0.27, h: 0.5, fontSize: 20, color: C.accent1, align: "center" });
});
card(s, 0.6, 4.6, 12.1, 2.1, "FFF4DE");
T(s, [
  { text: "The judge rule", options: { bold: true, color: C.accent2, breakLine: true } },
  { text: "Maker answers, checker answers, judge decides. On disagreement the next round changes the evidence (wider context, another language, more edge audio, a split at a pause).", options: { breakLine: true } },
  { text: "Rounds are capped (3–5); what is still unsure goes to a human. A disagreement is never auto-accepted.", options: { breakLine: true } },
  { text: "After clean-up, speakers come first, so I can find the language per speaker in a mixed call (e.g. English + Hindi)." },
], { x: 0.9, y: 4.8, w: 11.5, h: 1.8, fontSize: 16, paraSpaceAfter: 6 });

// 3b Why this order
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Workflow" });
s.addText("Why each step is in this order", { placeholder: "title" });
{
  const bd = { type: "solid", pt: 0.75, color: "D8E0E8" };
  const H = t => ({ text: t, options: { fontSize: 14, bold: true, color: C.background1, fill: { color: THEME.colors.accent1 }, margin: 0.08, border: bd } });
  const order = [
    ["1  Clean-up", "First", "Later models are slow and get confused by silence and noise, so those are removed before anything else."],
    ["2  Speaker identification", "Before language", "A clip must hold one voice before it can get one language; in a mixed English + Hindi call each speaker gets their own."],
    ["3  Language identification", "Before transcript", "The transcriber loads one model per language (MMS adapters); with the wrong language it writes confident nonsense."],
    ["4  Transcript", "Before categorization", "Mixes like Hinglish (English words inside Hindi) and a wrong script only show up in the text."],
    ["5  Language categorization", "After transcript", "Step 3 only picks the model from the sound; here the text confirms the language or mix, and only clips that passed the gate are filed."],
    ["6  Human review", "Last", "A person sees only clips still unsure after every automatic check, so review time goes where it is needed; the answer is final."],
  ];
  s.addTable([[H("Step"), H("Where"), H("Why it comes here")],
    ...order.map(([a, b, c], i) => [
      { text: a, options: { fontSize: 14, bold: true, color: THEME.colors.accent1, fill: { color: i % 2 ? "F3F6FA" : "FFFFFF" }, margin: 0.08, border: bd } },
      { text: b, options: { fontSize: 14, bold: true, color: THEME.colors.accent2, fill: { color: i % 2 ? "F3F6FA" : "FFFFFF" }, margin: 0.08, border: bd } },
      { text: c, options: { fontSize: 14, fill: { color: i % 2 ? "F3F6FA" : "FFFFFF" }, margin: 0.08, border: bd } }])],
    { x: 0.6, y: 1.45, w: 12.1, colW: [3.1, 2.2, 6.8], rowH: 0.72, valign: "middle" });
}

// 4 Steps 1-3
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Workflow" });
s.addText("Steps 1–3: clean up, identify speakers, then the language", { placeholder: "title" });
const col3 = [
  ["1  Clean-up", "16 kHz mono; stereo calls split by channel; Silero VAD drops silence and noise.", "Only speech reaches the costly models."],
  ["2  Speaker identification", "ECAPA voice prints, clustered; the judge moves misassigned pieces and merges duplicate speakers. Clips ≤ 15 s, cut between two words.", "Speaker first: in a mixed English + Hindi call, knowing who speaks lets me find the language per speaker."],
  ["3  Language identification", "VoxLingua107 and Whisper vote before transcription. Short turns use their speaker's language. Disagreement → wider context → try each candidate → code-mix check → human.", "A 1-second turn alone is unreliable."],
];
col3.forEach(([h, what, why], i) => {
  const x = 0.6 + i * 4.1;
  card(s, x, 1.5, 3.85, 4.6);
  T(s, h, { x: x + 0.3, y: 1.75, w: 3.3, h: 0.75, fontSize: 19, bold: true, color: C.accent1 });
  T(s, what, { x: x + 0.3, y: 2.55, w: 3.3, h: 2.35, fontSize: 16 });
  T(s, [{ text: "Why: ", options: { bold: true } }, { text: why, options: { italic: true } }], { x: x + 0.3, y: 4.95, w: 3.3, h: 1.05, fontSize: 15, color: C.text2 });
});

// 5 Step 4
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Workflow" });
s.addText("Step 4: transcribe, check, then a quality gate", { placeholder: "title" });
T(s, [
  { text: "Maker: MMS-1b (Indic languages). Checker: Whisper.", options: { bullet: true, breakLine: true } },
  { text: "Retries: more edge audio (never into a neighbour), the second language, a split at a pause.", options: { bullet: true, breakLine: true } },
  { text: "Every flag is written into the manifest as a reason, so a reviewer sees why.", options: { bullet: true } },
], { x: 0.6, y: 1.5, w: 5.6, h: 3.0, fontSize: 16, paraSpaceAfter: 10 });
const gate = [["Wrong text", "maker and checker disagree; low word confidence"], ["Incomplete", "half word at a cut; speech rate too low for the audio"],
  ["Hallucinated", "repeated phrases; stock phrases (\"thanks for watching\"); wrong script"], ["Bad audio", "noise, overlap, music"]];
gate.forEach(([h, d], i) => {
  const y = 1.5 + i * 1.12;
  card(s, 6.6, y, 6.1, 0.95);
  T(s, h, { x: 6.85, y: y + 0.12, w: 1.9, h: 0.7, fontSize: 16, bold: true, color: C.accent4, valign: "middle" });
  T(s, d, { x: 8.75, y: y + 0.12, w: 3.8, h: 0.7, fontSize: 14, valign: "middle" });
});
[["Accept", C.accent3], ["Review", C.accent2], ["Reject", C.accent4]].forEach(([w, col], i) => {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 0.6 + i * 1.9, y: 5.4, w: 1.7, h: 0.7, rectRadius: 0.1, fill: { color: col }, line: { color: col } });
  T(s, w, { x: 0.6 + i * 1.9, y: 5.4, w: 1.7, h: 0.7, fontSize: 17, bold: true, color: C.background1, align: "center", valign: "middle" });
});
T(s, "Gate output for every clip", { x: 0.6, y: 4.95, w: 5.6, h: 0.35, fontSize: 13, color: C.accent5 });

// 6 Steps 5-6
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Workflow" });
s.addText("Steps 5–6: language categorization and human review", { placeholder: "title" });
T(s, [
  { text: "5  Language categorization", options: { bold: true, color: C.accent1, fontSize: 19, breakLine: true } },
  { text: "Folder + manifest per language and per mix (Hinglish, Tanglish, Bengali + Hindi …); 56 metadata fields per clip; train / dev / test split by speaker.", options: { breakLine: true } },
  { text: " ", options: { breakLine: true, fontSize: 8 } },
  { text: "6  Human review", options: { bold: true, color: C.accent1, fontSize: 19, breakLine: true } },
  { text: "Listen, ✓ / ✕, fill in highlighted unsure words, set the language. A native Kannada check caught sister languages read as mixing, loanwords and half words; all fixed.", options: { breakLine: true } },
  { text: " ", options: { breakLine: true, fontSize: 8 } },
  { text: "＋ Check new audio", options: { bold: true, color: C.accent1, fontSize: 19, breakLine: true } },
  { text: "Upload any recording; the pipeline runs on it and returns accept / review / reject per clip, with reasons." },
], { x: 0.6, y: 1.5, w: 4.9, h: 5.2, fontSize: 15, paraSpaceAfter: 6 });
s.addImage({ path: "fig_dashboard.png", x: 5.8, y: 1.55, w: 6.9, h: 6.9 * 600 / 1280, altText: "Curation dashboard overview with the language bucket chart" });
T(s, "Local dashboard: overview, clips, listen & check, mixed language", { x: 5.8, y: 5.4, w: 6.9, h: 0.4, fontSize: 12, color: C.accent5 });

// 6b Check new audio
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Workflow" });
s.addText("Check new audio: upload a recording, get a verdict", { placeholder: "title" });
s.addImage({ path: "fig_upload.png", x: 6.55, y: 1.45, w: 6.15, h: 6.15 * 900 / 1140, altText: "Check new audio tab with the verdict for an uploaded call" });
T(s, [
  { text: "Drop in any call recording (.wav, .mp3, .flac, .ogg) on the dashboard's new tab.", options: { bullet: true, breakLine: true } },
  { text: "The same pipeline runs on it, on this laptop: speakers, language, transcript, gate.", options: { bullet: true, breakLine: true } },
  { text: "Every clip comes back accepted, needs review or rejected, with the reason in plain words and a player.", options: { bullet: true, breakLine: true } },
  { text: "Tested on a 70-second Kannada call: 5 clips, 1 accepted, 4 for review, in 5 min 44 s (most of it loading the models).", options: { bullet: true } },
], { x: 0.6, y: 1.55, w: 5.6, h: 4.6, fontSize: 16, paraSpaceAfter: 12 });
T(s, "Runs locally: the speech models need ~2.5 GB of memory, more than a free web host gives. Audio never leaves the computer.",
  { x: 0.6, y: 6.3, w: 5.6, h: 0.7, fontSize: 12, color: C.accent5 });

// 6c Live site
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Workflow" });
s.addText("Live site: results, buckets and workflow in one page", { placeholder: "title" });
s.addImage({ path: "fig_site.png", x: 0.6, y: 1.45, w: 7.3, h: 7.3 * 872.25 / 1440, altText: "Live site hero: all 932 clips checked" });
s.addImage({ path: "fig_site_buckets.png", x: 8.3, y: 1.45, w: 5.3 * 1250.18 / 1605.6, h: 5.3, altText: "Live site: language chart and every bucket" });
T(s, [{ text: "Open it:  ", options: { color: C.text1 } },
  { text: "asr-curation-pipeline.vercel.app", options: { bold: true, color: C.accent6, hyperlink: { url: "https://asr-curation-pipeline.vercel.app", tooltip: "Open the live site" } } }],
  { x: 0.6, y: 6.05, w: 7.3, h: 0.45, fontSize: 18 });
T(s, "Summary only: no audio or transcript text from the sample recordings is published.", { x: 0.6, y: 6.55, w: 7.3, h: 0.4, fontSize: 12, color: C.accent5 });

// 7 Results & cost
pres.addSection({ title: "Results" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Results" });
s.addText("What the numbers say about cost and quality", { placeholder: "title" });
stat(s, 0.6, 1.6, 3.8, "2.4%", "of clips were rescued by the judge loops");
stat(s, 4.75, 1.6, 3.8, "2.4× faster", "fast mode: 1.3 vs 3.1 ASR runs per clip, no extra bad accepts", C.accent3);
stat(s, 8.9, 1.6, 3.8, "10 of 14", "auto-accepted clips correct by ear (small sample)", C.accent2);
T(s, [
  { text: "Text-only judge + ASR confidence catches 85% of bad clips and flags 12% of good ones: 66% fewer ASR runs than full loops.", options: { bullet: true, breakLine: true } },
  { text: "Sharding across machines gives identical output; one worker peaks at ~2.5 GB RAM on CPU.", options: { bullet: true, breakLine: true } },
  { text: "The 14-clip spot-check is not random; a 2-hour gold set is the honest next measure.", options: { bullet: true } },
], { x: 0.6, y: 3.6, w: 12.1, h: 3.0, fontSize: 17, paraSpaceAfter: 12 });

// 8 Limits & next
s = pres.addSlide({ masterName: "DARK", sectionTitle: "Results" });
s.addText("Limits and next steps", { placeholder: "title" });
T(s, [
  { text: "Clips are cut at ≤ 15 s; forced cuts lost first words. Next: cut only at natural pauses, up to 30 s.", options: { bullet: true, breakLine: true } },
  { text: "Sister languages (Tamil/Telugu, Hindi/Bengali) need a native ear; they are flagged, not guessed.", options: { bullet: true, breakLine: true } },
  { text: "Run on the full 5.5 h, then build a gold set to measure accept precision properly.", options: { bullet: true, breakLine: true } },
  { text: "Live site: asr-curation-pipeline.vercel.app", options: { bullet: true, bold: true, hyperlink: { url: "https://asr-curation-pipeline.vercel.app" } } },
], { x: 0.8, y: 3.9, w: 11.7, h: 2.8, fontSize: 19, color: "EEF3F8", paraSpaceAfter: 12 });

(async () => {
  await pres.writeFile({ fileName: "deck.pptx" });
  await applyTheme("deck.pptx", THEME);
  console.log("wrote deck.pptx");
})();
