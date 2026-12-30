FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CAMPUS_DATA_DIR=/data

WORKDIR /app/backend

# 安装后端依赖（venv-free，容器内直接安装）
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# 复制后端应用代码与新版网页前端（后端同源托管 web/）
COPY backend/app ./app
COPY web /app/web

RUN mkdir -p /data
EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn app.main:app --host \"${CAMPUS_CONTAINER_HOST:?Set container bind address}\" --port 8000"]
