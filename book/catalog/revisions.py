from dataclasses import dataclass

from book.common import Problem


@dataclass(frozen=True)
class OriginalRevision:
    entry: str
    revision: str
    text: str


def read_original_revision(db, entry, revision):
    row = db.execute('''SELECT entry, revision, text FROM original_revisions
                        WHERE entry = ? AND revision = ?''', (entry, revision)).fetchone()
    return OriginalRevision(**row) if row else None


def save_original_revision(db, original):
    existing = read_original_revision(db, original.entry, original.revision)
    if existing is None:
        db.execute('INSERT INTO original_revisions VALUES (?, ?, ?)',
                   (original.entry, original.revision, original.text))
    elif existing != original:
        raise Problem('revision_conflict', 409, entry=original.entry, revision=original.revision)


def init_revision_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS original_revisions (
        entry TEXT NOT NULL REFERENCES catalog_entries(entry),
        revision TEXT NOT NULL,
        text TEXT NOT NULL,
        PRIMARY KEY (entry, revision)
    )''')
