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
  deck: "https://drive.google.com/file/d/16eqZlyabASGDPIXuYmuz8dJnPVBv2JOP/view?usp=sharing",
  code: "https://github.com/agneshmp07/asr-curation-pipeline" };

const run = (t, o = {}) => new TextRun({ text: t, font: FONT, size: BODY, ...o });
const rich = (s, o = {}) => s.split(/(\*\*[^*]+\*\*|_[^_]+_)/).filter(Boolean).map(p =>
  p.startsWith("**") ? run(p.slice(2, -2), { bold: true, ...o }) :
  p.length > 2 && p.startsWith("_") && p.endsWith("_") ? run(p.slice(1, -1), { italics: true, color: MUTED, ...o }) : run(p, o));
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

// two screenshots
const half = Math.floor(W / 2);
const shot = (file, cap, side) => new TableCell({ width: { size: half, type: WidthType.DXA }, borders: noBorders,
  margins: side === "L" ? { right: 100 } : { left: 100 },
  children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [img(file, (half - 100) / 1440 * 0.86)] }),
             new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 30 }, children: rich(cap, { size: 17, color: MUTED }) })] });
const shots = new Table({ width: { size: half * 2, type: WidthType.DXA }, columnWidths: [half, half], rows: [new TableRow({ children: [
  shot("fig_site.png", "**Live site:** results, every bucket, the six steps", "L"),
  shot("fig_upload_top.png", "**Check new audio:** upload a call, get a verdict per clip", "R")] })] });

const doc = new Document({
  numbering: { config: [{ reference: "n", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT,
    style: { paragraph: { indent: { left: 300, hanging: 300 } }, run: { bold: true, color: ACCENT, font: FONT, size: BODY } } }] }] },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 860, bottom: 760, left: 1008, right: 1008 } } },
    children: [
      new Paragraph({ spacing: { after: 20 }, children: [run("Multilingual ASR Dataset Curation Pipeline", { bold: true, size: 32, color: ACCENT })] }),
      new Paragraph({ spacing: { after: 80 }, children: [run("Gnani.ai intern task · 22 December 2026", { size: 17, color: MUTED })] }),
      new Paragraph({ spacing: { after: 100 }, children: [
        run("Live site ", { bold: true }), link("asr-curation-pipeline.vercel.app", URL.site),
        run("     Deck ", { bold: true }), link("Google Drive", URL.deck),
        run("     Code ", { bold: true }), link("GitHub", URL.code)] }),
      new Paragraph({ spacing: { after: 90 }, children: rich(
        "Turns raw multilingual call audio into **speaker-wise, language-tagged clips with checked transcripts**. Every step has a **maker** (a model), a **checker** (an independent signal) and a **judge** with capped rounds; whatever stays unsure goes to a **person**.") }),
      stats,
      new Paragraph({ spacing: { after: 60 }, children: [] }),
      figure("fig_workflow.png", W / 1440),
      head("Six steps: what we did and why"),
      step("**Clean-up.** 16 kHz, stereo split by channel, silence and noise removed (Silero VAD). _Why: only speech reaches the costly models._"),
      step("**Speakers** (judge ≤ 5). Voice prints (ECAPA) clustered; the judge fixes wrong assignments; clips ≤ 15 s, cut between words. _Why: training needs single-speaker clips._"),
      step("**Language, before transcription** (judge ≤ 5). VoxLingua107 and Whisper vote; short turns take the speaker's language; unresolved → person. _Why: the wrong language gives a wrong transcript._"),
      step("**Transcription** (maker–checker ≤ 3). MMS-1b writes, Whisper checks; a gate tests agreement, confidence, script, speech rate, repetition and half words → accept / review / reject with a reason. _Why: no bad text enters training silently._"),
      step("**Language buckets.** Folder + manifest per language and per mix (18 buckets, 56 fields per clip); train / dev / test split by speaker. _Why: no voice in both train and test._"),
      step("**Human review.** Dashboard: listen, ✓ / ✕, fix unsure words; the answer overrides every model. _Why: a native ear caught loanwords and sister-language mix-ups._"),
      figure("fig_buckets.png", W / 1440 * 0.8, 30),
      head("Live site and dashboard"),
      shots,
      new Paragraph({ spacing: { before: 60 }, children: rich(
        "_Sample: first 5 min of 82 recordings (1.7 h). Spot-check by ear: 10 of 14 auto-accepted clips correct (small sample). Audio and transcripts stay local; the site shows summaries only._", { size: 17 }) }),
    ],
  }],
});
Packer.toBuffer(doc).then(b => { fs.writeFileSync(process.argv[2], b); console.log("wrote", process.argv[2]); });
