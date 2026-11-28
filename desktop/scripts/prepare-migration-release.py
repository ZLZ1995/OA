"""Prepare a separate desktop runtime; never modify the installed application."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path


def prepare(source, destination):
    source, destination = source.resolve(), destination.resolve()
    if destination.exists():
        raise ValueError('Destination must not exist')
    app = source / 'runtime/resources/app'
    package = json.loads((app / 'package.json').read_text(encoding='utf-8-sig'))
    if package['version'] != '0.2.4':
        raise ValueError('Expected verified 0.2.4 runtime')
    config_file = app / 'dist/main/config.js'
    config = config_file.read_text(encoding='utf-8')
    default_line = "backendUrl: 'https://zhongqinoa.zeabur.app',"
    parse_line = 'const parsed = JSON.parse(raw);'
    if config.count(default_line) != 1 or config.count(parse_line) != 1:
        raise ValueError('Unexpected config module: manual review required')
    destination.mkdir(parents=True)
    shutil.copytree(source / 'runtime', destination / 'runtime')
    target_app = destination / 'runtime/resources/app'
    package['version'] = '0.2.5'
    (target_app / 'package.json').write_text(json.dumps(package, ensure_ascii=False, indent=2), encoding='utf-8')
    config = config.replace(default_line, "backendUrl: 'https://zhongqinoa01.com',")
    config = config.replace(parse_line, "const original = JSON.parse(raw);\n        const parsed = require('./service-endpoint-migration.cjs').migrateServiceEndpoint(original);\n        if (parsed !== original) persistConfig(parsed);")
    (target_app / 'dist/main/config.js').write_text(config, encoding='utf-8')
    shutil.copyfile(Path(__file__).with_name('service-endpoint-migration.cjs'), target_app / 'dist/main/service-endpoint-migration.cjs')
    update_file = destination / 'runtime/resources/app-update.yml'
    update = update_file.read_text(encoding='utf-8')
    if 'https://zhongqinoa.zeabur.app/desktop-updates/win/stable/' not in update:
        raise ValueError('Unexpected updater source')
    update_file.write_text(update.replace('https://zhongqinoa.zeabur.app/desktop-updates/win/stable/', 'https://zhongqinoa01.com/desktop-updates/win/stable/'), encoding='utf-8')
    build = json.loads((source / 'package.json').read_text(encoding='utf-8-sig'))
    build['version'] = '0.2.5'
    build['build']['win']['icon'] = str(target_app / 'build-resources/icons/app.ico')
    build['build']['publish'][0]['url'] = 'https://zhongqinoa01.com/desktop-updates/win/stable/'
    (destination / 'package.json').write_text(json.dumps(build, ensure_ascii=False, indent=2), encoding='utf-8')
    manifest = {p.relative_to(target_app).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in (target_app / 'dist').rglob('*') if p.is_file()}
    (destination / 'shell-sha256.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    # The frontend is copied byte-for-byte from the verified release.
    for path in (app / 'frontend-dist').rglob('*'):
        if path.is_file():
            assert hashlib.sha256(path.read_bytes()).digest() == hashlib.sha256((target_app / path.relative_to(app)).read_bytes()).digest()
    print('PREPARED_0.2.5', destination)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    prepare(args.source, args.destination)
