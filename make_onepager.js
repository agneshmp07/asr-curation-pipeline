// One-pager, short version: links first, four headline numbers, workflow, six steps (what + why),
// language buckets, two screenshots.
const fs = require("fs");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType, BorderStyle, ShadingType,
  AlignmentType, LevelFormat, ImageRun, ExternalHyperlink,
} = require("docx");

const FONT = "Arial", BODY = 21; // 10.5 pt
const W = 11906 - 2 * 1008;      // A4 width minus 0.7" margins
const ACCENT = "1F4E79", MUTED = "5B6773", LINK = "2E6DB4";
const URL = { site: "https://asr-curation-pipeline.vercel.app",
  deck: "https://drive.google.com/file/d/1kUw9B8aqiWYHbb6K46L3487tz5IS0rBr/view?usp=sharing",
  code: "https://github.com/agneshmp07/asr-curation-pipeline" };

const run = (t, o = {}) => new TextRun({ text: t, font: FONT, size: BODY, ...o });
const rich = (s, o = {}) => s.split(/(\*\*[^*]+\*\*|_[^_]+_)/).filter(Boolean).map(p =>
  p.startsWith("**") ? run(p.slice(2, -2), { bold: true, ...o }) :
  p.length > 2 && p.startsWith("_") && p.endsWith("_") ? run(p.slice(1, -1), { italics: true, color: MUTED, ...o }) : run(p, o));
const bul = s => new Paragraph({ numbering: { reference: "b", level: 0 }, spacing: { after: 30 }, children: rich(s, { size: 19 }) });
const step = s => new Paragraph({ numbering: { reference: "n", level: 0 }, spacing: { after: 40 }, children: rich(s) });
const head = t => new Paragraph({
  spacing: { before: 110, after: 60 }, keepNext: true,
  border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: ACCENT, space: 1 } },
  children: [run(t, { bold: true, size: 22, color: ACCENT })],
});
const img = (file, wIn) => {
  const buf = fs.readFileSync(file);
  const w = buf.readUInt32BE(16), h = buf.readUInt32BE(20); // PNG header
  return new ImageRun({ type: "png", data: buf, transformation: { width: wIn * 96, height: wIn * 96 * h / w } });
};
const figure = (file, wIn, after = 40) => new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after }, children: [img(file, wIn)] });
const link = (label, url) => new ExternalHyperlink({ link: url, children: [run(label, { color: LINK, underline: {}, bold: true })] });

const none = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };
const noBorders = { top: none, bottom: none, left: none, right: none };
const white = { style: BorderStyle.SINGLE, size: 24, color: "FFFFFF" };

// four headline numbers
const statW = Math.floor(W / 4);
const stat = (big, small, color) => new TableCell({
  width: { size: statW, type: WidthType.DXA }, shading: { type: ShadingType.CLEAR, fill: "EEF3F8", color: "auto" },
  borders: { top: white, bottom: white, left: white, right: white }, margins: { top: 80, bottom: 80, left: 140, right: 100 },
  children: [new Paragraph({ children: [run(big, { bold: true, size: 34, color })] }),
             new Paragraph({ children: [run(small, { size: 17, color: MUTED })] })] });
const stats = new Table({ width: { size: statW * 4, type: WidthType.DXA }, columnWidths: [statW, statW, statW, statW],
  rows: [new TableRow({ children: [
    stat("932", "clips, all checked (82 calls, 112 speakers)", ACCENT),
    stat("424", "accepted · 52.8 min training-ready", "1F8A4C"),
    stat("429", "sent to a person, with the reason", "B07500"),
    stat("2.4×", "faster in fast mode, no extra bad accepts", ACCENT)] })] });


// six steps as a table: step | what we did | why
const CW = [2000, 4800, W - 6800];
const hdrFill = { type: ShadingType.CLEAR, fill: ACCENT, color: "auto" };
const line = { style: BorderStyle.SINGLE, size: 4, color: "D5DDE6" };
const cellBorders = { top: line, bottom: line, left: none, right: none };
const cell = (kids, i, fill) => new TableCell({ width: { size: CW[i], type: WidthType.DXA }, borders: cellBorders,
  shading: fill ? { type: ShadingType.CLEAR, fill, color: "auto" } : undefined,
  margins: { top: 50, bottom: 50, left: 90, right: 90 }, children: kids });
const P = (s, o = {}) => new Paragraph({ children: rich(s, { size: 19, ...o }) });
const hdr = new TableRow({ tableHeader: true, children: ["Step", "What I did", "Why"].map((t, i) =>
  new TableCell({ width: { size: CW[i], type: WidthType.DXA }, borders: cellBorders, shading: hdrFill,
    margins: { top: 50, bottom: 50, left: 90, right: 90 }, children: [P(t, { bold: true, color: "FFFFFF" })] })) });
const S = (n, name, loop, what, why) => new TableRow({ cantSplit: true, children: [
  cell([P(`**${n}. ${name}**`, { color: ACCENT }), P(loop, { size: 16, color: MUTED })], 0, "F3F6FA"),
  cell([P(what)], 1), cell([P(why, { italics: true, color: MUTED })], 2)] });
