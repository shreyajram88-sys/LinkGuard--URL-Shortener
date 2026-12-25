FROM python:3.13-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY ml ml
COPY models models
ENV HOST=0.0.0.0 PORT=8000 LINKGUARD_DATABASE_PATH=/data/linkguard.db
EXPOSE 8000
CMD ["python", "-m", "app"]
