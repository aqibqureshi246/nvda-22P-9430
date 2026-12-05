import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile


def main():
    parser = argparse.ArgumentParser(description='Restore verified file objects from the packaged DVC cache')
    parser.add_argument('--target', type=Path, default=Path('data'))
    args = parser.parse_args()
    args.target.mkdir(parents=True, exist_ok=True)
    lineage = json.loads(Path('evidence/data-lineage.json').read_text(encoding='utf-8'))
    with ZipFile('data/dvc-cache.zip') as archive:
        objects = {}
        for name in archive.namelist():
            content = archive.read(name)
            objects[hashlib.sha256(content).hexdigest()] = content
        for key in ('initial', 'changed'):
            item = lineage[key]
            content = objects.get(item['file_sha256'])
            if content is None:
                raise ValueError(f'Packaged DVC cache lacks a verified object for {key}')
            output = args.target / Path(item['file']).name
            output.write_bytes(content)


if __name__ == '__main__':
    main()
