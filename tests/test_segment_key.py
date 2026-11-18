"""Ключ видеосегмента слайда: что перерисовывает слайд, а что нет. Без ffmpeg и без диска."""

import dataclasses

import pytest

import quiz_core as qc
import scenario as sc

LOOK = {"style": {"text": "#FFFFFF"}, "fonts": {"title": "library/fonts/a.ttf#Bold"}, "size": [1920, 1080]}
STAMPS = {"/covers/1.jpg": [1, 100], "library/fonts/a.ttf": [1, 200], "/t/1.wav": [1, 300], "/video/x.mp4": [1, 400]}
TRACK = {"id": "t1", "title": "Песня", "artist": "Группа", "album": "", "year": "", "cover_file": "/covers/1.jpg"}
CLIP = sc.Clip(path="/t/1.wav", start=30.0, window=441000, offset=0, samples=441000, fade_in=0.1, fade_out=0.5)

QUESTION = sc.Slide(
    kind="question", frames=300, texts={"label": "Вопрос 1 из 5", "hint": ""}, tracks=(TRACK,), sound=(CLIP,)
)
ANSWER = sc.Slide(kind="answer", frames=180, texts={"label": "Ответ 1 из 5"}, tracks=(TRACK,), sound=(CLIP,))


def content(slide, look=LOOK, stamps=STAMPS):
    return qc.slide_content(slide, look, lambda s: stamps.get(s))


def test_same_slide_same_key():
    assert content(QUESTION) == content(dataclasses.replace(QUESTION))


@pytest.mark.parametrize(
    "changed",
    [
        dataclasses.replace(QUESTION, texts={"label": "Вопрос 2 из 5", "hint": ""}),
        dataclasses.replace(QUESTION, texts={"label": "Вопрос 1 из 6", "hint": ""}),
        dataclasses.replace(QUESTION, texts={"label": "Вопрос 1 из 5", "hint": "подсказка"}),
        dataclasses.replace(QUESTION, sound=(dataclasses.replace(CLIP, start=31.0),)),
        dataclasses.replace(QUESTION, frames=330),
    ],
)
def test_question_content_changes(changed):
    assert content(changed) != content(QUESTION)


def test_answer_track_fields_redraw_only_answer():
    retitled = ({**TRACK, "title": "Другая"},)
    assert content(dataclasses.replace(ANSWER, tracks=retitled)) != content(ANSWER)
    assert content(dataclasses.replace(QUESTION, tracks=retitled)) == content(QUESTION)  # вопрос рисуется по подписям
    assert content(dataclasses.replace(ANSWER, tracks=({**TRACK, "hint": "п"},))) == content(ANSWER)


def test_replaced_files_redraw():
    assert content(ANSWER, stamps={**STAMPS, "/covers/1.jpg": [2, 100]}) != content(ANSWER)  # обложка альбома
    assert content(ANSWER, stamps={**STAMPS, "library/fonts/a.ttf": [2, 200]}) != content(ANSWER)  # шрифт
    assert content(QUESTION, stamps={**STAMPS, "/t/1.wav": [2, 300]}) != content(QUESTION)  # файл трека


def test_answer_video_file_redraws():
    video = dataclasses.replace(ANSWER, tracks=({**TRACK, "answer_video": "https://youtu.be/x"},))
    stamps = {**STAMPS, "https://youtu.be/x": [1, 400]}  # отпечаток ссылки — отпечаток скачанного видео
    assert content(video, stamps=stamps) != content(video, stamps={**stamps, "https://youtu.be/x": [2, 400]})


def test_look_and_cache_version_redraw(monkeypatch):
    assert content(ANSWER, look={**LOOK, "style": {"text": "#000000"}}) != content(ANSWER)
    before = content(ANSWER)
    monkeypatch.setattr(qc, "CACHE_VERSION", qc.CACHE_VERSION + 1)
    assert content(ANSWER) != before


def test_answer_picture_ignores_its_sound():
    assert content(dataclasses.replace(ANSWER, sound=(dataclasses.replace(CLIP, start=50.0),))) == content(ANSWER)
    assert content(ANSWER, stamps={**STAMPS, "/t/1.wav": [2, 300]}) == content(ANSWER)


def test_segment_key_depends_on_previous_slide_for_transition():
    assert qc.segment_key(content(ANSWER), content(QUESTION)) != qc.segment_key(content(ANSWER), content(ANSWER))
    assert qc.segment_key(content(ANSWER), "") == qc.segment_key(content(ANSWER), "")
