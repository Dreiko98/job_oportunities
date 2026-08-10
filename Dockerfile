FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY jobbot ./jobbot

RUN addgroup --system jobbot && adduser --system --ingroup jobbot jobbot \
    && mkdir -p /data && chown -R jobbot:jobbot /app /data

USER jobbot

ENTRYPOINT ["python", "-m", "jobbot.main"]
