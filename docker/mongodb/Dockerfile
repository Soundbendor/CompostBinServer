#code/Dockerfile
FROM mongodb/mongodb-community-server:latest
USER root

RUN apt-get -y update
RUN apt-get -y install cron

WORKDIR /code
COPY ./cronBackup /etc/cron.d/crontab
RUN chmod 0644 /etc/cron.d/crontab

COPY ./backupDatabase.sh /code/backupDatabase.sh

RUN chmod +x /code/backupDatabase.sh
# Crontab -e will throw an error but its irrelevant so we just force a 0 return
RUN crontab -e; exit 0

# Add the cron job to our newly created crontab
RUN crontab -l | { cat; echo "0 0 * * * bash /code/backupDatabase.sh"; } | crontab -

CMD cron && mongodb --config /run/secrets/mongoConfig

