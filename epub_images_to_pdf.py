from pathlib import Path
from zipfile import ZipFile
from bs4 import BeautifulSoup
from bs4 import XMLParsedAsHTMLWarning
from urllib.parse import unquote
import xml.etree.ElementTree as ET
import posixpath
import tempfile
import img2pdf
import sys
import warnings

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"}


def norm_zip_path(path: str) -> str:
    return posixpath.normpath(unquote(path)).lstrip("/")


def resolve(base: str, href: str) -> str:
    if "#" in href:
        href = href.split("#", 1)[0]
    return norm_zip_path(posixpath.join(posixpath.dirname(base), href))


def find_opf(z: ZipFile) -> str:
    container_xml = z.read("META-INF/container.xml")
    root = ET.fromstring(container_xml)
    ns = {"c": "urn:oasis:names:tc:opendocument:xmlns:container"}
    rootfile = root.find(".//c:rootfile", ns)
    if rootfile is None:
        raise RuntimeError("Could not find OPF file in EPUB container.xml")
    return norm_zip_path(rootfile.attrib["full-path"])


def read_spine_files(z: ZipFile, opf_path: str) -> list[str]:
    opf_xml = z.read(opf_path)
    root = ET.fromstring(opf_xml)
    ns = {"opf": "http://www.idpf.org/2007/opf"}

    manifest = {}
    for item in root.findall(".//opf:manifest/opf:item", ns):
        item_id = item.attrib.get("id")
        href = item.attrib.get("href")
        if item_id and href:
            manifest[item_id] = resolve(opf_path, href)

    spine_files = []
    for itemref in root.findall(".//opf:spine/opf:itemref", ns):
        idref = itemref.attrib.get("idref")
        if idref in manifest:
            spine_files.append(manifest[idref])

    return spine_files


def extract_images_from_html(z: ZipFile, html_path: str) -> list[str]:
    try:
        html = z.read(html_path)
    except KeyError:
        return []

    soup = BeautifulSoup(html, "lxml")
    images = []

    for tag in soup.find_all(["img", "image"]):
        src = tag.get("src") or tag.get("href") or tag.get("xlink:href")
        if not src:
            continue

        img_path = resolve(html_path, src)
        if Path(img_path).suffix.lower() in IMAGE_EXTS:
            images.append(img_path)

    return images


def collect_images(z: ZipFile) -> list[str]:
    names = set(z.namelist())

    opf_path = find_opf(z)
    spine_files = read_spine_files(z, opf_path)

    ordered_images = []
    seen = set()

    for html_path in spine_files:
        for img_path in extract_images_from_html(z, html_path):
            if img_path in names and img_path not in seen:
                ordered_images.append(img_path)
                seen.add(img_path)

    if ordered_images:
        return ordered_images

    fallback = [
        name for name in z.namelist()
        if Path(name).suffix.lower() in IMAGE_EXTS
    ]

    if not fallback:
        raise RuntimeError("No images found in EPUB")

    return fallback


def convert(epub_path: Path, pdf_path: Path) -> None:
    if not epub_path.exists():
        raise FileNotFoundError(epub_path)

    if epub_path.suffix.lower() != ".epub":
        raise ValueError("Input must be an .epub file")

    pdf_path.parent.mkdir(parents=True, exist_ok=True)

    with ZipFile(epub_path, "r") as z:
        images = collect_images(z)

        print(f"Found {len(images)} images")
        print("Extracting images temporarily...")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir_path = Path(tmpdir)
            extracted = []

            for i, img in enumerate(images, start=1):
                ext = Path(img).suffix.lower()
                out = tmpdir_path / f"{i:06d}{ext}"

                with z.open(img) as src, open(out, "wb") as dst:
                    dst.write(src.read())

                extracted.append(str(out))

                if i % 100 == 0:
                    print(f"Extracted {i}/{len(images)}")

            print("Building PDF...")

            with open(pdf_path, "wb") as f:
                f.write(img2pdf.convert(extracted))

    print(f"Created PDF: {pdf_path}")


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage:")
        print("python epub_images_to_pdf.py input.epub")
        print("python epub_images_to_pdf.py input.epub output.pdf")
        sys.exit(1)

    epub_path = Path(sys.argv[1]).expanduser().resolve()

    if len(sys.argv) >= 3:
        pdf_path = Path(sys.argv[2]).expanduser().resolve()
    else:
        pdf_path = epub_path.with_suffix(".pdf")

    convert(epub_path, pdf_path)


if __name__ == "__main__":
    main()

