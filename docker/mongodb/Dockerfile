#code/Dockerfile
FROM mongodb/mongodb-community-server:latest
USER root

# Install cron
RUN apt-get -y update
RUN apt-get -y install cron

WORKDIR /code

COPY ./cronScript /etc/cron.d/backupDatabase
RUN chmod 644 /etc/cron.d/backupDatabase

COPY ./backupDatabase.sh /code/backupDatabase.sh


RUN chmod +x /code/backupDatabase.sh
RUN service cron start
CMD ["cron", "&&", "mongodb", "--config", "/run/secrets/mongoConfig"]

