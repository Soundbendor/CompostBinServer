#code/Dockerfile
FROM mongodb/mongodb-community-server:latest
USER root

RUN apt-get -y update
RUN apt-get -y install cron

WORKDIR /code

COPY ./backupDatabase.sh /code/backupDatabase.sh
COPY ./cronScript /codecronScript
RUN chmod 0644 /etc/cron.d/cronScript
RUN crontab /code/cronScript

RUN chmod +x /code/backupDatabase.sh
# Crontab -e will throw an error but its irrelevant so we just force a 0 return
# RUN crontab -e; exit 0

# # Add the cron job to our newly created crontab
# RUN crontab -l | { cat; echo "* * * * * bash /code/backupDatabase.sh"; } | crontab -

CMD cron && mongodb --config /run/secrets/mongoConfig

