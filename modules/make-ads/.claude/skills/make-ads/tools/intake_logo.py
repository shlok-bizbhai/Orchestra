"""Find a client's logo: in clients/<slug>/images, or else embedded in the intake PDF.

Usage: intake_logo.py <client-slug>

If clients/<slug>/images/logo.* exists, it is reported and nothing else happens.
Otherwise every image embedded in the client's PDFs (Business Intake, AI Discovery) is saved to
clients/<slug>/intake_images/ for you to look at. Open each one; if one is the client's logo,
save it as clients/<slug>/images/logo.png (see SKILL.md). Never guess: a product photo or a
sub-brand's mark is not the logo.
"""
import sys
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as raw

ROOT = Path(__file__).resolve().parents[4]
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
MIN_SIDE = 120   # skip icons, bullets and lines


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    client = ROOT / "clients" / sys.argv[1]
    if not client.is_dir():
        sys.exit(f"No folder {client}")
    images = client / "images"
    found = [p for p in images.glob("*") if p.stem.lower() == "logo" and p.suffix.lower() in IMAGE_TYPES] if images.is_dir() else []
    if found:
        print(f"Logo already supplied: {found[0].relative_to(ROOT)}")
        return
    out = client / "intake_images"
    saved = []
    for pdf_path in sorted(client.glob("*.pdf")):
        pdf = pdfium.PdfDocument(pdf_path)
        for page_no, page in enumerate(pdf, 1):
            for n, obj in enumerate(page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=4), 1):
                try:
                    image = obj.get_bitmap(render=False).to_pil()
                except Exception as error:
                    print(f"WARNING: could not read an image on {pdf_path.name} page {page_no}: {error}")
                    continue
                if min(image.size) < MIN_SIDE:
                    continue
                out.mkdir(exist_ok=True)
                target = out / f"{pdf_path.stem}_p{page_no}_{n}.png"
                image.save(target)
                saved.append(target)
    if not saved:
        print("No logo in images/ or the intake PDFs. Take it from the client's website with "
              "site_photos.py logo (see SKILL.md); with no website, the ads use a letter badge.")
        return
    print(f"Saved {len(saved)} image(s) from the PDFs. Open each one; if one is the logo, save it as "
          f"clients/{sys.argv[1]}/images/logo.png")
    for target in saved:
        print(" ", target.relative_to(ROOT))


if __name__ == "__main__":
    main()
