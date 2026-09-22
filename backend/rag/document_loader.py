"""
Belge Yükleyici - PDF, DOCX, TXT dosyalarını işler ve chunk'lara böler.
"""
import os
import re
from typing import List, Dict, Optional
from pypdf import PdfReader
from docx import Document
from config import settings


class DocumentLoader:
    """Akademik belgeleri yükler, metadata çıkarır ve chunk'lara böler."""

    def __init__(self):
        self.chunk_size = settings.CHUNK_SIZE
        self.chunk_overlap = settings.CHUNK_OVERLAP

    def load_file(self, file_path: str) -> Dict:
        """Dosya tipine göre yükleme yapar."""
        ext = os.path.splitext(file_path)[1].lower()

        if ext == ".pdf":
            return self._load_pdf(file_path)
        elif ext == ".docx":
            return self._load_docx(file_path)
        elif ext in (".txt", ".md", ".markdown"):
            return self._load_txt(file_path)
        else:
            raise ValueError(f"Desteklenmeyen dosya formatı: {ext}")

    def _load_pdf(self, path: str) -> Dict:
        """PDF dosyasını yükler ve sayfa bazlı metin çıkarır."""
        reader = PdfReader(path)
        pages = []
        full_text = ""
        ocr_pages = []
        ocr_error = ""

        for i, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            if len(text.strip()) < 40 and settings.OCR_ENABLED:
                try:
                    ocr_text = self._ocr_pdf_page(path, i)
                    if ocr_text.strip():
                        text = ocr_text
                        ocr_pages.append(i + 1)
                except Exception as exc:
                    ocr_error = str(exc)
            pages.append({"page_num": i + 1, "text": text})
            full_text += text + "\n\n"

        metadata = self._extract_metadata(full_text, os.path.basename(path))

        return {
            "filename": os.path.basename(path),
            "full_text": full_text,
            "pages": pages,
            "metadata": metadata,
            "ocr_pages": ocr_pages,
            "ocr_error": ocr_error,
        }

    def _ocr_pdf_page(self, path: str, page_number: int) -> str:
        """Render one PDF page and extract text with the local Tesseract binary."""
        import fitz
        import pytesseract
        from PIL import Image

        with fitz.open(path) as document:
            page = document.load_page(page_number)
            scale = max(1.0, settings.OCR_DPI / 72)
            pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            image = Image.frombytes("RGB", [pixmap.width, pixmap.height], pixmap.samples)
            return pytesseract.image_to_string(image, lang=settings.OCR_LANG)

    def _load_docx(self, path: str) -> Dict:
        """DOCX dosyasını yükler."""
        doc = Document(path)
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        full_text = "\n\n".join(paragraphs)

        metadata = self._extract_metadata(full_text, os.path.basename(path))

        return {
            "filename": os.path.basename(path),
            "full_text": full_text,
            "pages": [{"page_num": 1, "text": full_text}],
            "metadata": metadata
        }

    def _load_txt(self, path: str) -> Dict:
        """TXT/MD dosyasını yükler."""
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            full_text = f.read()

        metadata = self._extract_metadata(full_text, os.path.basename(path))

        return {
            "filename": os.path.basename(path),
            "full_text": full_text,
            "pages": [{"page_num": 1, "text": full_text}],
            "metadata": metadata
        }

    def _extract_metadata(self, text: str, filename: str) -> Dict:
        """Metinden akademik metadata çıkarır."""
        # Basit heuristic metadata çıkarımı
        author = self._extract_author(text)
        year = self._extract_year(text, filename)
        title = self._extract_title(text, filename)

        return {
            "author": author,
            "year": year,
            "title": title,
            "filename": filename
        }

    def _extract_author(self, text: str) -> str:
        """İlk satırlardan yazar adı çıkarmayı dener."""
        lines = text[:500].split("\n")
        for line in lines[:5]:
            line = line.strip()
            # Yazar pattern'i: Büyük harfle başlayan isimler
            if re.match(r'^[A-Z][a-z]+ [A-Z][a-z]+', line) and len(line) < 80:
                return line
        return "Bilinmeyen"

    def _extract_year(self, text: str, filename: str) -> str:
        """Yıl bilgisi çıkarır."""
        # Dosya adından
        year_match = re.search(r'(19|20)\d{2}', filename)
        if year_match:
            return year_match.group()
        # Metinden
        year_match = re.search(r'\b(19|20)\d{2}\b', text[:1000])
        if year_match:
            return year_match.group()
        return "t.y."

    def _extract_title(self, text: str, filename: str) -> str:
        """Başlık çıkarır."""
        lines = [l.strip() for l in text[:300].split("\n") if l.strip()]
        if lines:
            return lines[0][:200]
        return filename

    def chunk_document(self, doc: Dict) -> List[Dict]:
        """Belgeyi overlapping chunk'lara böler."""
        chunks = []
        pages = doc.get("pages", [])
        metadata = doc.get("metadata", {})

        for page in pages:
            text = page["text"]
            page_num = page["page_num"]

            # Cümle bazlı bölme
            sentences = re.split(r'(?<=[.!?])\s+', text)
            current_chunk = ""

            for sentence in sentences:
                if len(current_chunk) + len(sentence) > self.chunk_size:
                    if current_chunk:
                        chunks.append({
                            "text": current_chunk.strip(),
                            "metadata": {
                                **metadata,
                                "page": page_num,
                                "chunk_index": len(chunks)
                            }
                        })
                    # Overlap: son cümleyi yeni chunk'a taşı
                    overlap_sentences = current_chunk.split(".")[-2:]
                    current_chunk = ". ".join(overlap_sentences) + " " + sentence
                else:
                    current_chunk += " " + sentence

            # Son chunk
            if current_chunk.strip():
                chunks.append({
                    "text": current_chunk.strip(),
                    "metadata": {
                        **metadata,
                        "page": page_num,
                        "chunk_index": len(chunks)
                    }
                })

        return chunks


# Singleton
document_loader = DocumentLoader()