const steps = new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: CW, rows: [hdr,
  S(1, "Speaker ID", "diarization · judge\u00a0≤\u00a05", "Clean-up (16 kHz, stereo split by channel, silence and noise removed with Silero VAD), then voice prints (ECAPA) clustered; a judge fixes wrong assignments; clips ≤\u00a015\u00a0s, cut between words.", "Speaker first, so language is found per speaker in mixed calls (e.g. English + Hindi)."),
  S(2, "Language ID", "before ASR · judge\u00a0≤\u00a05", "VoxLingua107 and Whisper vote; short turns take their speaker's language; unresolved cases go to a person.", "The wrong language gives a wrong transcript; a 1 s turn alone is unreliable."),
  S(3, "Transcript", "maker–checker\u00a0≤\u00a03", "MMS-1b writes, Whisper checks. A gate tests agreement, confidence, script, speech rate, repetition and half words → accept / review / reject + reason.", "No bad text enters training silently."),
  S(4, "Language categorization", "single pass", "Folder + manifest per language and per mix (18 buckets, 56 fields per clip); train / dev / test split by speaker.", "Usable minutes per language; no voice in both train and test."),
  S(5, "Human review", "ground truth", "Dashboard: listen, ✓ / ✕, fix unsure words; the answer overrides every model.", "A native ear caught loanwords and sister-language mix-ups."),
] });

// links: plain text, not clickable
const linkBox = new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: [W], rows: [new TableRow({ children: [
  new TableCell({ width: { size: W, type: WidthType.DXA }, borders: noBorders, shading: { type: ShadingType.CLEAR, fill: "EEF3F8", color: "auto" },
    margins: { top: 80, bottom: 80, left: 160, right: 160 }, children: [
      new Paragraph({ spacing: { after: 30 }, children: [run("Live site:  ", { bold: true }), run("https://asr-curation-pipeline.vercel.app", { color: ACCENT })] }),
      new Paragraph({ children: [run("Deck (Google Drive):  ", { bold: true }), run("https://drive.google.com/file/d/1kUw9B8aqiWYHbb6K46L3487tz5IS0rBr/view", { color: ACCENT })] })] })] })] });
const gap = (n = 80) => new Paragraph({ spacing: { after: n }, children: [] });

// two screenshots
const half = Math.floor(W / 2);
const shot = (file, cap, side) => new TableCell({ width: { size: half, type: WidthType.DXA }, borders: noBorders,
  margins: side === "L" ? { right: 100 } : { left: 100 },
  children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [img(file, (half - 100) / 1440 * 0.64)] }),
             new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 30 }, children: rich(cap, { size: 17, color: MUTED }) })] });
const shots = new Table({ width: { size: half * 2, type: WidthType.DXA }, columnWidths: [half, half], rows: [new TableRow({ children: [
  shot("fig_site.png", "**Live site:** results and every language bucket", "L"),
  shot("fig_upload_top.png", "**Check new audio:** upload a call, get a verdict per clip", "R")] })] });

const doc = new Document({
  numbering: { config: [{ reference: "b", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 280, hanging: 200 } } } }] }] },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 820, bottom: 700, left: 1008, right: 1008 } } },
    children: [
      new Paragraph({ spacing: { after: 20 }, children: [run("Multilingual ASR Dataset Curation Pipeline", { bold: true, size: 32, color: ACCENT })] }),
      new Paragraph({ spacing: { after: 100 }, children: [run("Gnani.ai intern task · 22 December 2026", { size: 17, color: MUTED })] }),
      new Paragraph({ spacing: { after: 100 }, children: rich(
        "I built a pipeline that turns raw multilingual call audio into **speaker-wise, language-tagged clips with checked transcripts**. In every step a **maker** (a model) is checked by a **checker** (an independent signal) and a **judge** with capped rounds; whatever stays unsure goes to a **person**.") }),
      linkBox, gap(),
      stats,
      head("Workflow: five steps, what I did and why"),
      steps,
      new Paragraph({ spacing: { before: 40 }, children: rich("**Judge rule:** maker → checker → judge; a disagreement triggers a new round with new evidence; rounds are capped, then a person decides.", { size: 17, color: MUTED }) }),
      head("What I added beyond the brief"),
      bul("**Measured the loops, then sped them up:** they rescued only 2.4% of clips, so I built a fast mode, 2.4× faster with no extra bad accepts, plus sharding across machines."),
      bul("**Built the tools around it:** a review dashboard, a mixed-language spotter, and \u201cCheck new audio\u201d, which gives any uploaded call a verdict per clip."),
      head("Result: training-ready speech per language"),
      figure("fig_buckets.png", W / 1440 * 0.62, 10),
      head("Live site and dashboard"),
      shots,
      new Paragraph({ spacing: { before: 60 }, children: rich(
        "_Sample: first 5 min of 82 recordings (1.7 h). Spot-check by ear: 10 of 14 auto-accepted clips correct (small sample). Audio and transcripts stay local; the site shows summaries only._", { size: 17 }) }),
    ],
  }],
});
Packer.toBuffer(doc).then(b => { fs.writeFileSync(process.argv[2], b); console.log("wrote", process.argv[2]); });
