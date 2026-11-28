"""One-off source-side SFTP precopy. Destination hashes must be checked separately."""
import os
import time
import json
import socket
import hashlib
import pathlib
import paramiko
import fcntl

BASE = pathlib.Path('/data/backups/migration-20261128T030550Z')
HOST_SHA256 = '704d1eea4aca9c263c52dd2fe88cbe6e376369a2f6e3971f316863c208bba2d7'


def connect():
    t = paramiko.Transport(socket.create_connection(('118.178.171.104', 22), timeout=20))
    t.get_security_options().key_types = ('ssh-ed25519',)
    t.start_client(timeout=20)
    if hashlib.sha256(t.get_remote_server_key().asbytes()).hexdigest() != HOST_SHA256:
        t.close()
        raise RuntimeError('Host key mismatch')
    t.auth_publickey('oamigrate', paramiko.Ed25519Key.from_private_key_file(str(BASE / 'transfer-ed25519')))
    t.set_keepalive(15)
    f = paramiko.SFTPClient.from_transport(t)
    f.get_channel().settimeout(120)
    return t, f


class Reader:
    def __init__(self, stream):
        self.stream, self.h = stream, hashlib.sha256()

    def read(self, n):
        b = self.stream.read(n)
        self.h.update(b)
        return b


def main():
    os.umask(0o077)
    lock = open(BASE / 'precopy.lock', 'w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    roots = [(pathlib.Path('/data/asset-valuation/uploads'), 'asset-valuation/uploads'),
             (pathlib.Path('/data/desktop-updates'), 'desktop-updates')]
    files = [(BASE / 'app.db', 'app.db'),
             (BASE / 'legacy-project-baseline.json', 'workflow/legacy-project-baseline.json')]
    for root, prefix in roots:
        if not root.is_dir():
            raise RuntimeError('Required source directory missing')
        for p in sorted(root.rglob('*')):
            if p.is_symlink():
                raise RuntimeError('Symlink in source')
            if p.is_file():
                files.append((p, prefix + '/' + p.relative_to(root).as_posix()))
    ledger = BASE / 'precopy-manifest.jsonl'
    done = {}
    if ledger.exists():
        for line in ledger.read_text().splitlines():
            try:
                r = json.loads(line)
                done[r['path']] = r
            except (ValueError, KeyError):
                pass
    print('START', len(files), sum(p.stat().st_size for p, _ in files), flush=True)
    t, f = connect()
    started, total, last = time.time(), 0, 0
    for index, (p, rel) in enumerate(files, 1):
        remote = '/inbox/' + rel
        for attempt in range(3):
            try:
                st, prior = p.stat(), done.get(rel)
                if prior and prior['bytes'] == st.st_size and prior['mtime_ns'] == st.st_mtime_ns:
                    try:
                        rs = f.stat(remote)
                        if rs.st_size == st.st_size and rs.st_mtime == int(st.st_mtime):
                            break
                    except OSError:
                        pass
                parent = pathlib.PurePosixPath(remote).parent
                for d in reversed([parent] + list(parent.parents)):
                    if str(d) == '/':
                        continue
                    try:
                        f.stat(str(d))
                    except FileNotFoundError:
                        f.mkdir(str(d), mode=0o700)

                def progress(sent, size):
                    nonlocal last
                    if time.time() - last > 30:
                        print('PROGRESS', index, len(files), total + sent, round(time.time() - started), flush=True)
                        last = time.time()

                with p.open('rb') as stream:
                    reader = Reader(stream)
                    f.putfo(reader, remote + '.partial', file_size=st.st_size, callback=progress)
                    sha = reader.h.hexdigest()
                end = p.stat()
                if (st.st_size, st.st_mtime_ns, st.st_ino) != (end.st_size, end.st_mtime_ns, end.st_ino):
                    raise RuntimeError('Source changed during copy')
                f.chmod(remote + '.partial', 0o600)
                f.utime(remote + '.partial', (st.st_atime, int(st.st_mtime)))
                f.posix_rename(remote + '.partial', remote)
                r = {'path': rel, 'bytes': st.st_size, 'mtime_ns': st.st_mtime_ns, 'sha256': sha}
                with ledger.open('a') as out:
                    out.write(json.dumps(r) + '\n')
                    out.flush()
                    os.fsync(out.fileno())
                done[rel] = r
                total += st.st_size
                break
            except Exception as exc:
                print('RETRY', index, attempt, type(exc).__name__, flush=True)
                try:
                    f.close()
                    t.close()
                except Exception:
                    pass
                if attempt == 2:
                    raise
                time.sleep(3)
                t, f = connect()
    f.put(str(ledger), '/inbox/precopy-manifest.jsonl')
    print('COMPLETE', len(files), total, round(time.time() - started), flush=True)
    f.close()
    t.close()


if __name__ == '__main__':
    main()
