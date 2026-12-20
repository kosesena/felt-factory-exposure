FROM python:3.12-slim
WORKDIR /srv
RUN useradd --system app && mkdir /data && chown app /data
COPY app ./app
# The dashboard files must be readable whatever their mode on the build host.
RUN chmod -R a+rX /srv/app
ENV DATA_DIR=/data PORT=8080 PYTHONUNBUFFERED=1
USER app
EXPOSE 8080
CMD ["python", "-m", "app"]
