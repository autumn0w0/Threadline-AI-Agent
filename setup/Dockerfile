FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY ai_agent ./ai_agent
COPY helper ./helper
COPY pipelines ./pipelines
COPY data ./data

EXPOSE 8000
CMD ["uvicorn", "ai_agent.main:app", "--host", "0.0.0.0", "--port", "8000"]

