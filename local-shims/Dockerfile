# Protocol shims for the local voice pipeline (ElevenLabs-protocol TTS shim +
# Deepgram-protocol STT relay + thinking-off LLM proxy). Pure Python: tts-shim
# uses numpy for resampling, the others are stdlib-only.
FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir numpy
COPY tts-shim.py stt-relay.py thinking-proxy.py /app/

# Default ports; override via TTS_SHIM_PORT / STT_RELAY_PORT / PROXY_PORT in compose.
ENV TTS_SHIM_PORT=8105 STT_RELAY_PORT=8106 PROXY_PORT=8902
