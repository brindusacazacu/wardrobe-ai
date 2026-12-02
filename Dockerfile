# Runs on Render (free plan, 512 MB RAM) and any other Docker host.
# Render sets $PORT; locally it defaults to 7860.
FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    MODEL_DIR=/home/user/models \
    PYTHONUNBUFFERED=1 \
    MALLOC_ARENA_MAX=2

WORKDIR /home/user/app
COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt

# Background-removal model (43 MB), downloaded at build time so the first upload is fast.
ARG REMBG_MODEL=silueta
RUN python -c "import os, urllib.request; d=os.environ['MODEL_DIR']; os.makedirs(d, exist_ok=True); \
urllib.request.urlretrieve('https://github.com/danielgatis/rembg/releases/download/v0.0.0/${REMBG_MODEL}.onnx', d + '/${REMBG_MODEL}.onnx')"

COPY --chown=user . .

EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers --forwarded-allow-ips '*'"]
