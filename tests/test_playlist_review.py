import threading
import time

import pytest

from lightshow.analysis import Section, save_manual
from lightshow.autoloops_bank import autoloop_bank
from lightshow.engine import render
from lightshow.grid import Grid
from lightshow.playlist_review import PlaylistReview, windows_for
from lightshow.proposals import Library
from lightshow.show import save_show
from lightshow.vdj_db import Track, _norm


def wait(review):
    limit = time.monotonic() + 8
    while (status := review.status())["running"]:
        assert time.monotonic() < limit, status
        time.sleep(0.01)
    return status


@pytest.fixture
def library(tmp_path, rig, monkeypatch):
    from lightshow import audio

    # Playlists can be entirely tested from known sections, without relying on a real library.
    monkeypatch.setattr(audio, "compute_energy", lambda *a, **k: None)
    return Library({}, tmp_path / "shows", tmp_path / "analysis", rig, autoloop_bank())


def add(library, tmp_path, name, *, kind="marker", exists=True):
    path = tmp_path / f"{name}.wav"
    if exists:
        path.write_bytes(b"not a real song")
    path = str(path)
    grid = Grid(120, 0.1)
    marks = [(grid.seconds_at(17), grid.seconds_at(33))] if kind == "marker" else []
    if kind == "incomplete":
        marks = [(grid.seconds_at(17), None)]
    library.tracks[_norm(path)] = Track(grid, grid.seconds_at(73), marks, path)
    return path


def test_playlist_prepares_only_drafts_and_prioritizes_uncertain_windows(library, tmp_path):
    marked = add(library, tmp_path, "Znak")
    guessed = add(library, tmp_path, "Nierozpoznany", kind="none")
    saved = add(library, tmp_path, "Zapisany")
    existing = add(library, tmp_path, "Czeka")
    unavailable = add(library, tmp_path, "Dysk odłączony", exists=False)
    unknown = str(tmp_path / "Brak siatki.wav")
    original = library.current_show(saved)
    save_show(original, library._saved(saved))
    saved_bytes = library._saved(saved).read_bytes()
    assert library.propose(existing, "inny projekt", contrast=0.25)["ok"]
    draft_bytes = library._proposal(existing).read_bytes()
    review = PlaylistReview()
    review.start("Mój set", [marked, guessed, saved, existing, unavailable, unknown, marked], library, style="bigroom")
    status = wait(review)
    rows = {r["path"]: r for r in status["rows"]}
    assert status["processed"] == status["total"] == 6
    assert [r["status"] for r in status["rows"][:3]] == ["review", "review", "ready"]
    assert rows[guessed]["windows"][0]["source"] == "guess"
    assert rows[guessed]["windows"][0]["drop_s"] is None
    assert rows[marked]["windows"][0]["drop"] == 33
    assert rows[marked]["windows"][0]["drop_s"] == 64.1
    assert rows[marked]["windows"][0]["to_s"] - rows[marked]["windows"][0]["from_s"] == pytest.approx(18)
    assert rows[saved]["status"] == "saved"
    assert rows[saved]["windows"][0]["drop"] == 33
    assert rows[unavailable]["status"] == rows[unknown]["status"] == "missing"
    assert library._saved(saved).read_bytes() == saved_bytes
    assert library._proposal(existing).read_bytes() == draft_bytes
    assert not library._saved(marked).exists()
    assert not library._proposal(guessed).exists()

    version = rows[marked]["proposal"]["version"]
    proposal = library.review_show(marked, version)
    base = library.review_show(marked, "original")
    assert [i for i in proposal.items if i.effect != "fade"] == base.items
    assert all(i.params["home"] is False for i in proposal.items if i.effect == "fade")
    assert render(proposal, library.rig, 50.1) == render(base, library.rig, 50.1)
    assert render(proposal, library.rig, 64.3) == render(base, library.rig, 64.3)
    assert render(proposal, library.rig, 59.0) != render(base, library.rig, 59.0)
    with pytest.raises(ValueError, match="propozycja się zmieniła"):
        library.review_show(marked, "stale")
    with pytest.raises(ValueError, match="nowszą"):
        library.accept(marked, "stale")
    assert not library._saved(marked).exists()

    # Starting again recovers the same draft even when the program has lost all in-memory state.
    replay = PlaylistReview()
    replay.start("Mój set", [marked], library)
    assert wait(replay)["rows"][0]["proposal"]["version"] == version
    library.accept(marked, version)
    review.resolved(marked, True)
    assert any(r["path"] == marked and r["status"] == "accepted" for r in review.status()["rows"])


