"""Озвучка через официальный REST API Azure Speech (те же голоса Microsoft, что у edge-tts).
От ядра не зависит: только urllib."""

import urllib.request
from xml.sax.saxutils import escape

OUTPUT_FORMAT = "audio-24khz-96kbitrate-mono-mp3"


def endpoint(region):
    return f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"


def synthesize(text, voice, key, url):
    """Текст → mp3 (байты). voice — имя голоса Azure, например ru-RU-DmitryNeural."""
    lang = "-".join(voice.split("-")[:2])
    ssml = (
        f"<speak version='1.0' xml:lang='{lang}'><voice xml:lang='{lang}' name='{voice}'>{escape(text)}</voice></speak>"
    )
    request = urllib.request.Request(
        url,
        data=ssml.encode(),
        headers={
            "Ocp-Apim-Subscription-Key": key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": OUTPUT_FORMAT,
            "User-Agent": "quiz-maker",
        },
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()
