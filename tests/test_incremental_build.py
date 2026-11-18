"""Сборка по сегментам слайдов и кэш сегментов: сквозные проверки с настоящим ffmpeg."""

import json
import subprocess

import pytest
from test_three_tries import _tone

import quiz_core as qc


def _quiz(tmp_path, n=2):
    ws = qc.Workspace(tmp_path)
    for k in range(n):
        _tone(tmp_path / f"{k}.wav", 300 + 100 * k)
    slug = ws.create(
        "Кэш",
        {
            "voice": "",
            "covers": {"online": False},
            "rounds": [{"id": "r1", "title": "Тур", "rules": ""}],
            "tracks": [{"file": f"{k}.wav", "title": f"П{k}", "artist": "А", "duration": 20.0} for k in range(n)],
        },
    )
    timing = {"question": 2, "answer": 2, "round": 1, "answers_card": 1, "gap": 0, "answer_gap": 0}
    ws.patch_theme({f"timing.{k}": v for k, v in timing.items()}, [])  # тайминги — часть общего оформления
    return ws, slug


def _probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json", str(path)],
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    streams = {s["codec_type"]: s for s in json.loads(out)["streams"]}
    return (
        int(streams["video"]["nb_read_frames"]),
        float(streams["video"]["duration"]),
        float(streams["audio"]["duration"]),
    )


def test_segmented_video_keeps_every_frame_and_sound_in_sync(tmp_path):
    ws, slug = _quiz(tmp_path)
    result = qc.build(ws, slug, round_id="r1", log=lambda *_: None)
    frames, video_seconds, audio_seconds = _probe(tmp_path / result["video"])
    # заставка раунда 1 с + 2 вопроса по 2 с + «Ответы» 1 с + 2 ответа по 2 с = 10 с
    assert frames == 10 * qc.FPS
    assert abs(video_seconds - 10) < 1 / qc.FPS
    assert abs(audio_seconds - video_seconds) < 0.05


def test_failed_slide_drawing_leaves_no_files(tmp_path, monkeypatch):
    ws, slug = _quiz(tmp_path)

    def broken(*_):
        raise RuntimeError("не нарисовалось")

    monkeypatch.setattr(qc.Renderer, "answer_card", broken)
    with pytest.raises(RuntimeError):
        qc.build(ws, slug, round_id="r1", log=lambda *_: None)
    assert not list((ws.project_dir(slug) / "output").iterdir())
