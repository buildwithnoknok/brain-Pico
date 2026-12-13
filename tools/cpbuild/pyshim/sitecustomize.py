# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-182: build-environment shim, NOT a CircuitPython patch. CircuitPython's tools/gen_web_workflow_static.py calls
# gzip.compress() without mtime, so every build writes its own clock time into the gzip headers of the web-workflow
# files (4 bytes each) and no two builds are byte-identical. With SOURCE_DATE_EPOCH set (build.sh does), this makes
# gzip use that time instead, the reproducible-builds convention. Only loaded through PYTHONPATH by build.sh.
import gzip
import os

_epoch = os.environ.get("SOURCE_DATE_EPOCH")
if _epoch and not getattr(gzip.compress, "_noknok_epoch", False):
    _orig = gzip.compress

    def compress(data, compresslevel=9, *, mtime=None):
        return _orig(data, compresslevel, mtime=int(_epoch) if mtime is None else mtime)

    compress._noknok_epoch = True
    gzip.compress = compress
