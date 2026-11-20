"""Сборка ролика с тестовыми побочными эффектами: без ffmpeg, сети и диктора."""

import os
import time

import numpy as np
import pytest
from PIL import Image

import quiz_core as qc

SR = qc.SAMPLE_RATE


def _ramp(start, samples):
    """Отрывок, по значению которого видно, откуда он вырезан: сэмпл № k трека = k / 1e7."""
    v = (round(start * SR) + np.arange(samples, dtype=np.float64)) / 1e7
    return np.repeat(v.astype(np.float32)[:, None], 2, axis=1)


class FakeMedia:
    """Побочные эффекты сборки без ffmpeg: запоминает звук ролика, сегменты слайдов и склейку."""

    def __init__(self):
        self.encoded = []  # (файл сегмента, кадров, первый кадр или None, если это поток кадров)
        self.chunks = []  # звук ролика по слайдам
        self.concats = []  # списки сегментов, переданные в склейку
        self.cuts = []
        self.audio_seconds = 0  # сколько «кодируется» звук
        self.broken_concats = 0  # сколько первых склеек падает, как ffmpeg на несовместимых сегментах
        self.previous = []  # последний кадр предыдущего слайда, переданный каждому сегменту (переход)

    @property
    def slides(self):
        """(кадров, звук слайда, первый кадр или None) — по слайдам ролика."""
        return [(n, chunk, img) for (_, n, img), chunk in zip(self.encoded, self.chunks)]

    def cut(self, path, start, samples):
        self.cuts.append((str(path), start, samples))
        return _ramp(start, samples)

    def speech(self, text):
        return np.zeros((SR, 2), dtype=np.float32)

    def music(self, source, samples):
        return np.zeros((samples, 2), dtype=np.float32)

    def video(self, url):
        return "/video.mp4", 5.0

    def audio_track(self, out, chunks, cancel=None):
        self.chunks = list(chunks)
        time.sleep(self.audio_seconds)
        out.write_bytes(b"aac")

    def encoder_signature(self):
        return "fake"

    def video_segment(self, out, width, height, frames, n, previous, cancel=None, on_frame=None):
        static = isinstance(frames, Image.Image)
        self.previous.append(previous)
        self.encoded.append((out, n, frames if static else None))
        for _ in range(n if on_frame else 0):
            on_frame()
        out.write_bytes(b"segment")
        return frames if static else Image.new("RGB", (width, height))

    def concat(self, segments, audio, out):
        self.concats.append(list(segments))
        if len(self.concats) <= self.broken_concats:
            raise qc.QuizError("ffmpeg завершился с ошибкой: Non-monotonous DTS")
        out.write_bytes(b"")


def _quiz(tmp_path, tracks, **kw):
    ws = qc.Workspace(tmp_path)
    for k, t in enumerate(tracks):
        (tmp_path / f"{k}.wav").write_bytes(b"")
        t.update(file=f"{k}.wav", duration=120.0)
    slug = ws.create(
        "Тест",
        {
            "voice": "",
            "covers": {"online": False},
            "rounds": [{"id": "r1", "title": "Раунд", "rules": "", "gap": 1}],
            "tracks": tracks,
            **kw,
        },
    )
    return ws, slug


def test_answer_replays_question_clip(tmp_path):
    ws, slug = _quiz(tmp_path, [{"title": "П", "artist": "А", "start": 30.0}], answer_audio="replay")
    media = FakeMedia()
    qc.build(ws, slug, round_id="r1", log=lambda *_: None, media=media)
    question, answer = media.slides[1][1], media.slides[3][1]  # заставка раунда, вопрос, «Ответы», ответ
    k = 2 * SR  # середина: затухания по краям не мешают
    assert answer[k, 0] == question[SR + k, 0] == np.float32((30 * SR + k) / 1e7)  # после паузы 1 с перед вопросом


