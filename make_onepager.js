// One-pager, short version: links first, four headline numbers, workflow, six steps (what + why),
// language buckets, two screenshots.
const fs = require("fs");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType, BorderStyle, ShadingType,
  AlignmentType, LevelFormat, ImageRun, ExternalHyperlink,
} = require("docx");

const FONT = "Arial", BODY = 19; // 9.5 pt
const W = 11906 - 2 * 720;       // A4 width minus 0.5" margins
const ACCENT = "1F4E79", MUTED = "5B6773", LINK = "2E6DB4";
const URL = { site: "https://asr-curation-pipeline.vercel.app",
  deck: "https://drive.google.com/file/d/1x7UaZquLHpxD6kJGhQxrcOjDHWwRvNWT/view?usp=sharing",
  code: "https://github.com/agneshmp07/asr-curation-pipeline" };

const run = (t, o = {}) => new TextRun({ text: t, font: FONT, size: BODY, ...o });
const rich = (s, o = {}) => s.split(/(\*\*[^*]+\*\*|_[^_]+_)/).filter(Boolean).map(p =>
  p.startsWith("**") ? run(p.slice(2, -2), { bold: true, ...o }) :
  p.length > 2 && p.startsWith("_") && p.endsWith("_") ? run(p.slice(1, -1), { italics: true, color: MUTED, ...o }) : run(p, o));
const bul = s => new Paragraph({ numbering: { reference: "b", level: 0 }, spacing: { after: 30 }, children: rich(s, { size: 18 }) });
const step = s => new Paragraph({ numbering: { reference: "n", level: 0 }, spacing: { after: 40 }, children: rich(s) });
const head = t => new Paragraph({
  spacing: { before: 80, after: 50 }, keepNext: true,
  border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: ACCENT, space: 1 } },
  children: [run(t, { bold: true, size: 21, color: ACCENT })],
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
  borders: { top: white, bottom: white, left: white, right: white }, margins: { top: 50, bottom: 50, left: 140, right: 100 },
  children: [new Paragraph({ children: [run(big, { bold: true, size: 28, color })] }),
             new Paragraph({ children: [run(small, { size: 17, color: MUTED })] })] });
const stats = new Table({ width: { size: statW * 4, type: WidthType.DXA }, columnWidths: [statW, statW, statW, statW],
  rows: [new TableRow({ children: [
    stat("932", "clips, all checked (82 calls, 112 speakers)", ACCENT),
    stat("424", "accepted · 52.8 min training-ready", "1F8A4C"),
    stat("429", "sent to a person, with the reason", "B07500"),
    stat("2.4×", "faster in fast mode, no extra bad accepts", ACCENT)] })] });


// six steps as a table: step | what I did | why | why in this order
const CW = [1700, 3500, 2150, W - 7350];
const hdrFill = { type: ShadingType.CLEAR, fill: ACCENT, color: "auto" };
const line = { style: BorderStyle.SINGLE, size: 4, color: "D5DDE6" };
const cellBorders = { top: line, bottom: line, left: none, right: none };
const cell = (kids, i, fill) => new TableCell({ width: { size: CW[i], type: WidthType.DXA }, borders: cellBorders,
  shading: fill ? { type: ShadingType.CLEAR, fill, color: "auto" } : undefined,
  margins: { top: 45, bottom: 45, left: 80, right: 80 }, children: kids });
const P = (s, o = {}) => new Paragraph({ children: rich(s, { size: 17, ...o }) });
const hdr = new TableRow({ tableHeader: true, children: ["Step", "What I did", "Why", "Why in this order"].map((t, i) =>
  new TableCell({ width: { size: CW[i], type: WidthType.DXA }, borders: cellBorders, shading: hdrFill,
    margins: { top: 45, bottom: 45, left: 80, right: 80 }, children: [P(t, { bold: true, color: "FFFFFF" })] })) });
const S = (n, name, loop, what, why, order) => new TableRow({ cantSplit: true, children: [
  cell([P(`**${n}. ${name}**`, { color: ACCENT }), P(loop, { size: 15, color: MUTED })], 0, "F3F6FA"),
  cell([P(what)], 1), cell([P(why, { italics: true, color: MUTED })], 2), cell([P(order)], 3, "FBF6EC")] });
