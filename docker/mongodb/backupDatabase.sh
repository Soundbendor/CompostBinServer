# Backs up the current mongodb database using mongodump, inteded to be run by a cron job

# Read the username and password from the file
mongoUser=$(cat /run/secrets/mongoDBUsername)
mongoPassword=$(cat /run/secrets/mongoDBPassword)
dateTime=$(date +"%Y-%m-%d_%H:%M:%S")
mongodump --host="mongodb" --port=27017 -u $mongoUser -p $mongoPassword --authenticationDatabase admin -d compost_bin_dev --out /data/dataBackup_$dateTime --gzip