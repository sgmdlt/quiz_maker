import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import azure_tts


def _stub_server(requests):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            requests.append((self.path, self.headers, body.decode()))  # заголовки без учёта регистра
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"MP3DATA")

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_synthesize_sends_ssml_with_voice_and_key():
    requests = []
    server = _stub_server(requests)
    url = f"http://127.0.0.1:{server.server_port}/cognitiveservices/v1"
    try:
        audio = azure_tts.synthesize("Раунд <1> & правила", "ru-RU-DmitryNeural", "secret", url=url)
    finally:
        server.shutdown()
    assert audio == b"MP3DATA"
    path, headers, body = requests[0]
    assert path == "/cognitiveservices/v1"
    assert headers["Ocp-Apim-Subscription-Key"] == "secret"
    assert headers["Content-Type"] == "application/ssml+xml"
    assert headers["X-Microsoft-OutputFormat"] == azure_tts.OUTPUT_FORMAT
    assert "name='ru-RU-DmitryNeural'" in body
    assert "xml:lang='ru-RU'" in body
    assert "Раунд &lt;1&gt; &amp; правила" in body


def test_endpoint_is_regional():
    assert azure_tts.endpoint("westeurope") == "https://westeurope.tts.speech.microsoft.com/cognitiveservices/v1"


def test_speech_uses_azure_when_key_is_set(tmp_path, monkeypatch):
    import subprocess

    import quiz_core as qc

    mp3 = tmp_path / "voice.mp3"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=1", str(mp3)], check=True
    )
    calls = []
    monkeypatch.setenv("AZURE_SPEECH_KEY", "secret")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "westeurope")
    monkeypatch.setattr(
        azure_tts, "synthesize", lambda text, voice, key, url: calls.append((text, voice, key, url)) or mp3.read_bytes()
    )
    audio = qc.speech(qc.Workspace(tmp_path), "ru-RU-DmitryNeural", "Привет")
    assert calls == [("Привет", "ru-RU-DmitryNeural", "secret", azure_tts.endpoint("westeurope"))]
    assert abs(len(audio) / qc.SAMPLE_RATE - 1.0) < 0.1


def test_read_env_parses_keys_comments_and_quotes(tmp_path):
    import quiz_core as qc

    env = tmp_path / ".env"
    env.write_text('# Azure\nAZURE_SPEECH_KEY="abc=123"\n\nAZURE_SPEECH_REGION=westeurope\n', encoding="utf-8")
    assert qc.read_env(env) == {"AZURE_SPEECH_KEY": "abc=123", "AZURE_SPEECH_REGION": "westeurope"}
    assert qc.read_env(tmp_path / "missing.env") == {}
