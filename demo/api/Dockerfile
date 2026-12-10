FROM python:3.12-alpine
# base tag lags distro security fixes (krb5 1.22.2-r1 -> 1.22.3-r0)
RUN apk upgrade --no-cache

WORKDIR /app
RUN pip install --no-cache-dir flask prometheus-client requests
COPY app.py .
ENV PYTHONUNBUFFERED=1

EXPOSE 8000
CMD ["python", "-u", "app.py"]
