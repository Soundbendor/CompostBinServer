#code/Dockerfile
FROM mongodb/mongodb-community-server:latest
USER root

RUN apt-get -y install cron

WORKDIR /code
COPY ./backupDatabase.sh /code/backupDatabase.sh

CMD ["mongodb", "--config", "/run/secrets/mongoConfig"]

