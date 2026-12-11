# Build from the repository root:  docker build -f server/Dockerfile -t usage-tracker .
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py ./
COPY usage_tracker ./usage_tracker
COPY public ./public
COPY server/server.py ./server/
ENV DB_PATH=/data/usage.db PORT=8787
VOLUME /data
EXPOSE 8787
CMD ["python", "server/server.py"]
