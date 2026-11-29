"""Consistent online backup of the SQLite database.

    python scripts/backup_db.py /data/app.db /data/backup-$(date +%F).db
"""
import sqlite3
import sys

src, dst = sys.argv[1], sys.argv[2]
with sqlite3.connect(src) as s, sqlite3.connect(dst) as d:
    s.backup(d)
print(f"Backed up {src} to {dst}")
