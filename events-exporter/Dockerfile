FROM python:3.12-alpine
# base tag lags distro security fixes (krb5 1.22.2-r1 -> 1.22.3-r0)
RUN apk upgrade --no-cache

WORKDIR /app
COPY events_exporter.py .
ENV PYTHONUNBUFFERED=1

EXPOSE 9134
CMD ["python", "-u", "events_exporter.py"]
