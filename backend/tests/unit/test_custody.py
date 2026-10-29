from app.security import custody


def fetcher(rows: dict):
    calls = []

    def fetch(mark):
        calls.append(mark)
        return rows.get(mark)
    fetch.calls = calls
    return fetch


# A delivered to B (m1), B re-shared to C (m2), C re-shared to D (m3)
ROWS = {
    "m3": {"sender_id": "C", "parent_mark_id": "m2"},
    "m2": {"sender_id": "B", "parent_mark_id": "m1"},
    "m1": {"sender_id": "A", "parent_mark_id": None},
}


def test_chain_walks_to_the_original_newest_first():
    rows = custody.chain(fetcher(ROWS), "m3")
    assert [r["sender_id"] for r in rows] == ["C", "B", "A"]


def test_chain_of_nothing():
    assert custody.chain(fetcher(ROWS), None) == []
    assert custody.chain(fetcher({}), "unknown") == []


def test_chain_stops_where_the_log_is_gone():
    rows = custody.chain(fetcher({"m3": ROWS["m3"]}), "m3")
    assert [r["sender_id"] for r in rows] == ["C"]


def test_chain_stops_on_a_cycle():
    f = fetcher({"x": {"sender_id": "A", "parent_mark_id": "y"}, "y": {"sender_id": "B", "parent_mark_id": "x"}})
    assert len(custody.chain(f, "x")) == 2
    assert f.calls == ["x", "y"]


def test_chain_is_capped_at_max_depth():
    rows = {f"m{i}": {"sender_id": f"S{i}", "parent_mark_id": f"m{i + 1}"} for i in range(20)}
    assert len(custody.chain(fetcher(rows), "m0")) == custody.MAX_DEPTH


def test_chain_returns_copies():
    rows = custody.chain(fetcher(ROWS), "m1")
    rows[0]["sender_id"] = "changed"
    assert ROWS["m1"]["sender_id"] == "A"


def test_root_sender_is_the_original_owner():
    assert custody.root_sender(custody.chain(fetcher(ROWS), "m3")) == "A"
    assert custody.root_sender([]) is None


def test_distributors_lists_resharers_oldest_first_ending_with_sharer():
    rows = custody.chain(fetcher(ROWS), "m3")
    assert custody.distributors(rows, "D") == ["B", "C", "D"]


def test_distributors_skips_the_owner_and_duplicates():
    rows = custody.chain(fetcher(ROWS), "m3")
    assert custody.distributors(rows, "A") == ["B", "C"]   # owner sharing again isn't a distributor
    assert custody.distributors(rows, "C") == ["B", "C"]   # no duplicates


def test_upstream_index():
    rows = custody.chain(fetcher(ROWS), "m3")
    assert custody.upstream_index(rows, "C") == 0   # their own delivery leaked
    assert custody.upstream_index(rows, "A") == 2
    assert custody.upstream_index(rows, "Z") is None


def test_forensics_lookup_rejects_invalid_hex_prefixes():
    from unittest.mock import MagicMock

    from app.jobs.forensics import _lookup

    mock_db = MagicMock()
    # 5-character non-hex strings including SQL LIKE wildcards (%, _)
    assert _lookup(mock_db, "%1234", "user-uuid") is None
    assert _lookup(mock_db, "1234%", "user-uuid") is None
    assert _lookup(mock_db, "____1", "user-uuid") is None
    assert _lookup(mock_db, "1234g", "user-uuid") is None
    # DB execute should not even be called when prefix is not valid hex
    mock_db.execute.assert_not_called()


def test_forensics_lookup_rejects_ambiguous_multiple_candidates(monkeypatch):
    from unittest.mock import MagicMock

    from app.jobs import forensics
    from app.jobs.forensics import _lookup

    mock_db = MagicMock()
    # Mock db.execute().scalars().all() to return 2 candidates
    mock_db.execute.return_value.scalars.return_value.all.return_value = ["1234500000000001", "1234500000000002"]

    # When both candidates have the user in custody chain -> ambiguous -> returns None
    monkeypatch.setattr(forensics.custody, "upstream_index", lambda rows, uid: 0)
    full_row = {
        "mark_id": "1234500000000001",
        "sender_id": "u1",
        "parent_mark_id": None,
        "recipient_email": "r@example.com",
        "share_id": "s1",
        "package_id": "p1",
        "file_name": "f.jpg",
        "mode": "embed",
        "downloaded_at": "2026-01-01",
    }
    monkeypatch.setattr(forensics, "_mark_row", lambda db, m: {**full_row, "mark_id": m})

    assert _lookup(mock_db, "12345", "u1") is None

    # When only one candidate has the user in custody chain -> unambiguous -> succeeds
    monkeypatch.setattr(
        forensics.custody,
        "upstream_index",
        lambda rows, uid: 0 if rows and rows[0].get("mark_id") == "1234500000000001" else None,
    )
    monkeypatch.setattr(forensics, "_jsonable", lambda v: v)
    monkeypatch.setattr(forensics, "_account_email", lambda db, uid: "u1@example.com")
    res = _lookup(mock_db, "12345", "u1")
    assert res is not None
    assert res["mark_id"] == "1234500000000001"


