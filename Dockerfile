FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN mkdir -p /data/uploads
ENV DATABASE_URL=sqlite:////data/drink_accounts.db
ENV UPLOAD_DIR=/data/uploads
ENV PORT=8000
CMD ["gunicorn", "-b", "0.0.0.0:8000", "app:app"]
