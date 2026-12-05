"""Manual edge-case checks for the dual-desk swap contract in SWAP.md."""
import json

import swap_workbench as wb


def check(name, condition, detail=None):
    if not condition:
        raise AssertionError((name, detail))
    print("ok -", name)


def main():
    with wb.workshop() as (formal, a, b):
        swap = {"swap": "W", "round": "R", "entry": "X", "desks": [
            {"proof": "PA", "url": a.url}, {"proof": "PB", "url": b.url}]}

        # --- validation: 400 family -------------------------------------------------
        code, reply = formal.request("/swaps", {**swap, "desks": [{"proof": "PA", "url": a.url}]})
        check("one desk -> 400", code == 400, (code, reply))
        code, reply = formal.request("/swaps", {**swap, "swap": "bad id!"})
        check("bad identifier -> 400", code == 400, (code, reply))
        code, reply = formal.request("/swaps", {**swap,
                                                "desks": [{"proof": "PA", "url": "http://evil.example"},
                                                          {"proof": "PB", "url": b.url}]})
        check("non-loopback url -> 400", code == 400, (code, reply))
        code, reply = formal.request("/swaps", {"swap": "W", "round": "R", "entry": "X"})
        check("missing field -> 400", code == 400, (code, reply))
        code, reply = formal.request("/swaps", "not-a-dict")
        check("non-object body -> 400", code == 400, (code, reply))

        # --- unknown references: 404 ------------------------------------------------
        code, reply = formal.request("/swaps", {**swap, "swap": "W1", "round": "Nope"})
        check("unknown round -> 404", code == 404, (code, reply))
        code, reply = formal.request("/swaps", {**swap, "swap": "W2", "proofs_ignored": 1})
        check("unexpected field -> 400", code == 400, (code, reply))
        code, reply = formal.request("/swaps", {"swap": "W3", "round": "R", "entry": "X", "desks": [
            {"proof": "GHOST", "url": a.url}, {"proof": "PB", "url": b.url}]})
        check("unknown proof grant -> 404", code == 404, (code, reply))
        code, reply = formal.request("/swaps", {**swap, "swap": "W4", "entry": "MISSING"})
        check("entry absent from grant -> 404", code == 404, (code, reply))
        code, reply = formal.request("/swaps/never-seen")
        check("unknown swap query -> 404", code == 404, (code, reply))

        # --- structural conflicts: 409 ----------------------------------------------
        same_proof = {"swap": "W5", "round": "R", "entry": "X", "desks": [
            {"proof": "PA", "url": a.url}, {"proof": "PA", "url": b.url}]}
        code, reply = formal.request("/swaps", same_proof)
        check("two grants same proof -> 409", code == 409, (code, reply))

        # A second proof opened with the same station identifier as PA ("a").
        from pathlib import Path
        from tempfile import mkdtemp
        c = wb.Desk(lambda port: wb.serve_proof(Path(mkdtemp()) / "c.sqlite", formal.url, port)).start()
        c.expect("/proofs", {"round": "R", "proof": "PC", "station": "a"})
        same_station = {"swap": "W6", "round": "R", "entry": "X", "desks": [
            {"proof": "PA", "url": a.url}, {"proof": "PC", "url": c.url}]}
        code, reply = formal.request("/swaps", same_station)
        check("same station -> 409", code == 409, (code, reply))

        # --- happy path --------------------------------------------------------------
        first = wb.edit(a, "PA", "EA", "甲稿")
        second = wb.edit(b, "PB", "EB", "乙稿")
        original_receipt = formal.expect("/intake", second)
        wb.edit(b, "PB", "EB2", "乙稿")
        code, reply = formal.request("/swaps", swap)
        check("swap accepted 200", code == 200 and reply == {"swap": "W", "status": "swapped"}, (code, reply))
        code, reply = formal.request("/swaps/W")
        check("query terminal 200", code == 200 and reply["status"] == "swapped", (code, reply))

        # GET must not change anything: repeat returns identical receipt.
        code, again = formal.request("/swaps/W")
        check("query is read-only", again == reply)

        # --- conflicts after a registered swap --------------------------------------
        code, reply = formal.request("/swaps", {**swap, "entry": "Y"})
        check("same id different params -> 409", code == 409, (code, reply))
        code, reply = formal.request("/swaps", {**swap, "swap": "W7"})
        check("second swap same round -> 409", code == 409, (code, reply))
        code, reply = formal.request("/swaps", swap)
        check("same id same params replays receipt", code == 200 and reply == {"swap": "W", "status": "swapped"})

        # --- proof-side handoff ------------------------------------------------------
        da, db_view = wb.draft(a, "PA"), wb.draft(b, "PB")
        check("PA now holds B text", da["text"] == "乙稿", da)
        check("PB now holds A text", db_view["text"] == "甲稿", db_view)
        check("PA handoff origin", da["handoff"] == {"swap": "W", "from_proof": "PB", "from_op": "EB2"}, da)
        check("PB handoff origin", db_view["handoff"] == {"swap": "W", "from_proof": "PA", "from_op": "EA"}, db_view)
        check("original op packets still readable",
              a.expect("/operations/EA") == first and b.expect("/operations/EB") == second)

        # --- formal text untouched ---------------------------------------------------
        check("formal text unchanged", wb.placed(formal.expect("/previews/R"))["text"] == "乙稿")

        # --- old op intake rules -----------------------------------------------------
        code, reply = formal.request("/intake", first)
        check("first-time late old edit -> 409", code == 409, (code, reply))
        code, replay = formal.request("/intake", first)
        check("repeated old edit stays 409", code == 409 and replay == reply)
        check("already-accepted old op replays receipt",
              formal.expect("/intake", second) == original_receipt)

        # --- new op intake carries handoff and still checks column height ------------
        good = wb.edit(a, "PA", "NA", "乙稿续校")
        receipt = formal.expect("/intake", good)
        check("new op accepted with handoff",
              receipt["status"] == "accepted"
              and receipt["handoff"] == {"swap": "W", "from_proof": "PB", "from_op": "EB2"}, receipt)
        long = wb.edit(b, "PB", "LONG", "甲" * 9)
        rejected = formal.expect("/intake", long)
        check("overflow still rejected with handoff",
              rejected["status"] == "rejected" and rejected["reason"] == "column_overflow"
              and rejected["handoff"] == {"swap": "W", "from_proof": "PA", "from_op": "EA"}, rejected)

        # --- other entry unaffected --------------------------------------------------
        other = wb.edit(a, "PA", "EY", "仍可校", entry="Y")
        other_receipt = formal.expect("/intake", other)
        check("other entry proceeds normally", other_receipt["status"] == "accepted", other_receipt)
        check("other entry receipt has no handoff", "handoff" not in other_receipt, other_receipt)

        # --- sealed round refuses new swap -------------------------------------------
        wb.seal(formal, "R", "press")
        code, reply = formal.request("/swaps", {**swap, "swap": "after-seal"})
        check("new swap after sealing -> 409", code == 409, (code, reply))
        c.stop()