def test_answer_continues_after_question_clip(tmp_path):
    ws, slug = _quiz(tmp_path, [{"title": "П", "artist": "А", "start": 30.0}], answer_audio="continue")
    media = FakeMedia()
    qc.build(ws, slug, round_id="r1", log=lambda *_: None, media=media)
    q_samples = ws.load(slug)["timing"]["question"] * SR
    answer = media.slides[3][1]
    k = 2 * SR
    assert answer[k, 0] == np.float32((30 * SR + q_samples + k) / 1e7)


def test_answer_silent(tmp_path):
    ws, slug = _quiz(tmp_path, [{"title": "П", "artist": "А", "start": 30.0}], answer_audio="none")
    media = FakeMedia()
    qc.build(ws, slug, round_id="r1", log=lambda *_: None, media=media)
    assert not media.slides[3][1].any()


def test_question_with_two_clips_has_pause_between(tmp_path):
    ws, slug = _quiz(tmp_path, [{"title": "П", "artist": "А", "start": 30.0, "start2": 90.0}])
    media = FakeMedia()
    qc.build(ws, slug, round_id="r1", log=lambda *_: None, media=media)
    half = ws.load(slug)["timing"]["question"] * SR // 2
    question = media.slides[1][1][SR:]  # без паузы перед вопросом
    assert question[half // 2, 0] == np.float32((30 * SR + half // 2) / 1e7)
    assert not question[half + SR // 2].any()  # пауза между отрывками
    assert question[half + SR + half // 2, 0] == np.float32((90 * SR + half // 2) / 1e7)


def test_video_answer_sounds_from_video(tmp_path):
    ws, slug = _quiz(tmp_path, [{"title": "П", "artist": "А", "start": 30.0, "answer_video": "https://youtu.be/x?t=5"}])
    media = FakeMedia()
    qc.build(ws, slug, round_id="r1", log=lambda *_: None, media=media)
    assert media.slides[3][2] is None  # поток кадров видео, а не картинка
    assert media.cuts[-1][:2] == ("/video.mp4", 5.0)
    k = 2 * SR
    assert media.slides[3][1][k, 0] == np.float32((5 * SR + k) / 1e7)


def test_each_slide_is_its_own_segment_concatenated_in_scenario_order(tmp_path):
    ws, slug = _quiz(tmp_path, [{"title": "П", "artist": "А", "start": 30.0}])
    media = FakeMedia()
    result = qc.build(ws, slug, round_id="r1", log=lambda *_: None, media=media)
    assert len(media.encoded) == 4  # заставка раунда, вопрос, «Ответы», ответ
    assert media.concats == [[path for path, _, _ in media.encoded]]
    assert sum(n for _, n, _ in media.encoded) == round(result["duration"] * qc.FPS)


def test_each_segment_starts_with_transition_from_previous_slide(tmp_path):
    ws, slug = _quiz(tmp_path, [{"title": "П", "artist": "А", "start": 30.0}])
    media = FakeMedia()
    qc.build(ws, slug, round_id="r1", log=lambda *_: None, media=media)
    round_intro, answers_intro = media.encoded[0][2], media.encoded[2][2]
    assert media.previous[0] is None  # первый слайд ролика появляется без перехода
    assert media.previous[1] is round_intro
    assert media.previous[3] is answers_intro


def test_failed_slide_drawing_leaves_no_video(tmp_path, monkeypatch):
    ws, slug = _quiz(tmp_path, [{"title": "П", "artist": "А", "start": 30.0}])

    def broken(*_):
        raise RuntimeError("не нарисовалось")

    monkeypatch.setattr(qc.Renderer, "answer_card", broken)
    with pytest.raises(RuntimeError):
        qc.build(ws, slug, round_id="r1", log=lambda *_: None, media=FakeMedia())
    assert not list((ws.project_dir(slug) / "output").glob("*.mp4"))


def _two_tracks(tmp_path):
    return _quiz(tmp_path, [{"title": f"П{k}", "artist": "А", "start": 30.0} for k in range(2)])


def _build(ws, slug, **kw):
    media = FakeMedia()
    result = qc.build(ws, slug, round_id="r1", log=lambda *_: None, media=media, **kw)
    return result["cache"], media


def test_hint_edit_reencodes_its_question_and_next_slide(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    _build(ws, slug)
    ws.patch_track(slug, ws.load(slug)["tracks"][1]["id"], {"hint": "подсказка"})
    cache, _ = _build(ws, slug)  # заставка раунда, вопрос 1, вопрос 2, «Ответы», ответ 1, ответ 2
    assert cache == {"segments_reused": 4, "segments_encoded": 2, "audio": "reused"}  # вопрос 2 и переход


def test_last_slide_edit_reencodes_only_it(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    _build(ws, slug)
    ws.patch_track(slug, ws.load(slug)["tracks"][1]["id"], {"title": "Другая"})
    assert _build(ws, slug)[0] == {"segments_reused": 5, "segments_encoded": 1, "audio": "reused"}


def test_look_change_reencodes_everything(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    _build(ws, slug)
    ws.patch_theme({"style.text": "#123456"}, [])
    assert _build(ws, slug)[0] == {"segments_reused": 0, "segments_encoded": 6, "audio": "reused"}


def test_cached_slide_is_not_drawn(tmp_path, monkeypatch):
    ws, slug = _two_tracks(tmp_path)
    _build(ws, slug)
    drawn = []
    orig = qc.Renderer.answer_card
    monkeypatch.setattr(
        qc.Renderer, "answer_card", lambda self, *a, **k: drawn.append(a[1]["title"]) or orig(self, *a, **k)
    )
    ws.patch_track(slug, ws.load(slug)["tracks"][1]["id"], {"title": "Другая"})
    _, media = _build(ws, slug)
    assert drawn == ["Другая"]  # ответ 1 из кэша не рисуется, ответ 2 — ровно один раз
    assert len(media.encoded) == 1


def test_broken_segment_is_reencoded(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    _, media = _build(ws, slug)
    media.encoded[2][0].write_bytes(b"")  # пустой файл сегмента вопроса 2
    assert _build(ws, slug)[0] == {"segments_reused": 5, "segments_encoded": 1, "audio": "reused"}


def test_unchanged_quiz_cuts_no_clips(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    first, _ = _build(ws, slug)
    cache, media = _build(ws, slug)
    assert first["audio"] == "encoded"
    assert cache == {"segments_reused": 6, "segments_encoded": 0, "audio": "reused"}
    assert media.cuts == []  # звук не нужен ни кодировщику, ни кольцу


def test_rebuilt_question_cuts_only_its_clip(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    _build(ws, slug)
    ws.patch_track(slug, ws.load(slug)["tracks"][1]["id"], {"hint": "подсказка"})
    _, media = _build(ws, slug)
    assert [start for _, start, _ in media.cuts] == [30.0]  # отрывок вопроса 2 — для кольца


@pytest.mark.parametrize(
    "edit",
    [
        lambda ws, slug, tid: ws.patch_track(slug, tid, {"start": 40.0}),
        lambda ws, slug, tid: ws.patch(slug, {"music_volume": 0.5}),
        lambda ws, slug, tid: (ws.root / "0.wav").write_bytes(b"\0"),  # трек заменили: новый размер и mtime
    ],
)
def test_sound_edits_reencode_audio_track(tmp_path, edit):
    ws, slug = _two_tracks(tmp_path)
    _build(ws, slug)
    edit(ws, slug, ws.load(slug)["tracks"][0]["id"])
    assert _build(ws, slug)[0]["audio"] == "encoded"


def test_rebuild_policy_reencodes_everything(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    _build(ws, slug)
    cache, _ = _build(ws, slug, cache_policy="rebuild")
    assert cache == {"segments_reused": 0, "segments_encoded": 6, "audio": "encoded"}
    assert _build(ws, slug)[0]["segments_encoded"] == 0  # кэш после полной пересборки снова годен


def test_progress_counts_only_rebuilt_slides(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    _build(ws, slug)
    ws.patch_track(slug, ws.load(slug)["tracks"][1]["id"], {"title": "Другая"})
    stages = []
    _build(ws, slug, progress=lambda frac, stage: stages.append((frac, stage)))
    video = [(f, st) for f, st in stages if st.startswith("Пересобираю")]
    assert video and all("1 из 6" in st for _, st in video)
    assert video[-1][0] > 0.9  # единственный пересобираемый слайд — почти вся работа


def test_failed_concat_rebuilds_everything_once(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    _build(ws, slug)
    media = FakeMedia()
    media.broken_concats = 1
    result = qc.build(ws, slug, round_id="r1", log=lambda *_: None, media=media)
    assert len(media.concats) == 2
    assert result["cache"] == {"segments_reused": 0, "segments_encoded": 6, "audio": "encoded"}


def test_concat_failing_after_rebuild_is_an_error(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    media = FakeMedia()
    media.broken_concats = 99
    with pytest.raises(qc.QuizError, match="Не удалось склеить ролик"):
        qc.build(ws, slug, round_id="r1", log=lambda *_: None, media=media)
    assert len(media.concats) == 2


def test_unwritable_cache_is_a_clear_error(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    output = ws.project_dir(slug) / "output"
    output.mkdir(parents=True)
    (output / "cache").write_text("не папка")
    with pytest.raises(qc.QuizError, match="кэш сборки"):
        _build(ws, slug)


def _stale(ws, slug, name, days_ago, size=10):
    path = ws.project_dir(slug) / "output" / "cache" / "segments" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    old = time.time() - days_ago * 86400
    os.utime(path, (old, old))
    return path


def test_old_cache_files_are_removed_after_build(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    old = _stale(ws, slug, "old.mp4", qc.CACHE_MAX_AGE_DAYS + 1)
    recent = _stale(ws, slug, "recent.mp4", 1)
    _build(ws, slug)
    assert not old.exists()
    assert recent.exists()


def test_oversized_cache_drops_least_recently_used_but_keeps_current_build(tmp_path, monkeypatch):
    ws, slug = _two_tracks(tmp_path)
    _build(ws, slug)
    older, newer = _stale(ws, slug, "older.mp4", 3, size=1000), _stale(ws, slug, "newer.mp4", 2, size=1000)
    monkeypatch.setattr(qc, "CACHE_MAX_BYTES", 1)  # кэш текущей сборки один превышает лимит
    cache, _ = _build(ws, slug)
    assert not older.exists() and not newer.exists()
    assert cache["segments_reused"] == 6  # файлы текущей сборки на месте
    assert _build(ws, slug)[0]["segments_reused"] == 6


def test_failed_build_does_not_prune(tmp_path, monkeypatch):
    ws, slug = _two_tracks(tmp_path)
    old = _stale(ws, slug, "old.mp4", qc.CACHE_MAX_AGE_DAYS + 1)
    monkeypatch.setattr(qc.Renderer, "answer_card", lambda *_: (_ for _ in ()).throw(RuntimeError("не нарисовалось")))
    with pytest.raises(RuntimeError):
        _build(ws, slug)
    assert old.exists()


def test_progress_moves_while_only_sound_is_encoded(tmp_path):
    ws, slug = _two_tracks(tmp_path)
    _build(ws, slug)
    ws.patch(slug, {"music_volume": 0.5})  # меняется только звук: все слайды из кэша
    media, stages = FakeMedia(), []
    media.audio_seconds = 1
    result = qc.build(
        ws, slug, round_id="r1", log=lambda *_: None, media=media, progress=lambda f, st: stages.append((f, st))
    )
    assert result["cache"] == {"segments_reused": 6, "segments_encoded": 0, "audio": "encoded"}
    sound = [f for f, st in stages if st.startswith("Кодирую звук")]
    assert len(sound) >= 2 and sound[-1] > sound[0]  # полоса идёт, а не стоит
