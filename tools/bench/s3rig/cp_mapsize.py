#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# mapsize.py - attribute every LOADED image byte of a CircuitPython espressif build to a module/component.
# Usage: python3 mapsize.py firmware.elf.map [--objs] > out.txt
import re, sys, collections
LOADED = ('.iram0.vectors', '.iram0.text', '.iram0.text_end', '.dram0.data', '.flash.text', '.flash.appdesc',
          '.flash.rodata', '.flash.tdata', '.rtc.text', '.rtc.force_fast', '.rtc.force_slow', '.rtc_reserved')
out_re = re.compile(r'^(\.[\w.]+)(\s+0x[0-9a-f]+\s+0x[0-9a-f]+.*)?$')
in_re = re.compile(r'^ (\S+)?\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(\S.*)$')
fill_re = re.compile(r'^ \*fill\*\s+0x[0-9a-f]+\s+0x([0-9a-f]+)')

def key(path):
    p = path.strip()
    m = re.search(r'([^/]+\.a)\(([^)]+)\)$', p)
    if m:  # archive member
        arc = m.group(1)
        if arc in ('libmain.a', 'libesp-idf.a'): pass
        return 'idf:' + arc, arc + '(' + m.group(2) + ')'
    p = re.sub(r'^.*?build-[^/]+/', '', p)
    parts = p.split('/')
    if parts[0] in ('shared-bindings', 'common-hal', 'shared-module', 'bindings') and len(parts) > 2:
        return 'cp:' + parts[1], p
    if parts[0] == 'lib' and len(parts) > 1:
        return 'cplib:' + parts[1], p
    if parts[0] == 'extmod':
        return 'cp:extmod/' + parts[-1].replace('.o', ''), p
    return 'cp:' + parts[0] + ('/' + parts[1] if parts[0] in ('py', 'supervisor', 'peripherals') and len(parts) > 2 else ''), p

cur = None; pending = None
tot = collections.Counter(); objs = collections.Counter(); sec = collections.Counter()
for line in open(sys.argv[1], errors='replace'):
    line = line.rstrip('\n')
    mo = out_re.match(line)
    if mo:
        cur = mo.group(1); pending = None; continue
    if cur not in LOADED:
        continue
    mf = fill_re.match(line)
    if mf:
        sz = int(mf.group(1), 16); tot['(fill/align)'] += sz; sec[cur] += sz; continue
    if re.match(r'^ \S+$', line) and not line.strip().startswith('*'):
        pending = line.strip(); continue
    mi = in_re.match(line)
    if mi:
        name = mi.group(1) or pending; pending = None
        sz = int(mi.group(3), 16)
        if sz == 0 or name is None or name.startswith('*'):
            continue
        path = mi.group(4)
        if path.startswith('0x') or ' ' in path.strip():
            continue
        k, o = key(path)
        tot[k] += sz; objs[o] += sz; sec[cur] += sz
print('# per output section (KB)')
for s, v in sec.most_common(): print('%-20s %8.1f' % (s, v / 1024))
print('# TOTAL %.1f KB' % (sum(sec.values()) / 1024))
print('# per group (KB)')
for k, v in tot.most_common(): print('%8.1f  %s' % (v / 1024, k))
if '--objs' in sys.argv:
    print('# per object (KB)')
    for k, v in objs.most_common(400): print('%8.1f  %s' % (v / 1024, k))