def test_manual_marker_and_an_incomplete_marker_keep_different_confidence(library, tmp_path):
    manual = add(library, tmp_path, "Ręczny", kind="none")
    incomplete = add(library, tmp_path, "Przypuszczalny", kind="incomplete")
    save_manual(library.analysis_dir, manual, [Section("groove", 1, 23), Section("build", 23, 31), Section("drop", 31, 47)])
    review = PlaylistReview()
    review.start("Niepewne", [manual, incomplete], library)
    uncertain, exact = wait(review)["rows"]
    assert uncertain["status"] == "review" and uncertain["windows"][0]["confidence"] < 0.5
    assert uncertain["proposal"] is None
    assert exact["status"] == "ready" and exact["windows"][0]["drop"] == 31
    assert exact["windows"][0]["source"] == "manual"


@pytest.mark.parametrize("save", [False, True])
def test_new_save_or_agent_proposal_wins_if_written_during_analysis(library, tmp_path, monkeypatch, save):
    from lightshow import playlist_review

    marked = add(library, tmp_path, "W tle")
    captured, resume = threading.Event(), threading.Event()
    transition = playlist_review._transition

    def pause(show, sections):
        captured.set()
        assert resume.wait(5)
        return transition(show, sections)

    monkeypatch.setattr(playlist_review, "_transition", pause)
    review = PlaylistReview()
    review.start("Koncert", [marked], library, publish_lock=threading.Lock())
    try:
        assert captured.wait(5)
        assert review.status()["rows"][0]["status"] == "working"
        assert review.start("Koncert", [], library)["running"]
        with pytest.raises(ValueError, match="Trwa przegląd"):
            review.start("Inna", [marked], library)
        if save:
            target = library._saved(marked)
            save_show(library.current_show(marked), target)
        else:
            target = library._proposal(marked)
            assert library.propose(marked, "mój wybór", contrast=0.22)["ok"]
        draft = target.read_bytes()
    finally:
        resume.set()
    result = wait(review)["rows"][0]
    if save:
        assert result["status"] == "saved" and not library._proposal(marked).exists()
    else:
        assert result["proposal"]["note"] == "mój wybór"
    assert target.read_bytes() == draft


def test_isolated_worker_reads_bass_to_find_a_missing_marker(tmp_path, rig):
    from test_audio import make_track

    track = make_track(tmp_path)
    library = Library({_norm(track.path): track}, tmp_path / "shows", tmp_path / "analysis", rig, autoloop_bank())
    review = PlaylistReview()
    review.start("Z WAV", [track.path], library, style="bigroom")
    row, = wait(review)["rows"]
    assert row["status"] == "review" and row["proposal"]["version"]
    assert row["windows"][0]["drop"] == 49
    assert row["windows"][0]["source"] == "audio"
    assert not library.analysis_dir.exists()

def test_uncertain_preview_selects_audible_change_but_has_no_drop_label():
    grid = Grid(120, 0)
    parts = [Section("groove", 1, 31)]
    strength = [0.1] * 19 + [0.9] * 11
    window, = windows_for(grid, parts, energy={"low": strength, "step": 1})
    assert window["from_s"] == 26 and window["to_s"] == 44
    assert window["drop"] is None
