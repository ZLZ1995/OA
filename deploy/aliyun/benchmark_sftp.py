"""Bounded synthetic upload benchmark; uses existing migration authorization."""
import concurrent.futures
import io
import time
from precopy import connect


def upload(index):
    transport, sftp = connect()
    started = time.monotonic()
    name = '/inbox/benchmark-%s.bin' % index
    try:
        sftp.putfo(io.BytesIO(b'\0' * (8 * 1024 * 1024)), name,
                   file_size=8 * 1024 * 1024)
        return round(time.monotonic() - started, 2)
    finally:
        sftp.close()
        transport.close()


if __name__ == '__main__':
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(upload, range(2)))
    print('BENCHMARK', results, 'TOTAL_SECONDS', round(time.monotonic() - start, 2), flush=True)
