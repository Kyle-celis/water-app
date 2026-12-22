FROM python:3.12-slim
WORKDIR /app
# sqlite3 CLI is used by backup.sh and export_schema.sh
RUN apt-get update && apt-get install -y --no-install-recommends sqlite3 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py manage_users.py ./
CMD ["python", "app.py"]
