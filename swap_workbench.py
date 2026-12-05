import argparse
import json
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep

from book.common import request_json, running_server
from book.edition.http import serve_edition
from book.proof.http import serve_proof


class Desk:
    def __init__(self, factory, port=0):
        self.factory = factory
        self.port = port
        self.server = None

    def start(self):
        self.server = running_server(self.factory(self.port))
        self.url = self.server.__enter__()
        self.port = int(self.url.rsplit(":", 1)[1])
        return self

    def stop(self):
        if self.server is not None:
            self.server.__exit__(None, None, None)
            self.server = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    def request(self, path, body=None):
        return request_json(self.url, path, "GET" if body is None else "POST", body)

    def expect(self, path, body=None, status=200):
        code, result = self.request(path, body)
        assert code == status, (path, status, code, result)
        return result


def seed(formal):
    formal.expect("/submissions", {"submission": "S", "entries": [
        {"entry": "X", "text": "原", "source": "展签登记 X"},
        {"entry": "Y", "text": "旁签", "source": "展签登记 Y"},
    ]})
    for round_id in ("R", "Old"):
        formal.expect("/rounds", {"round": round_id, "submission": "S", "pages": [
            {"page": "one", "columns": [{"column": "east", "width": 4, "height": 2},
                                         {"column": "west", "width": 4, "height": 2}]}
        ], "placements": [{"entry": "X", "column": "east"}, {"entry": "Y", "column": "west"}]})


@contextmanager
def workshop():
    with TemporaryDirectory(prefix="handout-swap-") as temp, ExitStack() as stack:
        root = Path(temp)
        formal = stack.enter_context(Desk(lambda port: serve_edition(root / "formal.sqlite", port)))
        seed(formal)
        a = stack.enter_context(Desk(lambda port: serve_proof(root / "a.sqlite", formal.url, port)))
        b = stack.enter_context(Desk(lambda port: serve_proof(root / "b.sqlite", formal.url, port)))
        for desk, proof, station in ((a, "PA", "a"), (b, "PB", "b")):
            desk.expect("/proofs", {"round": "R", "proof": proof, "station": station})
        yield formal, a, b


def edit(desk, proof, op, text, entry="X"):
    return desk.expect("/operations", {"proof": proof, "op": op, "kind": "edit", "entry": entry, "text": text})


def placed(preview, entry="X"):
    return next(row for page in preview["pages"] for col in page["columns"]
                for row in col["entries"] if row["entry"] == entry)


def draft(desk, proof):
    return next(row for row in desk.expect(f"/proofs/{proof}")["draft"] if row["entry"] == "X")


def seal(formal, round_id, request):
    result = formal.expect("/seals", {"round": round_id, "request": request})
    assert result["status"] == "sealed", result
    preview = formal.expect(f"/previews/{round_id}")
    edition = result["edition"]
    handoff = formal.expect(f"/editions/{edition}")
    assert handoff["seal"] == result and handoff["preview"] == preview, handoff
    return handoff


def baseline():
    with workshop() as (formal, a, b):
        first = edit(a, "PA", "EA", "甲稿")
        second = edit(b, "PB", "EB", "乙稿")
        prior = formal.expect("/intake", second)
        assert prior["status"] == "accepted" and placed(formal.expect("/previews/R"))["text"] == "乙稿"
        late = formal.expect("/intake", first)
        assert late["status"] == "accepted" and formal.expect("/intake", second) == prior
        handoff = seal(formal, "R", "press")
        actual = placed(handoff["preview"])["text"]
        assert actual == "甲稿", actual
        print(json.dumps({"case": "ordinary-intake", "first": prior["status"],
                          "later": late["status"], "printed": actual}, ensure_ascii=False))


def complete_swap(formal, swap):
    deadline = monotonic() + 12
    while True:
        code, reply = formal.request("/swaps", swap)
        if code == 200:
            assert reply["status"] == "swapped", reply
            return reply
        assert code == 202 and reply["status"] == "pending", (code, reply)
        if monotonic() >= deadline:
            raise AssertionError(("swap still pending", reply))
        sleep(0.1)


