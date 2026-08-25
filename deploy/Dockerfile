# One image for the whole pipeline. Each stage runs this SAME image with a
# different command (see docker-compose.yml). Shared code = one build to
# maintain; each stage is still its own container/process, so they scale and
# fail independently. Split into per-stage images later if a stage's deps diverge.
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app \
    HF_HOME=/app/.cache/huggingface
WORKDIR /app

# Install deps first so this layer caches across code changes.
COPY requirements.txt ./
COPY deploy/requirements-extra.txt ./deploy/requirements-extra.txt
RUN pip install -r requirements.txt -r deploy/requirements-extra.txt

# App code (.dockerignore keeps data/, .venv/, .cache/, docs/ out of the image).
COPY . .

# Overridden per service in compose; printing usage is a safe default.
CMD ["python", "deploy/run_stage.py"]
