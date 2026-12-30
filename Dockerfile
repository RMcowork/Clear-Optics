# Demo container: simulated drafts and simulated sending, sample data only.
FROM python:3.13-slim
# TZ: times on screen are the shops' time, not the container's default UTC.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=Asia/Jerusalem
WORKDIR /srv
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# VOICE=1 (in .env) adds speech-to-text. The model is downloaded separately.
ARG VOICE=0
RUN if [ "$VOICE" = "1" ]; then pip install --no-cache-dir -r requirements-voice.txt; fi
COPY . .
# Only var/ (the database and action log) is writable by the app.
RUN useradd --create-home app && mkdir -p var && chown app var
USER app
EXPOSE 8000
# 0.0.0.0 is inside the container; compose.yaml publishes it on this computer only.
# --as-of matches the date the sample data is built around.
CMD ["python", "-m", "app.main", "--host", "0.0.0.0", "--as-of", "2026-12-29"]