def interrupted():
    with wb.workshop() as (formal, a, b):
        wb.edit(a, "PA", "EA", "甲稿")
        wb.edit(b, "PB", "EB", "乙稿")
        formal.expect("/intake", b.expect("/operations/EB"))
        swap = {"swap": "W", "round": "R", "entry": "X", "desks": [
            {"proof": "PA", "url": a.url}, {"proof": "PB", "url": b.url}]}

        b.stop()
        code, reply = formal.request("/swaps", swap)
        check("unreachable desk -> 202 pending", code == 202 and reply["status"] == "pending", (code, reply))
        code, reply = formal.request("/swaps/W")
        check("pending query 202", code == 202 and reply["status"] == "pending", (code, reply))
        # Querying never advances the swap.
        code, reply = formal.request("/swaps/W")
        check("query does not advance", code == 202)
        code, reply = formal.request("/seals", {"round": "R", "request": "press"})
        check("seal while pending -> 202", code == 202 and reply["status"] == "pending", (code, reply))

        # Restart everything and resume with the same id and params.
        b.start()
        reply = wb.complete_swap(formal, swap)
        check("resume completes", reply == {"swap": "W", "status": "swapped"}, reply)
        check("drafts exchanged after resume",
              wb.draft(a, "PA")["text"] == "乙稿" and wb.draft(b, "PB")["text"] == "甲稿")
        # Seal can now continue under the original request id.
        sealed = formal.expect("/seals", {"round": "R", "request": "press"})
        check("seal resumes under same request", sealed["status"] == "sealed", sealed)


if __name__ == "__main__":
    main()
    interrupted()
    print(json.dumps({"case": "swap-edge-cases", "result": "PASS"}, ensure_ascii=False))
