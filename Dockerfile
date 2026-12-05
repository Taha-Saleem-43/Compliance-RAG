FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 TESSDATA_PREFIX=/usr/share/tesseract-ocr/5/tessdata
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr-eng ca-certificates && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY rag rag
CMD ["uvicorn","rag.service:app","--host","0.0.0.0","--port","8000","--limit-concurrency","96","--no-access-log"]

