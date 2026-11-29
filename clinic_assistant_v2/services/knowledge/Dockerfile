FROM python:3.13-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app

# Same versions as the root uv.lock.
RUN pip install --no-cache-dir fastmcp==4.2.6 pyjwt==2.15.1 qdrant-client==1.20.0 openai==3.42.1

COPY shared /app/shared
COPY services/knowledge /app/services/knowledge

EXPOSE 8004
CMD ["python", "services/knowledge/server.py"]
