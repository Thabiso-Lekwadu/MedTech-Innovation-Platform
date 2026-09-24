// Generic docx builder: node build_docx.js spec.json out.docx
// spec = {title, subtitle, header, meta:[[k,v]], blocks:[[type, ...]]}
const fs = require("fs");
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, AlignmentType, Table, TableRow,
  TableCell, WidthType, BorderStyle, ShadingType, LevelFormat, Header, Footer,
  PageNumber, TableOfContents, PageBreak, TabStopType,
} = require("docx");

const spec = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const out = process.argv[3];
const FONT = "Calibri";
const ACCENT = "1F5C7A";
const CONTENT_W = 9026; // A4 with 1 inch margins

function runs(text, base = {}) {
  // **bold** inline markup
  const parts = String(text).split(/(\*\*[^*]+\*\*)/g).filter(Boolean);
  return parts.map((p) =>
    p.startsWith("**") && p.endsWith("**")
      ? new TextRun({ text: p.slice(2, -2), bold: true, ...base })
      : new TextRun({ text: p, ...base })
  );
}

const border = { style: BorderStyle.SINGLE, size: 4, color: "B7C4CC" };
const borders = { top: border, bottom: border, left: border, right: border };

function table(t) {
  const widths = t.widths.map((w) => Math.round((w / t.widths.reduce((a, b) => a + b, 0)) * CONTENT_W));
  widths[widths.length - 1] += CONTENT_W - widths.reduce((a, b) => a + b, 0);
  const cell = (txt, i, head) =>
    new TableCell({
      borders,
      width: { size: widths[i], type: WidthType.DXA },
      shading: head ? { fill: ACCENT, type: ShadingType.CLEAR, color: "auto" } : undefined,
      margins: { top: 60, bottom: 60, left: 100, right: 100 },
      children: String(txt).split("\n").map((line) =>
        new Paragraph({ spacing: { after: 0 }, children: runs(line, head ? { bold: true, color: "FFFFFF", size: 19 } : { size: 19 }) })
      ),
    });
  const rows = [new TableRow({ tableHeader: true, children: t.header.map((h, i) => cell(h, i, true)) })];
  t.rows.forEach((r) => rows.push(new TableRow({ cantSplit: true, children: r.map((c, i) => cell(c, i, false)) })));
  return new Table({ width: { size: CONTENT_W, type: WidthType.DXA }, columnWidths: widths, rows });
}

const children = [];
// Title block
children.push(new Paragraph({ spacing: { before: 2400, after: 200 }, children: [new TextRun({ text: spec.title, bold: true, size: 52, color: ACCENT })] }));
if (spec.subtitle) children.push(new Paragraph({ spacing: { after: 400 }, children: [new TextRun({ text: spec.subtitle, size: 30, color: "444444" })] }));
children.push(new Paragraph({ border: { bottom: { style: BorderStyle.SINGLE, size: 12, color: ACCENT, space: 1 } }, spacing: { after: 300 }, children: [] }));
(spec.meta || []).forEach(([k, v]) =>
  children.push(new Paragraph({ spacing: { after: 80 }, children: [new TextRun({ text: k + ": ", bold: true }), new TextRun(v)] }))
);
children.push(new Paragraph({ children: [new PageBreak()] }));

let numRef = 0;
const numberingConfigs = [];
for (const b of spec.blocks) {
  const [type, a] = b;
  if (type === "h1") children.push(new Paragraph({ heading: HeadingLevel.HEADING_1, pageBreakBefore: b[2] !== false, children: [new TextRun(a)] }));
  else if (type === "h2") children.push(new Paragraph({ heading: HeadingLevel.HEADING_2, children: [new TextRun(a)] }));
  else if (type === "h3") children.push(new Paragraph({ heading: HeadingLevel.HEADING_3, children: [new TextRun(a)] }));
  else if (type === "p") children.push(new Paragraph({ spacing: { after: 140 }, children: runs(a) }));
  else if (type === "label") children.push(new Paragraph({ spacing: { before: 120, after: 60 }, children: runs(a, { bold: true, color: ACCENT }) }));
  else if (type === "bullets")
    a.forEach((x, i) => children.push(new Paragraph({ numbering: { reference: "bullets", level: 0 }, spacing: { after: i === a.length - 1 ? 160 : 60 }, children: runs(x) })));
  else if (type === "numbered") {
    const ref = "num" + numRef++;
    numberingConfigs.push({ reference: ref, levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 720, hanging: 360 } } } }] });
    a.forEach((x) => children.push(new Paragraph({ numbering: { reference: ref, level: 0 }, spacing: { after: 60 }, children: runs(x) })));
  } else if (type === "table") {
    children.push(table(a));
    children.push(new Paragraph({ spacing: { after: 120 }, children: [] }));
  } else if (type === "callout")
    children.push(new Paragraph({
      spacing: { before: 120, after: 200 },
      shading: { fill: "E8F1F5", type: ShadingType.CLEAR, color: "auto" },
      border: { left: { style: BorderStyle.SINGLE, size: 24, color: ACCENT, space: 8 } },
      indent: { left: 200, right: 200 },
      children: runs(a),
    }));
  else if (type === "toc") {
    children.push(new Paragraph({ heading: HeadingLevel.HEADING_1, pageBreakBefore: false, children: [new TextRun("Contents")] }));
    if (spec.toc_entries) {
      spec.toc_entries.forEach(([t, pg]) => children.push(new Paragraph({ spacing: { after: 60 }, tabStops: [{ type: TabStopType.RIGHT, position: CONTENT_W, leader: "dot" }], children: [
        new TextRun(t + "\t" + pg),
      ] })));
    } else children.push(new TableOfContents("Contents", { hyperlink: true, headingStyleRange: "1-1" }));
  } else if (type === "pagebreak") children.push(new Paragraph({ children: [new PageBreak()] }));
  else throw new Error("unknown block " + type);
}

const doc = new Document({
  creator: spec.author || "Thabiso Lekwadu",
  title: spec.title,
  features: { updateFields: true },
  styles: {
    default: { document: { run: { font: FONT, size: 22 } } },
    paragraphStyles: [
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true, run: { size: 32, bold: true, font: FONT, color: ACCENT }, paragraph: { spacing: { before: 240, after: 200 }, outlineLevel: 0 } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true, run: { size: 26, bold: true, font: FONT, color: "222222" }, paragraph: { spacing: { before: 260, after: 120 }, outlineLevel: 1 } },
      { id: "Heading3", name: "Heading 3", basedOn: "Normal", next: "Normal", quickFormat: true, run: { size: 23, bold: true, font: FONT, color: ACCENT }, paragraph: { spacing: { before: 180, after: 80 }, outlineLevel: 2 } },
    ],
  },
  numbering: {
    config: [
      { reference: "bullets", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 720, hanging: 360 } } } }] },
      ...numberingConfigs,
    ],
  },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1440, right: 1440, bottom: 1440, left: 1440 } } },
    headers: { default: new Header({ children: [new Paragraph({ alignment: AlignmentType.RIGHT, children: [new TextRun({ text: spec.header || spec.title, size: 16, color: "777777" })] })] }) },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [new TextRun({ text: "Page ", size: 16, color: "777777" }), new TextRun({ children: [PageNumber.CURRENT], size: 16, color: "777777" })] })] }) },
    children,
  }],
});

Packer.toBuffer(doc).then((buf) => { fs.writeFileSync(out, buf); console.log("wrote", out); });
