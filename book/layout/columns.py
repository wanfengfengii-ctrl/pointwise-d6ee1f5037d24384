from dataclasses import dataclass

from book.common import Problem


@dataclass(frozen=True)
class ColumnSpec:
    column: str
    page: str
    rank: int
    width: int
    height: int


def validate_dimensions(width, height):
    for field, value in (('width', width), ('height', height)):
        if type(value) is not int or not 1 <= value <= 2**63 - 1:
            raise Problem('invalid_dimension', field=field)
    return width, height


def save_column(db, round_id, column):
    db.execute('''INSERT INTO columns (round_id, column_id, page, rank, width, height)
                  VALUES (?, ?, ?, ?, ?, ?)
                  ON CONFLICT(round_id, column_id) DO UPDATE SET
                  width = excluded.width, height = excluded.height''',
               (round_id, column.column, column.page, column.rank, column.width, column.height))


def remove_column(db, round_id, column):
    db.execute('DELETE FROM columns WHERE round_id = ? AND column_id = ?', (round_id, column))


_SELECT = 'SELECT column_id AS "column", page, rank, width, height FROM columns WHERE round_id = ?'


def read_column(db, round_id, column):
    row = db.execute(_SELECT + ' AND column_id = ?', (round_id, column)).fetchone()
    return ColumnSpec(**row) if row else None


def list_columns(db, round_id, page=None):
    if page is None:
        rows = db.execute(_SELECT + ' ORDER BY page, rank', (round_id,))
    else:
        rows = db.execute(_SELECT + ' AND page = ? ORDER BY rank', (round_id, page))
    return [ColumnSpec(**row) for row in rows]


def init_column_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS columns (
        round_id TEXT NOT NULL,
        column_id TEXT NOT NULL,
        page TEXT NOT NULL,
        rank INTEGER NOT NULL,
        width INTEGER NOT NULL CHECK (width > 0),
        height INTEGER NOT NULL CHECK (height > 0),
        PRIMARY KEY (round_id, column_id),
        UNIQUE (round_id, page, rank),
        FOREIGN KEY (round_id, page) REFERENCES pages(round_id, page)
    )''')
