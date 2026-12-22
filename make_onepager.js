// One-pager, structured as Chetan asked: workflow, six steps (what + why), language-bucket graph,
// then the pipeline link and a dashboard screenshot under their own heading.
const fs = require("fs");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType, BorderStyle,
  AlignmentType, LevelFormat, ImageRun, ExternalHyperlink,
} = require("docx");

const FONT = "Arial", BODY = 22; // 11 pt
const W = 11906 - 2 * 1008;      // A4 width minus 0.7" margins
const ACCENT = "1F4E79";

const run = (t, o = {}) => new TextRun({ text: t, font: FONT, size: BODY, ...o });
const rich = (s, o = {}) => s.split(/(\*\*[^*]+\*\*|_[^_]+_)/).filter(Boolean).map(p =>
  p.startsWith("**") ? run(p.slice(2, -2), { bold: true, ...o }) :
  p.length > 2 && p.startsWith("_") && p.endsWith("_") ? run(p.slice(1, -1), { italics: true, color: "444444", ...o }) : run(p, o));
const para = (s, after = 50) => new Paragraph({ spacing: { after }, children: rich(s) });
const bullet = s => new Paragraph({ numbering: { reference: "b", level: 0 }, spacing: { after: 30 }, children: rich(s) });
const step = s => new Paragraph({ numbering: { reference: "n", level: 0 }, spacing: { after: 35 }, children: rich(s) });
const head = t => new Paragraph({
  spacing: { before: 100, after: 50 }, keepNext: true,
  border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: ACCENT, space: 1 } },
  children: [run(t, { bold: true, size: 22, color: ACCENT })],
});
const img = (file, wIn) => {
  const buf = fs.readFileSync(file);
  const w = buf.readUInt32BE(16), h = buf.readUInt32BE(20); // PNG header
  const wPx = wIn * 96;
  return new ImageRun({ type: "png", data: buf, transformation: { width: wPx, height: wPx * h / w } });
};
const figure = (file, wIn, after = 40) => new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after }, children: [img(file, wIn)] });

const none = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };
const noBorders = { top: none, bottom: none, left: none, right: none };
const link = (label, url) => new ExternalHyperlink({ link: url, children: [run(label, { color: "2E6DB4", underline: {} })] });
const links = new Paragraph({ spacing: { after: 60 }, children: [
  run("Live site: ", { bold: true }), link("asr-curation-pipeline.vercel.app", "https://asr-curation-pipeline.vercel.app"),
  run("   ·   Deck: ", { bold: true }), link("Google Drive", "https://drive.google.com/file/d/16eqZlyabASGDPIXuYmuz8dJnPVBv2JOP/view?usp=sharing"),
  run("   ·   Code: ", { bold: true }), link("GitHub", "https://github.com/agneshmp07/asr-curation-pipeline")] });
const half = Math.floor(W / 2);
const shot = (file, cap, align) => new TableCell({ width: { size: half, type: WidthType.DXA }, borders: noBorders,
  margins: align === "L" ? { right: 100 } : { left: 100 },
  children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [img(file, (half - 100) / 1440 * 0.84)] }),
             new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 30 }, children: [run(cap, { size: 17, color: "666666" })] })] });
const shots = new Table({ width: { size: half * 2, type: WidthType.DXA }, columnWidths: [half, half], rows: [new TableRow({ children: [
  shot("fig_site.png", "Live site: all 932 clips checked, every bucket, the six steps", "L"),
  shot("fig_upload_top.png", "Check new audio (local dashboard): upload a call, get a verdict per clip", "R")] })] });

const doc = new Document({
  numbering: { config: [
    { reference: "b", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT,
      style: { paragraph: { indent: { left: 280, hanging: 200 } } } }] },
    { reference: "n", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT,
      style: { paragraph: { indent: { left: 300, hanging: 300 } }, run: { bold: true, color: ACCENT, font: FONT, size: BODY } } }] },
  ] },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 900, bottom: 800, left: 1008, right: 1008 } } },
    children: [
      new Paragraph({ spacing: { after: 10 }, children: [run("Multilingual ASR Dataset Curation Pipeline", { bold: true, size: 30, color: ACCENT })] }),
      new Paragraph({ spacing: { after: 70 }, children: [run("Gnani.ai intern task · one-pager · 22 December 2026", { size: 17, color: "666666" })] }),
      para("Turns unlabelled multilingual conversation audio into **validated, speaker-wise, language-tagged clips** for ASR training. Each step: a **maker** (model), a **checker** (independent signal), a **judge** (capped rounds), then a **human**, whose answer is ground truth.", 40),
      figure("fig_workflow.png", W / 1440),
      head("The six steps – what we did and why"),
      step("**Clean-up.** 16 kHz; stereo calls split by channel; silence and noise dropped (Silero VAD). _Why: only speech reaches the costly models._"),
      step("**Speakers (judge ≤ 5).** Voice fingerprints (ECAPA) clustered; the judge moves misassigned pieces and merges duplicate speakers. Clips ≤ 15 s, cut between two words. _Why: ASR training needs short single-speaker clips; a cut inside a word lost the first word._"),
      step("**Language ID, before transcription (judge ≤ 5).** VoxLingua107 and Whisper vote; short turns use their speaker's language; on disagreement: wider context → try each candidate → code-mix check → human. _Why: a 1 s turn alone is unreliable._"),
      step("**Transcription, maker–checker (≤ 3).** MMS-1b writes, Whisper checks. Gate: agreement, confidence, script, speech rate, repetition, invented phrases, half words, noise → accept / review / reject with reasons. _Why: no wrong, partial or invented text enters training silently._"),
      step("**Language buckets.** Folder + manifest per language and per mix (Hinglish, Tanglish, Bengali + Hindi …); 56 metadata fields per clip; train/dev/test split by speaker. _Why: usable minutes per language, and no voice in both train and test._"),
      step("**Human review.** Dashboard: listen, ✓/✕, fill in highlighted unsure words, set the language. _Why: a native Kannada check caught what models missed (sister languages read as mixing, loanwords, half words); all fixed._"),
      figure("fig_buckets.png", W / 1440 * 0.78, 20),
      head("Results and cost (measured on the sample)"),
      bullet("82 recordings, first 5 min each (1.7 h) → 932 clips, 112 speakers. **All 932 were checked**: **424 accepted (52.8 min)**, 429 need a person, 79 rejected. By ear: **10 of 14** auto-accepted clips correct (small sample; a gold set is next)."),
      bullet("Loops rescued only **2.4%** of clips → **fast mode** (transcribe once, text judge, checker only before accepting): **2.4× faster**, no extra bad accepts; sharding across machines gives identical output."),
      head("Links and screenshots"),
      links,
      shots,
    ],
  }],
});
Packer.toBuffer(doc).then(b => { fs.writeFileSync(process.argv[2], b); console.log("wrote", process.argv[2]); });
