# -*- coding: utf-8 -*-
"""The big bundles, packed tighter (brotli) once per version and kept on disk.

Brotli at its best takes a quarter off what gzip leaves of the web client, which on a
phone is a quarter off the wait after a deploy. It is far too slow to do while somebody
waits (over a minute for the main bundle), so the first request for a new bundle starts
the packing in a program of its own, at the lowest priority, and is answered with gzip;
whoever asks once the file is there gets the smaller one. All workers share the file.
Without the `brotli` library nothing here runs and gzip is what everybody gets.
"""
import importlib.util
import logging
import os
import re
import subprocess
import sys
import threading
import time

from odoo.tools import config

_logger = logging.getLogger(__name__)

AVAILABLE = importlib.util.find_spec('brotli') is not None
# never beside a test run: every browser test would start a minute of packing
ENABLED = AVAILABLE and not config['test_enable']
MIN_SIZE = 100 * 1024               # smaller files gain too little to be worth a program
GIVE_UP = 15 * 60                   # a packing that has not ended by then was killed
KEEP_DAYS = 45                      # versions nobody can still be on
PACK = """
import brotli, os, sys
try:
    os.nice(19)
except OSError:
    pass
raw, out = sys.argv[1:]
with open(raw, 'rb') as f:
    data = brotli.compress(f.read(), mode=brotli.MODE_TEXT, quality=11, lgwin=24)
with open(out + '.part', 'wb') as f:
    f.write(data)
os.replace(out + '.part', out)
os.unlink(raw)
"""


def folder(dbname):
    return os.path.join(config['data_dir'], 'asset_br', dbname)


def path_of(dbname, checksum):
    return os.path.join(folder(dbname), checksum + '.br')


def read(dbname, checksum):
    """The packed bytes, or None while there are none."""
    if not re.fullmatch(r'[0-9a-f]{20,}', checksum or ''):
        return None
    try:
        with open(path_of(dbname, checksum), 'rb') as f:
            return f.read()
    except FileNotFoundError:
        return None


def start(dbname, checksum, content):
    """Start packing `content()` unless somebody already is. Returns the program."""
    if not ENABLED or not re.fullmatch(r'[0-9a-f]{20,}', checksum or ''):
        return None
    out = path_of(dbname, checksum)
    raw = out + '.raw'              # also says "being packed"
    os.makedirs(folder(dbname), exist_ok=True)
    try:
        if time.time() - os.path.getmtime(raw) > GIVE_UP:
            os.unlink(raw)
    except FileNotFoundError:
        pass
    try:
        handle = os.open(raw, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return None
    with os.fdopen(handle, 'wb') as f:
        f.write(content())
    _tidy(dbname)
    program = subprocess.Popen(     # noqa: S603 - our own interpreter and script
        [sys.executable, '-c', PACK, raw, out],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # collected when it ends, so it leaves no dead process behind
    threading.Thread(target=program.wait, daemon=True, name='asset-br').start()
    _logger.info("asset br: packing %s", checksum)
    return program


def _tidy(dbname):
    limit = time.time() - KEEP_DAYS * 86400
    for entry in os.scandir(folder(dbname)):
        if entry.name.endswith('.br') and entry.stat().st_mtime < limit:
            os.unlink(entry.path)