const steps = new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: CW, rows: [hdr,
  S(1, "Clean-up", "single pass", "Resample to 16 kHz, split stereo calls by channel, remove silence and noise (Silero VAD).", "Only speech reaches the costly models.",
    "**First:** later models are slow and confused by silence and noise, so those go first."),
  S(2, "Speaker identification", "diarization · judge\u00a0≤\u00a05", "ECAPA voice prints clustered; a judge fixes wrong assignments; clips ≤\u00a015\u00a0s, cut between words.", "Training needs single-speaker clips.",
    "**Before language:** one voice per clip first, so each speaker in a mixed English + Hindi call gets their own language."),
  S(3, "Language identification", "before ASR · judge\u00a0≤\u00a05", "VoxLingua107 and Whisper vote from the sound; short turns take their speaker's language.", "A 1 s turn alone is unreliable.",
    "**Before transcript:** the transcriber loads one model per language (MMS); the wrong one writes nonsense."),
  S(4, "Transcript", "maker–checker\u00a0≤\u00a03", "MMS-1b writes, Whisper checks. A gate tests agreement, confidence, script, speech rate, repetition, half words → accept / review / reject + reason.", "No bad text enters training silently.",
    "**Before categorization:** mixes like Hinglish and a wrong script only show in the text."),
  S(5, "Language categorization", "single pass", "Folder + manifest per language and mix (18 buckets, 56 fields per clip); train/dev/test split by speaker.", "Usable minutes per language; no voice in both train and test.",
    "**After transcript:** step 3 picks the model from sound; here the text confirms the language or mix, and only passed clips are filed."),
  S(6, "Human review", "ground truth", "Dashboard: listen, ✓ / ✕, fix unsure words; the answer overrides every model.", "A native ear caught loanwords and sister-language mix-ups.",
    "**Last:** a person sees only clips still unsure after every automatic check; the answer is final."),
] });

// links: plain text, not clickable
const linkBox = new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: [W], rows: [new TableRow({ children: [
  new TableCell({ width: { size: W, type: WidthType.DXA }, borders: noBorders, shading: { type: ShadingType.CLEAR, fill: "EEF3F8", color: "auto" },
    margins: { top: 80, bottom: 80, left: 160, right: 160 }, children: [
      new Paragraph({ spacing: { after: 30 }, children: [run("Live site:  ", { bold: true }), run("https://asr-curation-pipeline.vercel.app", { color: ACCENT })] }),
      new Paragraph({ children: [run("Deck (Google Drive):  ", { bold: true }), run("https://drive.google.com/file/d/1x7UaZquLHpxD6kJGhQxrcOjDHWwRvNWT/view", { color: ACCENT })] })] })] })] });
const gap = (n = 80) => new Paragraph({ spacing: { after: n }, children: [] });

// two screenshots
const half = Math.floor(W / 2);
const shot = (file, cap, side) => new TableCell({ width: { size: half, type: WidthType.DXA }, borders: noBorders,
  margins: side === "L" ? { right: 100 } : { left: 100 },
  children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [img(file, (half - 100) / 1440 * 0.52)] }),
             new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 30 }, children: rich(cap, { size: 17, color: MUTED }) })] });
const shots = new Table({ width: { size: half * 2, type: WidthType.DXA }, columnWidths: [half, half], rows: [new TableRow({ children: [
  shot("fig_site.png", "**Live site:** results and every language bucket", "L"),
  shot("fig_upload_top.png", "**Check new audio:** upload a call, get a verdict per clip", "R")] })] });

const doc = new Document({
  numbering: { config: [{ reference: "b", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 280, hanging: 200 } } } }] }] },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 620, bottom: 560, left: 720, right: 720 } } },
    children: [
      new Paragraph({ spacing: { after: 20 }, children: [run("Multilingual ASR Dataset Curation Pipeline", { bold: true, size: 32, color: ACCENT })] }),
      new Paragraph({ spacing: { after: 100 }, children: [run("Gnani.ai intern task · 22 December 2026", { size: 17, color: MUTED })] }),
      new Paragraph({ spacing: { after: 100 }, children: rich(
        "I built a pipeline that turns raw multilingual call audio into **speaker-wise, language-tagged clips with checked transcripts**. In every step a **maker** (a model) is checked by a **checker** (an independent signal) and a **judge** with capped rounds; whatever stays unsure goes to a **person**.") }),
      linkBox, gap(),
      stats,
      head("Workflow: what I did, and why each step is in this order"),
      figure("fig_workflow.png", W / 1440 * 0.84, 30),
      steps,
      head("What I added beyond the brief"),
      bul("**Fast mode:** the loops rescued only 2.4% of clips, so I made a mode 2.4× faster (no extra bad accepts) + sharding."),
      bul("**Tools:** a review dashboard, a mixed-language spotter, and \u201cCheck new audio\u201d (a verdict per clip for any upload)."),
      head("Result: training-ready speech per language"),
      figure("fig_buckets.png", W / 1440 * 0.56, 10),
      head("Live site and dashboard"),
      shots,
      new Paragraph({ spacing: { before: 60 }, children: rich(
        "_Sample: first 5 min of 82 recordings (1.7 h). Spot-check by ear: 10 of 14 auto-accepts correct. Audio and transcripts stay local._", { size: 17 }) }),
    ],
  }],
});
Packer.toBuffer(doc).then(b => { fs.writeFileSync(process.argv[2], b); console.log("wrote", process.argv[2]); });
