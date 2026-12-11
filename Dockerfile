# JARC membership application - container image for Fly.io
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY . .

# Persistent data lives on the Fly volume mounted at /data (see fly.toml)
ENV MEMBERS_CSV=/data/current_members.csv \
    MEMBERS_DIR=/data/members \
    PENDING_DIR=/data/pending

EXPOSE 8080

# Must match internal_port in fly.toml
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "2", "--threads", "4", \
     "--timeout", "60", "--access-logfile", "-", "app:app"]
