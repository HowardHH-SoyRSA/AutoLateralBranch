"""Build two Windows release ZIPs from explicit lists. Run windows/build.cmd first."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'release'
EDITIONS = {'CPU': '1.1.0', 'GPU': '1.0.0'}
WEIGHTS = {
    'Arabidopsis.safetensors': '694cd139c2e84306f0a943817415e270ca2e5164abd6c27cbc6667db06406e7c',
    'Arabidopsis Wide.safetensors': '831d82e0aed50992fb8a45d7db278da8dae542e2fe64bc64b6b55ca974dc36f8',
}
MODULES = (
    'batch canvas common comparison_ui desktop engine export features geometry imaging '
    'manual measure_ui network opening orientation overlay packs review review_ui surface '
    'theme train train_ui ui'
).split()


def bundle(edition, version):
    title = 'BranchAngle ' + edition
    root = ROOT / edition
    files = [title + '.exe', 'GUIDE.md', 'requirements.txt']
    files.extend('app/' + module + '.py' for module in MODULES)
    files.extend('models/' + name for name in WEIGHTS)
    archive = OUT / f'BranchAngle-Windows-{edition}-{version}.zip'
    manifest = {}
    with ZipFile(archive, 'w', compression=ZIP_DEFLATED, compresslevel=6) as z:
        for relative in files:
            source = root / relative
            if source.is_symlink() or not source.resolve().is_relative_to(root):
                raise ValueError('Unexpected file link ' + relative)
            content = source.read_bytes()
            digest = sha256(content).hexdigest()
            if relative.startswith('models/') and digest != WEIGHTS[source.name]:
                raise ValueError('Unrecognized model ' + source.name)
            if source.suffix == '.exe':
                if not content.startswith(b'MZ') or len(content) > 256_000:
                    raise ValueError('Rebuild the Windows launcher')
            elif source.suffix != '.safetensors':
                content.decode('utf-8')
            name = title + '/' + relative
            manifest[name] = digest
            z.writestr(name, content)
    with ZipFile(archive) as z:
        actual = {f.filename: sha256(z.read(f)).hexdigest() for f in z.infolist()}
        if len(z.infolist()) != len(files) or actual != manifest:
            raise ValueError('Release verification failed')
    return sha256(archive.read_bytes()).hexdigest() + '  ' + archive.name


if __name__ == '__main__':
    OUT.mkdir(exist_ok=True)
    checks = [bundle(edition, version) for edition, version in EDITIONS.items()]
    text = '\n'.join(checks) + '\n'
    (OUT / 'SHA256SUMS.txt').write_text(text, encoding='ascii', newline='\n')
    print(text, end='')
