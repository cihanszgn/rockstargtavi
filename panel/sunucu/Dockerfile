# İçerik paneli — cio-sunucu (arm64). Kurulum: panel/sunucu/KURULUM.md
FROM python:3.12-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates ffmpeg \
 && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PANEL_VERI=/data HOME=/tmp
WORKDIR /app
COPY panel/requirements.txt /app/panel/requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check -r /app/panel/requirements.txt
COPY panel /app/panel
COPY tools/video_uret.py tools/video_hf.py tools/video_gemini.py /app/tools/
COPY video/src/olcu /app/video/src/olcu
EXPOSE 8798
HEALTHCHECK --interval=60s --timeout=5s --start-period=60s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8798/yoklama', timeout=4)"
CMD ["uvicorn", "panel.app:uygulama", "--factory", "--host", "0.0.0.0", "--port", "8798", \
     "--no-server-header", "--no-proxy-headers", "--workers", "1"]
