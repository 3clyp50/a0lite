def write(name, source):
    return f"from pathlib import Path\nPath({name!r}).write_text({source!r})"


def node(source):
    return f"import subprocess\nsubprocess.run(['node', '-e', {source!r}], check=True)"


cases = [
    {
        "id": "podium",
        "category": "debugging",
        "size": "short",
        "task": "Fix top(rows, n) in podium.js. Return up to n original rows by descending numeric score (stored as strings), preserving input order for ties. The leaderboard must leave the input array in its original order.",
        "files": {
            "podium.js": """exports.top = (rows, n) =>
  rows.sort((a, b) => b.score.localeCompare(a.score)).slice(0, n)
"""
        },
        "check": node("""
const {top} = require('./podium.js'), assert = require('node:assert/strict')
const rows = ['3', '-5', '12', '3.0', '2.75', '-12'].map((score,id) => ({score,id}))
const original = rows.slice()
for (const n of [3,0,9]) {
  const result = top(rows,n)
  assert.deepEqual(rows, original, 'input was reordered')
  const ids = [2,0,3,4,1,5].slice(0,n)
  assert.deepEqual(result.map(r=>r.id), ids)
  ids.forEach((id,i)=>assert.equal(result[i], original[id]))
}
assert.deepEqual(top([],3),[])
"""),
        "reference": write(
            "podium.js",
            """exports.top = (rows, n) =>
  [...rows].sort((a, b) => b.score - a.score).slice(0, n)
""",
        ),
    },
    {
        "id": "chapters",
        "category": "debugging",
        "size": "short",
        "task": "Fix bash bind.sh LIST so it concatenates the files named one per line in LIST to stdout, in order, without separators. Paths are literal and relative to LIST's directory, including spaces, glob characters and backslashes. Skip empty lines and handle a missing final newline.",
        "files": {
            "bind.sh": """#!/usr/bin/env bash
set -e
while read chapter; do
    cat $chapter
done < "$1"
"""
        },
        "check": r"""
from pathlib import Path
import tempfile, subprocess
with tempfile.TemporaryDirectory(dir='.') as tmp:
    root = Path(tmp) / 'book draft'
    root.mkdir()
    names = ['  intro ', 'two?', 'two3', 'end\\a', '-n']
    for i,name in enumerate(names):
        (root/name).write_bytes(bytes([i,10,255]))
    listing = root/'chapter list'
    for entries in [[1,0,1,3,4],[2],[]]:
        listing.write_text('\n'+'\n\n'.join(names[i] for i in entries))
        out = subprocess.check_output(['bash','bind.sh',str(listing)])
        assert out == b''.join(bytes([i,10,255]) for i in entries), (entries,out)
""",
        "reference": write(
            "bind.sh",
            r"""#!/usr/bin/env bash
set -e
while IFS= read -r chapter || [[ -n $chapter ]]; do
    if [[ -n $chapter ]]; then cat -- "$(dirname -- "$1")/$chapter"; fi
done < "$1"
""",
        ),
    },
    {
        "id": "workshops",
        "category": "debugging",
        "size": "medium",
        "task": "Workshop figures in attendance.sql are inflated. Fix the SQLite query to return (workshop_id, paid_booking_count, total_minutes) in ascending id order for every workshop, including zeros. Count every paid booking and sum all lesson durations independently, even when durations repeat. Schema in schema.sql.",
        "files": {
            "schema.sql": """CREATE TABLE workshops(id INTEGER PRIMARY KEY);
CREATE TABLE bookings(workshop_id INTEGER, paid INTEGER);
CREATE TABLE lessons(workshop_id INTEGER, minutes INTEGER);
""",
            "attendance.sql": """SELECT w.id, COUNT(b.rowid), SUM(l.minutes)
FROM workshops w
LEFT JOIN bookings b ON b.workshop_id = w.id
LEFT JOIN lessons l ON l.workshop_id = w.id
WHERE b.paid = 1
GROUP BY w.id ORDER BY w.id;
""",
        },
        "check": """
import sqlite3
from pathlib import Path
db = sqlite3.connect(':memory:')
db.executescript(Path('schema.sql').read_text())
query = Path('attendance.sql').read_text()
assert db.execute(query).fetchall() == [], 'empty schedule'
db.executescript('''INSERT INTO workshops VALUES (9),(2),(5),(1),(10);
INSERT INTO bookings VALUES (9,0),(2,1),(2,1),(5,1),(2,0);
INSERT INTO lessons VALUES (9,45),(2,20),(2,20),(2,15),(10,60);''')
rows = db.execute(query).fetchall()
assert rows == [(1,0,0),(2,2,55),(5,1,0),(9,0,45),(10,0,60)], rows
""",
        "reference": write(
            "attendance.sql",
            """SELECT w.id,
  (SELECT COUNT(*) FROM bookings WHERE workshop_id=w.id AND paid=1),
  COALESCE((SELECT SUM(minutes) FROM lessons WHERE workshop_id=w.id), 0)
FROM workshops w ORDER BY w.id;
""",
        ),
    },
    {
        "id": "shiftdays",
        "category": "debugging",
        "size": "short",
        "task": "In rota.py fix by_day(starts, zone). Count offset-aware ISO datetime strings by local YYYY-MM-DD in the given IANA zone. Overnight shifts currently land on the wrong day. Return a dict and support single-pass input.",
        "files": {
            "rota.py": """from datetime import datetime
from collections import Counter


def by_day(starts, zone):
    return dict(Counter(datetime.fromisoformat(s).date().isoformat() for s in starts))
"""
        },
        "check": """
from rota import by_day
times = ['2025-01-01T04:30:00Z','2025-07-01T04:30:00Z','2025-01-01T10:00:00+09:00']
for zone, expected in [('America/New_York',{'2024-12-31':2,'2025-07-01':1}),('UTC',{'2025-01-01':2,'2025-07-01':1})]:
    got = by_day(iter(times),zone)
    assert isinstance(got,dict) and got == expected, (zone,got)
assert by_day([], 'UTC') == {}
""",
        "reference": write(
            "rota.py",
            """from datetime import datetime
from collections import Counter
from zoneinfo import ZoneInfo


def by_day(starts, zone):
    tz = ZoneInfo(zone)
    return dict(Counter(datetime.fromisoformat(s).astimezone(tz).date().isoformat() for s in starts))
""",
        ),
    },
    {
        "id": "audiopackets",
        "category": "debugging",
        "size": "medium",
        "task": "Fix packets(chunks) in audio.py. It should lazily yield bytes payloads from an iterable of byte chunks containing consecutive packets, each a 2-byte big-endian unsigned length then that many payload bytes. Boundaries can split anywhere. Allow empty chunks and zero-length packets. Raise ValueError on a truncated final header or payload.",
        "files": {
            "audio.py": """def packets(chunks):
    for chunk in chunks:
        length = int.from_bytes(chunk[:2], 'big')
        yield chunk[2:2+length]
"""
        },
        "check": r"""
from audio import packets
data = [b'',b'abc',bytes(range(256)),b'x']
raw = b''.join(len(d).to_bytes(2,'big')+d for d in data)
for width in (1,2,9,500):
    got = list(packets(iter([b'']+[raw[i:i+width] for i in range(0,len(raw),width)])))
    assert got == data and all(isinstance(d, bytes) for d in got), (width,got)
assert list(packets([])) == []
for extra in [b'\0',b'\0\2x',b'\0\1']:
    try: list(packets([raw,extra]))
    except ValueError: pass
    else: raise AssertionError(('accepted partial packet',extra))
def chunks():
    yield b'\0\1Y'
    raise AssertionError('read ahead')
assert next(iter(packets(chunks()))) == b'Y'
""",
        "reference": write(
            "audio.py",
            """def packets(chunks):
    buf = bytearray()
    for chunk in chunks:
        buf.extend(chunk)
        while len(buf) >= 2:
            end = 2 + int.from_bytes(buf[:2], 'big')
            if end > len(buf):
                break
            yield bytes(buf[2:end])
            del buf[:end]
    if buf:
        raise ValueError('incomplete packet')
""",
        ),
    },
    {
        "id": "printpages",
        "category": "development",
        "size": "short",
        "task": "Add page_spec(pages) to printer.py. Convert any iterable of positive page numbers to a compact print range string, sorted and deduplicated. Collapse runs of two or more, e.g. [5,2,1,2,7] gives '1-2,5,7'. Empty input gives ''.",
        "files": {"printer.py": "def page_count(job):\n    return len(job.pages)\n"},
        "check": """
from printer import page_spec
for pages,want in [([],''),([8],'8'),([5,2,1,2,7],'1-2,5,7'),([10,8,7,9,8,13,12],'7-10,12-13')]:
    got = page_spec(iter(pages))
    assert got == want, (pages, got)
""",
        "reference": """with open('printer.py','a') as f:
    f.write('''
def page_spec(pages):
    from itertools import groupby
    parts = []
    for _, run in groupby(enumerate(sorted(set(pages))), lambda x: x[1]-x[0]):
        nums = [n for i,n in run]
        parts.append(str(nums[0]) if len(nums)==1 else f"{nums[0]}-{nums[-1]}")
    return ",".join(parts)
''')
""",
    },
    {
        "id": "credits",
        "category": "development",
        "size": "short",
        "task": "In cast.mjs export a named function credits(roles) for the programme. Given an array of {actor, part} objects, return [{actor, parts}] grouped by exact actor name in first appearance order. Each parts array should contain unique part strings in first appearance order.",
        "files": {"cast.mjs": "export const title = 'The Masque'\n"},
        "check": node("""
const assert = require('node:assert/strict')
import('./cast.mjs').then(({credits}) => {
  assert.deepEqual(credits([]),[])
  const roles = [['Z','J'],['A','Q'],['Z','B'],['Z','J'],['__proto__','J'],['a','K']]
  assert.deepEqual(credits(roles.map(([actor,part])=>({actor,part}))),[
    {actor:'Z',parts:['J','B']},{actor:'A',parts:['Q']},
    {actor:'__proto__',parts:['J']},{actor:'a',parts:['K']}
  ])
}).catch(e => {console.error(e); process.exitCode = 1})
"""),
        "reference": """with open('cast.mjs','a') as f:
    f.write('''
export function credits(roles) {
  const cast = new Map()
  for (const {actor,part} of roles) {
    if (!cast.has(actor)) cast.set(actor,new Set())
    cast.get(actor).add(part)
  }
  return Array.from(cast, ([actor,parts]) => ({actor,parts:[...parts]}))
}
''')
""",
    },
    {
        "id": "gauge",
        "category": "development",
        "size": "medium",
        "task": "Create latest.sql for SQLite using schema.sql. Report (station_id, reading_id, value) for each active station, sorted by station_id. Pick the latest non-null reading by timestamp, breaking ties by highest reading id. Show NULL in both reading fields for stations without usable data.",
        "files": {
            "schema.sql": """CREATE TABLE station(id INTEGER PRIMARY KEY, active INTEGER);
CREATE TABLE reading(id INTEGER PRIMARY KEY, station_id INTEGER, timestamp INTEGER, value REAL);
"""
        },
        "check": """
import sqlite3
from pathlib import Path
db = sqlite3.connect(':memory:')
db.executescript(Path('schema.sql').read_text())
query = Path('latest.sql').read_text()
assert db.execute(query).fetchall() == []
db.executescript('''INSERT INTO station VALUES (9,1),(3,1),(4,0),(6,1),(2,1);
INSERT INTO reading VALUES (9,3,200,7),(8,3,200,8),(10,3,100,2),(11,3,300,NULL),
(12,4,500,7),(13,6,300,NULL),(14,2,400,0),(15,2,100,6);''')
got = db.execute(query).fetchall()
assert got == [(2,14,0),(3,9,7),(6,None,None),(9,None,None)], got
""",
        "reference": write(
            "latest.sql",
            """SELECT s.id,r.id,r.value FROM station s
LEFT JOIN reading r ON r.id=(
    SELECT id FROM reading WHERE station_id=s.id AND value IS NOT NULL
    ORDER BY timestamp DESC,id DESC LIMIT 1
)
WHERE s.active=1 ORDER BY s.id;
""",
        ),
    },
    {
        "id": "leaflet",
        "category": "development",
        "size": "medium",
        "task": "Teach the Makefile to build out/flyer.txt by default from copy.txt using render.py and layout.txt. Create out if needed. Rebuild when any of those three inputs changes, skip rendering on unchanged builds, and add make clean to remove the generated file even if a file named clean exists.",
        "files": {
            "Makefile": "PYTHON = python3\n",
            "copy.txt": "Festival\n",
            "layout.txt": "[{}]\n",
            "render.py": """# python3 render.py COPY LAYOUT > OUTPUT
import sys
from pathlib import Path

copy, layout = map(Path, sys.argv[1:])
print(layout.read_text().format(copy.read_text().strip()), end='')
""",
        },
        "check": r"""
import os, shutil, subprocess, tempfile
from pathlib import Path
tmp = tempfile.TemporaryDirectory()
for name in ['Makefile','layout.txt','copy.txt','render.py']:
    shutil.copy(name,tmp.name)
os.chdir(tmp.name)
def make(*args):
    subprocess.run(['make',*args],check=True)
out = Path('out/flyer.txt')
make()
assert out.read_text()=='[Festival]\n', 'initial build'
for name,source,want in [('copy.txt','Fair','[Fair]\n'),('layout.txt','{}!\n','Fair!\n'),('render.py',Path('render.py').read_text()+"\nprint('v2')\n",'Fair!\nv2\n')]:
    before = out.stat().st_mtime_ns
    make()
    assert out.stat().st_mtime_ns == before, 'rebuilt without changes'
    Path(name).write_text(source)
    os.utime(out,(50000,50000))
    for other in ['layout.txt','copy.txt','render.py']:
        if other != name: os.utime(other,(40000,40000))
    make()
    assert out.read_text()==want, (name,out.read_text())
Path('clean').touch()
make('clean')
assert not out.exists(), 'clean left flyer'
""",
        "reference": write(
            "Makefile",
            """PYTHON = python3

out/flyer.txt: copy.txt layout.txt render.py
	mkdir -p out
	$(PYTHON) render.py copy.txt layout.txt > $@

.PHONY: clean
clean:
	rm -f out/flyer.txt
""",
        ),
    },
    {
        "id": "seatshares",
        "category": "development",
        "size": "medium",
        "task": "Implement allocate(seats, votes) in council.py for a student election. Return a list of seats per party in input order. For nonnegative integer seats and a list of nonnegative integer vote counts with positive sum, floor each proportional share then give one extra seat to each party with the largest fractional remainders until filled. Break ties by earlier input position. Keep shares exact even for very large votes.",
        "files": {"council.py": "def allocate(seats, votes):\n    raise NotImplementedError\n"},
        "check": """
from council import allocate
for seats,votes,want in [(0,[1],[0]),(4,[2,2,2],[2,1,1]),(7,[0,3,4,6],[0,2,2,3]),(2,[1,7,2],[0,2,0]),(1,[10**20,10**20+1],[0,1]),(9,[1,3,5],[1,3,5])]:
    got = allocate(seats,votes)
    assert got == want, (seats,votes,got,want)
""",
        "reference": write(
            "council.py",
            """def allocate(seats, votes):
    total = sum(votes)
    shares = [divmod(v*seats,total) for v in votes]
    result = [s for s,r in shares]
    order = sorted(range(len(votes)), key=lambda i: -shares[i][1])
    for i in order[:seats-sum(result)]:
        result[i] += 1
    return result
""",
        ),
    },
]
