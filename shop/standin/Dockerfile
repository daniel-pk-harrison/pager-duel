FROM python:3.15-slim

WORKDIR /app
COPY server.py catalog.json ./

ENV STANDIN_PORT=8000
EXPOSE 8000

CMD ["python", "server.py"]
