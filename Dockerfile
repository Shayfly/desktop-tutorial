FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN useradd --create-home --uid 10001 omni
# ffmpeg and ffprobe: omni_prod/game_motion.py decodes Google's game videos (the owner's builds, OMNI_GAME_VIDEO=owner) and re-encodes the background loops; a missing tool stops that build loudly
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/* && ffmpeg -version >/dev/null && ffprobe -version >/dev/null
COPY requirements-production.txt /app/requirements-production.txt
COPY requirements-video.txt /app/requirements-video.txt
RUN python -m pip install --no-cache-dir -r /app/requirements-production.txt
RUN python -m pip install --no-cache-dir -r /app/requirements-video.txt && python -c "import imageio_ffmpeg, subprocess; subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-version'], check=True)"
COPY . /app
RUN chown -R omni:omni /app
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=20s --timeout=5s --retries=5 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/status',timeout=3).read()"
CMD ["uvicorn","omni_prod.investor_app:app","--host","0.0.0.0","--port","8000","--proxy-headers","--forwarded-allow-ips=127.0.0.1"]
