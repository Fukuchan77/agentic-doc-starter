export interface MakePdfOptions {
  readonly pages?: number;
  readonly text?: string;
}

function escapePdfText(input: string): string {
  return input.replace(/\\/g, "\\\\").replace(/\(/g, "\\(").replace(/\)/g, "\\)");
}

/**
 * Generates a minimal valid PDF 1.4 buffer in memory with 1..3 pages and
 * optional ASCII text drawn with the standard Helvetica Type1 font.
 */
export function makePdf(options: MakePdfOptions = {}): Uint8Array {
  const pageCount = Math.max(1, Math.min(3, Math.trunc(options.pages ?? 1)));
  const rawText = options.text ?? "";

  const objects: string[] = [];
  // 1: Catalog, 2: Pages, 3: Font
  const pageObjectIds: number[] = [];
  for (let i = 0; i < pageCount; i++) {
    pageObjectIds.push(4 + i * 2);
  }

  objects.push("1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n");
  objects.push(
    `2 0 obj\n<< /Type /Pages /Kids [${pageObjectIds.map((id) => `${id} 0 R`).join(" ")}] /Count ${pageCount} >>\nendobj\n`,
  );
  objects.push("3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n");

  for (let i = 0; i < pageCount; i++) {
    const pageId = 4 + i * 2;
    const contentId = pageId + 1;
    const pageText = rawText.length > 0 ? (i === 0 ? rawText : `${rawText} page ${i + 1}`) : "";
    const stream =
      pageText.length > 0 ? `BT\n/F1 12 Tf\n72 720 Td\n(${escapePdfText(pageText)}) Tj\nET\n` : "";
    const streamBytes = Buffer.byteLength(stream, "utf8");

    objects.push(
      `${pageId} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents ${contentId} 0 R >>\nendobj\n`,
    );
    objects.push(
      `${contentId} 0 obj\n<< /Length ${streamBytes} >>\nstream\n${stream}endstream\nendobj\n`,
    );
  }

  const header = "%PDF-1.4\n";
  const parts: string[] = [header];
  const offsets: number[] = [0];
  let cursor = Buffer.byteLength(header, "utf8");

  for (const obj of objects) {
    offsets.push(cursor);
    parts.push(obj);
    cursor += Buffer.byteLength(obj, "utf8");
  }

  const xrefOffset = cursor;
  parts.push(`xref\n0 ${objects.length + 1}\n`);
  parts.push("0000000000 65535 f \n");
  for (let i = 1; i <= objects.length; i++) {
    const off = offsets[i] ?? 0;
    parts.push(`${String(off).padStart(10, "0")} 00000 n \n`);
  }

  parts.push(
    `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`,
  );

  return new Uint8Array(Buffer.from(parts.join(""), "utf8"));
}
