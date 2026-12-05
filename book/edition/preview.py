from dataclasses import asdict, dataclass

from book.catalog.copies import read_entry_source
from book.layout.columns import list_columns
from book.layout.fit import measure_text_lines
from book.layout.pages import list_pages
from book.layout.placement import list_positions
from book.layout.rounds import read_round
from book.merge.text import read_current_text


@dataclass(frozen=True)
class PreviewEntry:
    entry: str
    text: str
    root: str
    revision: str
    source: str
    origin: str | None
    lines: int


@dataclass(frozen=True)
class EditionPreview:
    round: str
    submission: str
    pages: list[dict]


def build_preview(db, round_id):
    layout = read_round(db, round_id)
    pages = []
    for page in list_pages(db, round_id):
        columns = []
        for column in list_columns(db, round_id, page.page):
            entries = []
            for item in list_positions(db, round_id, column.column):
                text = read_current_text(db, round_id, item.entry).text
                source = read_entry_source(db, round_id, layout.submission, item.entry)
                entries.append(PreviewEntry(item.entry, text, source.root, source.revision,
                                            source.source, source.origin, measure_text_lines(text, column.width)))
            columns.append({'column': column.column, 'width': column.width, 'height': column.height,
                            'used': sum(entry.lines for entry in entries),
                            'entries': [asdict(entry) for entry in entries]})
        pages.append({'page': page.page, 'columns': columns})
    return EditionPreview(round_id, layout.submission, pages)
