"""Reproducible, allowlisted skill download; never includes project credentials."""
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent
FILES = ('SKILL.md', 'examples/product.json', 'examples/service.json')

def build():
    output = ROOT / 'static/downloads/snapprice-skill.zip'
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name in FILES:
            source = ROOT / 'skills/snapprice' / name
            if source.is_symlink() or not source.is_file():
                raise ValueError('Expected a regular skill file: ' + name)
            info = zipfile.ZipInfo('snapprice/' + name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, source.read_bytes())
    return output

if __name__ == '__main__':
    print(build())
