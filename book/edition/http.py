import argparse
from dataclasses import asdict
from urllib.parse import urlsplit

from book.catalog.copies import init_copy_schema
from book.catalog.freeze import freeze_submission, init_submission_schema, read_submission
from book.catalog.revisions import read_original_revision
from book.catalog.sources import read_source
from book.common import JsonHandler, LocalServer, Problem, encode, identifier, transaction
from book.edition.preview import build_preview
from book.edition.readback import read_print_handoff
from book.edition.seal import init_seal_schema, is_round_sealed, read_seal_receipt, seal_edition
from book.layout.rounds import create_round, init_layout_schema, revise_columns
from book.merge.intake import init_intake_schema, issue_proof_grant, query_operation, receive_operation
from book.merge import swaps
from book.merge.swaps import init_swap_schema, parse_swap_request, read_swap_status, run_swap
from book.merge.text import init_current_text_schema, read_current_text


def initialize_formal_store(database):
    with transaction(database, write=True) as db:
        init_submission_schema(db)
        init_layout_schema(db)
        init_copy_schema(db)
        init_current_text_schema(db)
        init_intake_schema(db)
        init_seal_schema(db)
        init_swap_schema(db)


class EditionRequestHandler(JsonHandler):
    def _respond(self):
        try:
            path = tuple(urlsplit(self.path).path.strip('/').split('/'))
            body = self._read_body() if self.command in ('POST', 'PATCH') else None
            # Swap orchestration makes outbound HTTP calls, so it must not hold a write lock.
            if self.command == 'POST' and path == ('swaps',):
                status, result = run_swap(self.server.database, parse_swap_request(body))
            elif self.command == 'GET' and len(path) == 2 and path[0] == 'swaps':
                with transaction(self.server.database) as db:
                    status, result = read_swap_status(db, path[1])
            else:
                result = self._route_with_lock(path, body)
                status = 200
                if self.command == 'POST' and path == ('seals',) and result.get('status') == 'pending':
                    with transaction(self.server.database) as db:
                        if swaps.has_pending_swap(db, result['round']):
                            status = 202
        except Problem as error:
            status, result = error.status, error.payload()
        payload = encode(result).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _respond
    do_POST = _respond
    do_PATCH = _respond

    def _route_with_lock(self, path, body):
        with transaction(self.server.database, write=self.command in ('POST', 'PATCH')) as db:
            return self.route(db, self.command, path, body)

    def route(self, db, method, path, body):
        match method, path:
            case 'POST', ('submissions',):
                return asdict(freeze_submission(db, body))
            case 'GET', ('submissions', submission):
                return asdict(read_submission(db, submission))
            case 'GET', ('originals', entry, revision):
                original = read_original_revision(db, entry, revision)
                if original is None:
                    raise Problem('unknown_revision', 404)
                source = read_source(db, entry, revision)
                return {**asdict(original), 'source': source.source}
            case 'POST', ('rounds',):
                layout = create_round(db, body)
                return asdict(build_preview(db, layout.round_id))
            case 'PATCH', ('rounds', round_id, 'columns'):
                if is_round_sealed(db, round_id):
                    raise Problem('round_sealed', 409)
                revise_columns(db, round_id, body, lambda entry: read_current_text(db, round_id, entry).text)
                return asdict(build_preview(db, round_id))
            case 'GET', ('previews', round_id):
                return asdict(build_preview(db, round_id))
            case 'POST', ('previews', round_id):
                identifier(round_id, 'round')
                return issue_proof_grant(db, round_id, body, lambda: asdict(build_preview(db, round_id)))
            case 'POST', ('intake',):
                return receive_operation(db, body, lambda round_id: is_round_sealed(db, round_id))
            case 'GET', ('receipts', op):
                return query_operation(db, op)
            case 'POST', ('seals',):
                return seal_edition(db, body).result
            case 'GET', ('seals', request):
                receipt = read_seal_receipt(db, request)
                if receipt is None:
                    raise Problem('unknown_seal_request', 404)
                return receipt.result
            case 'GET', ('editions', edition):
                return asdict(read_print_handoff(db, edition))
            case _:
                raise Problem('unknown_route', 404)


def serve_edition(database, port=0):
    initialize_formal_store(database)
    return LocalServer(EditionRequestHandler, database, port)


def main():
    parser = argparse.ArgumentParser(description='Formal exhibition handout service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    with serve_edition(args.db, args.port) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
