# Demo container: simulated drafts and simulated sending, sample data only.
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Only var/ (the database and action log) is writable by the app.
RUN useradd --create-home app && mkdir -p var && chown app var
USER app
EXPOSE 8000
# 0.0.0.0 is inside the container; compose.yaml publishes it on this computer only.
# --as-of matches the date the sample data is built around.
CMD ["python", "-m", "app.main", "--host", "0.0.0.0", "--as-of", "2026-12-29"]
