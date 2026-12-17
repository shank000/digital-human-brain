"""Offline measurements of the bundled fixed phrases, no public requests."""
from copy import deepcopy
import pytest
from scripts import rehearse_soulx as lab


@pytest.mark.parametrize("name",lab.NAMES)
def test_original_score_and_middle_of_every_sung_note(name):
    row,audio=lab.score(name)
    assert audio.startswith(b"RIFF")
    assert len(row["note_pitch"].split())==len(row["phoneme"].split())==len(row["duration"].split())
    assert row["note_type"].split().count("3")== (3 if name=="street-q" else 0)
    report=lab.inspect_take(name,lab.song._decode(name))
    assert report["within_semitone"]==report["notes"] and not report["undetected_ms"]
    assert abs(report["ms"]-report["planned_ms"])<=50


def test_does_not_submit_a_learned_or_altered_song(monkeypatch):
    with pytest.raises(ValueError):
        lab.score("star")
    changed=deepcopy(lab.song.TAKES["moon"])
    changed["notes"][0]+=2
    monkeypatch.setitem(lab.song.TAKES,"moon",changed)
    with pytest.raises(ValueError):
        lab.score("moon")
