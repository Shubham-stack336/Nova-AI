FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

COPY requirements.txt .
RUN pip install --no-cache-dir fastapi uvicorn websockets groq python-dotenv pillow

COPY . .

EXPOSE 8000

CMD ["python", "server.py"]
