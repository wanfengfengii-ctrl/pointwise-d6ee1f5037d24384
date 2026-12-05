from dataclasses import dataclass


@dataclass(frozen=True)
class PageSpec:
    page: str
    rank: int


def save_pages(db, round_id, pages):
    db.executemany('INSERT INTO pages VALUES (?, ?, ?)',
                   ((round_id, page.page, page.rank) for page in pages))


def list_pages(db, round_id):
    rows = db.execute('SELECT page, rank FROM pages WHERE round_id = ? ORDER BY rank', (round_id,))
    return [PageSpec(**row) for row in rows]


def init_page_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS pages (
        round_id TEXT NOT NULL REFERENCES layout_rounds(round_id),
        page TEXT NOT NULL,
        rank INTEGER NOT NULL,
        PRIMARY KEY (round_id, page),
        UNIQUE (round_id, rank)
    )''')
