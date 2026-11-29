FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir fastapi==0.115.6 "uvicorn[standard]==0.34.0"
WORKDIR /srv
COPY main.py .
RUN useradd --uid 10001 --no-create-home app
USER app
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "9000"]
