FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CACHE_DIR=/tmp/copilot-cache

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY copilot ./copilot
COPY app ./app
COPY knowledge ./knowledge
COPY metrics.yaml .

RUN useradd --create-home appuser
USER appuser

EXPOSE 8501
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"
# Default: dashboard. The scheduled scan task overrides this with: python -m copilot.cli scan
CMD ["streamlit", "run", "app/dashboard.py", "--server.port", "8501", "--server.address", "0.0.0.0"]
