FROM python:3.13-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app

# Same versions as the root uv.lock.
RUN pip install --no-cache-dir fastmcp==4.2.6 pyjwt==2.15.1

COPY shared /app/shared
COPY services/appointments /app/services/appointments

EXPOSE 8001
CMD ["python", "services/appointments/server.py"]
