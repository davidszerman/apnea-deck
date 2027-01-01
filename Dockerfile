FROM python:3.15-alpine
COPY app /app
# Given by the release workflow, and shown in the settings of the app
ARG VERSION=""
ENV APNEA_DECK_VERSION=$VERSION
# Must be able to write to the /data folder
USER 1000:1000
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s --start-period=10s CMD ["wget", "-qO-", "http://127.0.0.1:8000/health"]
CMD ["python", "-B", "/app/server.py"]
