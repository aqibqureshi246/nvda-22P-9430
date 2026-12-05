from hashlib import md5
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def main():
    with TemporaryDirectory() as directory, ZipFile('data/dvc-cache.zip') as archive:
        root = Path(directory)
        for name in archive.namelist():
            parts = Path(name).parts
            if len(parts) != 4 or parts[:2] != ('files', 'md5') or any(
                not part or any(char not in '0123456789abcdef' for char in part)
                for part in parts[2:]
            ):
                raise ValueError(f'Unexpected DVC cache path: {name}')
            content = archive.read(name)
            if md5(content).hexdigest() != ''.join(parts[2:]):
                raise ValueError(f'DVC cache integrity error: {name}')
            target = root.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        # Copy only verified, content-addressed objects into the standard local cache.
        shutil.copytree(root / 'files', '.dvc/cache/files', dirs_exist_ok=True)
    subprocess.run(['dvc', 'checkout'], check=True)


if __name__ == '__main__':
    main()
