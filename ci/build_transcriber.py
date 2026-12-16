"""Build a byte-identical ZIP on macOS and the Windows acceptance runner."""
from hashlib import sha256
from base64 import b64encode
import shutil, subprocess
from pathlib import Path
from unicodedata import normalize
from zipfile import ZipFile, ZipInfo
import sys

REPO = Path(__file__).resolve().parents[1]
ROOT = Path('distributions/t1.3.1/Transcribator-SHCHSM')
FILES = [
    'FILES.sha256', 'FILES.sig', 'VERSION', 'glossary.txt', 'Player.html', 'README.txt',
    'mac/Установить.command', 'mac/Транскрибировать.command',
    'windows/1-Install.bat', 'windows/2-Transcribe.bat',
    'windows/Install.ps1', 'windows/Transcribe.ps1',
    'windows/Ensure-Runtime.ps1', 'windows/Integrity.ps1', 'windows/README.txt',
]


def package(destination):
    source = REPO / ROOT
    paths = [p for p in source.rglob('*') if not p.is_dir()]
    names = [normalize('NFC', p.relative_to(source).as_posix()) for p in paths]
    if sorted(names) != sorted(FILES) or any(p.is_symlink() for p in paths):
        raise ValueError('Distribution differs from the file list')
    player = (source / 'Player.html').read_text(encoding='utf-8')
    script = player.split('<script>')[1].split('</script>')[0]
    script_hash = b64encode(sha256(script.encode()).digest()).decode()
    if player.count('<script>') != 1 or f"script-src 'sha256-{script_hash}';" not in player:
        raise ValueError('Player script hash does not match Content-Security-Policy')
    if shutil.which('node'):
        subprocess.run(['node','--check'],input=script.encode(),check=True)
    manifest = []
    with ZipFile(destination, 'w') as archive:
        for name in [*FILES, 'SOURCES.sha256']:
            entry = ROOT.name + '/' + name
            if name == 'SOURCES.sha256':
                data = ''.join(manifest).encode()
            else:
                data = (source / name).read_bytes()
                digest = sha256(data).hexdigest()
                manifest.append(f'{entry}|{digest}|{ROOT.as_posix()}/{name}|{digest}\n')
            info = ZipInfo(entry, (2026, 12, 17, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (0o100755 if name.endswith('.command') else 0o100644) << 16
            archive.writestr(info, data)


if __name__ == '__main__':
    package(Path(sys.argv[1]))
