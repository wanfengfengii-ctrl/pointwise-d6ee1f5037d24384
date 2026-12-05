from book.common import Problem


def measure_text_lines(text, width):
    segments = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    return sum(max(1, (len(segment) + width - 1) // width) for segment in segments)


def measure_column_lines(texts, width):
    return sum(measure_text_lines(text, width) for text in texts)


def require_column_fit(column, texts):
    used = measure_column_lines(texts, column.width)
    if used > column.height:
        raise Problem('column_overflow', column=column.column, height=column.height, used=used)
    return used