def exchange(interrupted):
    with workshop() as (formal, a, b):
        old_print = seal(formal, "Old", "old-press")
        first = edit(a, "PA", "EA", "甲稿")
        second = edit(b, "PB", "EB", "乙稿")
        original_receipt = formal.expect("/intake", second)
        assert original_receipt["status"] == "accepted", original_receipt
        edit(b, "PB", "EB2", "乙稿")
        swap = {"swap": "W", "round": "R", "entry": "X", "desks": [
            {"proof": "PA", "url": a.url}, {"proof": "PB", "url": b.url}]}
        press = {"round": "R", "request": "press"}
        before = "乙稿"
        early_receipt = None
        if interrupted:
            b.stop()
            pending = formal.expect("/swaps", swap, status=202)
            assert pending["status"] == "pending", pending
            pending = formal.expect("/swaps/W", status=202)
            assert pending["status"] == "pending", pending
            pending_seal = formal.expect("/seals", press, status=202)
            assert pending_seal["status"] == "pending", pending_seal
            ordinary = edit(a, "PA", "EY", "仍可校", entry="Y")
            assert formal.expect("/intake", ordinary)["status"] == "accepted"
            assert placed(formal.expect("/previews/R"), "Y")["text"] == "仍可校"
            code, result = formal.request("/intake", first)
            if code == 200:
                assert result["status"] == "accepted", result
                before, early_receipt = "甲稿", result
            else:
                assert code == 202 and result["status"] == "pending", (code, result)
            assert placed(formal.expect("/previews/R"))["text"] == before
            formal.stop()
            a.stop()
            formal.start()
            a.start()
            b.start()

        # Keep the first reply only as the test oracle for a caller that loses it.
        discarded_reply = complete_swap(formal, swap)
        formal.stop()
        formal.start()
        reply = formal.expect("/swaps", swap)
        assert reply == discarded_reply == formal.expect("/swaps/W"), reply
        assert placed(formal.expect("/previews/R"))["text"] == before
        formal.expect("/swaps", {**swap, "entry": "Y"}, status=409)

        formal.stop()
        a.stop()
        b.stop()
        a.start()
        b.start()
        origins = ({"swap": "W", "from_proof": "PB", "from_op": "EB2"},
                   {"swap": "W", "from_proof": "PA", "from_op": "EA"})
        assert (draft(a, "PA")["text"], draft(b, "PB")["text"]) == ("乙稿", "甲稿")
        assert (draft(a, "PA")["handoff"], draft(b, "PB")["handoff"]) == origins
        assert a.expect("/operations/EA") == first and b.expect("/operations/EB") == second
        next_a = edit(a, "PA", "NA", "乙稿续校")
        next_b = edit(b, "PB", "NB", "甲稿续校")
        too_long = edit(b, "PB", "LONG", "甲" * 9)
        formal.start()
        assert formal.expect("/swaps", swap) == reply
        assert draft(a, "PA")["text"] == "乙稿续校" and draft(b, "PB")["text"] == "甲" * 9
        assert formal.expect("/intake", second) == original_receipt
        if early_receipt is None:
            formal.expect("/intake", first, status=409)
        else:
            assert formal.expect("/intake", first) == early_receipt
        assert placed(formal.expect("/previews/R"))["text"] == before
        accepted_b = formal.expect("/intake", next_b)
        assert accepted_b["status"] == "accepted" and accepted_b["handoff"] == origins[1], accepted_b
        assert placed(formal.expect("/previews/R"))["text"] == "甲稿续校"
        accepted_a = formal.expect("/intake", next_a)
        assert accepted_a["status"] == "accepted" and accepted_a["handoff"] == origins[0], accepted_a
        bad = formal.expect("/intake", too_long)
        assert bad["status"] == "rejected" and bad["reason"] == "column_overflow", bad
        assert bad["handoff"] == origins[1], bad
        printed = seal(formal, "R", "press")
        assert placed(printed["preview"])["text"] == "乙稿续校"
        assert formal.expect("/editions/print-Old") == old_print
        formal.expect("/swaps", {**swap, "swap": "new-after-seal"}, status=409)
        print(json.dumps({"case": "resume" if interrupted else "swap", "receipt": accepted_a,
                          "rejected": bad["reason"], "printed": placed(printed["preview"])["text"]},
                         ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("start", "baseline", "swap"))
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1",))
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    if args.mode == "baseline":
        baseline()
    elif args.mode == "swap":
        exchange(interrupted=False)
        exchange(interrupted=True)
    else:
        with TemporaryDirectory(prefix="handout-api-") as temp:
            database = Path(temp) / "formal.sqlite"
            with Desk(lambda port: serve_edition(database, port), args.port) as formal:
                seed(formal)
                try:
                    Event().wait()
                except KeyboardInterrupt:
                    pass


if __name__ == "__main__":
    main()
