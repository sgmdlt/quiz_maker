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


def test_failed_slide_drawing_leaves_no_partial_files(tmp_path, monkeypatch):
    ws, slug = _quiz(tmp_path)

    def broken(*_):
        raise RuntimeError("не нарисовалось")

    monkeypatch.setattr(qc.Renderer, "answer_card", broken)
    with pytest.raises(RuntimeError):
        qc.build(ws, slug, round_id="r1", log=lambda *_: None)
    output = ws.project_dir(slug) / "output"
    assert not list(output.glob("*.mp4"))  # ролика нет
    assert not list(output.rglob("*.part.*"))  # недописанных файлов нет; готовые сегменты остаются в кэше


def _track_ids(ws, slug):
    return [t["id"] for t in ws.load(slug)["tracks"]]


def test_unchanged_quiz_reuses_every_segment(tmp_path):
    ws, slug = _quiz(tmp_path)
    first = qc.build(ws, slug, round_id="r1", log=lambda *_: None)
    second = qc.build(ws, slug, round_id="r1", log=lambda *_: None)
    assert first["cache"] == {"segments_reused": 0, "segments_encoded": 6, "audio": "encoded"}  # 6 слайдов, кэш пуст
    assert second["cache"] == {"segments_reused": 6, "segments_encoded": 0, "audio": "reused"}
    assert _probe(tmp_path / second["video"]) == _probe(tmp_path / first["video"])


def test_track_title_edit_reencodes_its_answer_and_next_slide(tmp_path):
    ws, slug = _quiz(tmp_path)
    qc.build(ws, slug, round_id="r1", log=lambda *_: None)
    ws.patch_track(slug, _track_ids(ws, slug)[0], {"title": "Новое название"})
    result = qc.build(ws, slug, round_id="r1", log=lambda *_: None)
    # ответ 1 и переход в ответ 2; звук не менялся
    assert result["cache"] == {"segments_reused": 4, "segments_encoded": 2, "audio": "reused"}
    frames, video_seconds, audio_seconds = _probe(tmp_path / result["video"])
    assert frames == 10 * qc.FPS
    assert abs(audio_seconds - video_seconds) < 0.05


def test_clip_start_edit_reencodes_sound_and_keeps_it_in_sync(tmp_path):
    ws, slug = _quiz(tmp_path)
    qc.build(ws, slug, round_id="r1", log=lambda *_: None)
    ws.patch_track(slug, _track_ids(ws, slug)[0], {"start": 5.0})
    result = qc.build(ws, slug, round_id="r1", log=lambda *_: None)
    assert result["cache"]["audio"] == "encoded"
    assert result["cache"]["segments_encoded"] == 2  # вопрос 1 (кольцо по новому отрывку) и переход в вопрос 2
    frames, video_seconds, audio_seconds = _probe(tmp_path / result["video"])
    assert frames == 10 * qc.FPS
    assert abs(audio_seconds - video_seconds) < 0.05
