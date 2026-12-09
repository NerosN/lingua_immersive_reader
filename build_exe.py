"""Generate Lingua's Windows app icon and compile Lingua.exe cleanly into the project root."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
ICON_PATH = ASSETS / "lingua.ico"


def generate_icon() -> Path:
    ASSETS.mkdir(parents=True, exist_ok=True)
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Editorial forest-green rounded square with warm paper book-spine accent
    margin = 14
    radius = 52
    draw.rounded_rectangle([margin, margin, size - margin, size - margin], radius=radius, fill=(61, 107, 82, 255))
    # Subtle inner border sheen
    draw.rounded_rectangle(
        [margin + 6, margin + 6, size - margin - 6, size - margin - 6],
        radius=radius - 6,
        outline=(122, 176, 136, 120),
        width=4,
    )
    # Book spine accent stripe on the left
    draw.rounded_rectangle([margin + 22, margin + 32, margin + 34, size - margin - 32], radius=6, fill=(232, 223, 200, 110))

    # Crisp serif "L"
    font = None
    for font_name in ("georgia.ttf", "georgiab.ttf", "times.ttf", "arialbd.ttf"):
        try:
            font = ImageFont.truetype(font_name, 148)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()

    bbox = draw.textbbox((0, 0), "L", font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = (size - tw) / 2 - bbox[0] + 6
    ty = (size - th) / 2 - bbox[1] - 4
    draw.text((tx, ty), "L", fill=(255, 253, 249, 255), font=font)

    img.save(ICON_PATH, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    print(f"Generated app icon: {ICON_PATH}")
    return ICON_PATH


def build_exe(icon_path: Path) -> Path:
    pyinstaller = ROOT / ".venv" / "Scripts" / "pyinstaller.exe"
    if not pyinstaller.exists():
        raise RuntimeError(f"PyInstaller not found at {pyinstaller}")

    build_dir = ROOT / "_pyinstaller_build"
    dist_dir = ROOT / "_pyinstaller_dist"
    cmd = [
        str(pyinstaller),
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name", "Lingua",
        "--icon", str(icon_path),
        "--distpath", str(dist_dir),
        "--workpath", str(build_dir),
        "--specpath", str(build_dir),
        # Exclude heavy backend NLP packages — Lingua.exe launches the live .venv backend directly!
        "--exclude-module", "torch",
        "--exclude-module", "scipy",
        "--exclude-module", "sklearn",
        "--exclude-module", "numpy",
        "--exclude-module", "jieba",
        "--exclude-module", "fugashi",
        "--exclude-module", "unidic_lite",
        "--exclude-module", "verbecc",
        "--exclude-module", "pymupdf",
        "--exclude-module", "fitz",
        "--exclude-module", "onnxruntime",
        "--exclude-module", "PIL",
        "--exclude-module", "fastapi",
        "--exclude-module", "uvicorn",
        str(ROOT / "desktop_app.py"),
    ]
    print("Building Lingua.exe ...")
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    built = dist_dir / "Lingua.exe"
    target = ROOT / "Lingua.exe"
    if target.exists():
        target.unlink()
    shutil.move(str(built), str(target))

    # Clean up temporary build folders
    shutil.rmtree(build_dir, ignore_errors=True)
    shutil.rmtree(dist_dir, ignore_errors=True)
    print(f"\nBuilt {target} ({target.stat().st_size / (1024 * 1024):.1f} MB)")
    return target


if __name__ == "__main__":
    ico = generate_icon()
    build_exe(ico)
