import quiz_core as qc


def test_deleted_track_goes_to_trash_and_comes_back_with_its_settings(tmp_path):
    ws = qc.Workspace(tmp_path)
    slug = ws.create("Квиз", {"tracks": [qc.new_track(id="a", start=42.0), qc.new_track(id="b")]})

    p = ws.remove_track(slug, "a")
    assert [t["id"] for t in p["tracks"]] == ["b"]
    assert [t["id"] for t in p["deleted_tracks"]] == ["a"]

    p = ws.restore_track(slug, "a")
    assert [t["id"] for t in p["tracks"]] == ["b", "a"]
    assert p["tracks"][1]["start"] == 42.0
    assert p["deleted_tracks"] == []
