#code/Dockerfile
FROM mongodb/mongodb-community-server:latest
USER root

RUN apt-get -y update
RUN apt-get -y install cron

WORKDIR /code
COPY ./startMongo.sh /code/startMongo.sh
COPY ./cronBackup /etc/cron.d/crontab
RUN chmod 0644 /etc/cron.d/crontab

COPY ./backupDatabase.sh /code/backupDatabase.sh

RUN chmod +x /code/backupDatabase.sh

CMD ["/code/startMongo.sh"]

