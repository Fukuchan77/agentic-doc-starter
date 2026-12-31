#!/usr/bin/env bash
# Host prerequisites for PDF parsing. Docling shells out to the tesseract binary.
set -euo pipefail

if [ "${DOCLING_OCR_ENGINE:-tesseract}" != "tesseract" ]; then
  echo "OK [prereqs]: OCR engine is ${DOCLING_OCR_ENGINE}; Tesseract is not required."
  exit 0
fi

hint="Linux: sudo apt-get install -y tesseract-ocr tesseract-ocr-jpn tesseract-ocr-eng / macOS: brew install tesseract tesseract-lang"

if ! command -v tesseract >/dev/null 2>&1; then
  echo "NG [prereqs]: tesseract is not installed. ${hint}" >&2
  exit 1
fi

installed="$(tesseract --list-langs 2>&1)"
IFS=',' read -ra langs <<<"${DOCLING_OCR_LANG:-jpn,eng}"
for lang in "${langs[@]}"; do
  if ! grep -qx "${lang}" <<<"${installed}"; then
    echo "NG [prereqs]: Tesseract language '${lang}' is missing. ${hint}" >&2
    exit 1
  fi
done
echo "OK [prereqs]: tesseract with ${DOCLING_OCR_LANG:-jpn,eng}."
