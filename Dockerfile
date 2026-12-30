# Render's native Python runtime has no JDK or C compilers, so the code runner
# (Java, C, C++) needs this image.
FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends default-jdk-headless gcc g++ \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN groupadd --system appuser \
    && useradd --system --gid appuser --create-home appuser \
    && chown -R appuser:appuser /app
USER appuser
CMD uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000} --proxy-headers --forwarded-allow-ips "*"
