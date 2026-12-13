FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg blender libegl1 libgl1 fonts-noto-core && rm -rf /var/lib/apt/lists/*
RUN test -s /usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf
WORKDIR /app
COPY render-runner/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY services ./services
COPY untraced_2d_engine ./untraced_2d_engine
COPY render-runner/app.py ./app.py
COPY render-runner/telegram_media.py ./telegram_media.py
COPY render-runner/animation_assets.py ./animation_assets.py
COPY render-runner/automatic_scene_authoring.py ./automatic_scene_authoring.py
COPY render-runner/brand_end_card.py ./brand_end_card.py
COPY render-runner/final_video_qc.py ./final_video_qc.py
COPY render-runner/procedural_mp4_smoke.py ./procedural_mp4_smoke.py
EXPOSE 8080
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
