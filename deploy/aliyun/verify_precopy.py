"""Read-only verification of an SFTP precopy ledger against destination files.

Successful verification is not a final stop-write consistency guarantee.
"""
import argparse
import hashlib
import json
import pathlib
import re


def verify(root, ledger):
    root = pathlib.Path(root).resolve(strict=True)
    entries = {}
    for line in pathlib.Path(ledger).read_text(encoding='utf-8').splitlines():
        row = json.loads(line)
        name = row['path']
        path = pathlib.PurePosixPath(name)
        if (not isinstance(name, str) or not name or path.is_absolute()
                or '\\' in name or ':' in name or '\0' in name
                or any(part in ('', '.', '..') for part in name.split('/'))):
            raise ValueError('Unsafe manifest path')
        if type(row['bytes']) is not int or row['bytes'] < 0:
            raise ValueError('Invalid manifest size')
        if not re.fullmatch('[0-9a-f]{64}', row['sha256']):
            raise ValueError('Invalid manifest digest')
        entries[name] = row  # A successful retry supersedes an older entry.
    if not entries:
        raise ValueError('Empty manifest')
    failures, total = [], 0
    for name, row in entries.items():
        target = root / name
        try:
            cursor = root
            for part in pathlib.PurePosixPath(name).parts:
                cursor = cursor / part
                if cursor.is_symlink():
                    raise ValueError('symlink')
            target.resolve(strict=True).relative_to(root)
            before = target.stat()
            if not target.is_file() or before.st_size != row['bytes']:
                raise ValueError('size_or_type')
            digest = hashlib.sha256()
            with target.open('rb') as source:
                for block in iter(lambda: source.read(1024 * 1024), b''):
                    digest.update(block)
            after = target.stat()
            if (before.st_size, before.st_mtime_ns, before.st_ino) != (
                    after.st_size, after.st_mtime_ns, after.st_ino):
                raise ValueError('changed_during_verification')
            if digest.hexdigest() != row['sha256']:
                raise ValueError('digest_mismatch')
            total += before.st_size
        except (OSError, ValueError) as exc:
            failures.append({'path': name, 'error': type(exc).__name__})
    return {'files': len(entries), 'verified_bytes': total,
            'failures': failures, 'ok': not failures,
            'scope': 'listed files only; requires complete source inventory and final delta'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True)
    parser.add_argument('--manifest', required=True)
    args = parser.parse_args()
    result = verify(args.root, args.manifest)
    # Do not expose business filenames in terminal output.
    print(json.dumps({k: v for k, v in result.items() if k != 'failures'}))
    print('failure_count', len(result['failures']))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
