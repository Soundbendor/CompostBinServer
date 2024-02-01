#!/usr/bin/bash

docker kill compost-bin-server
docker run -d -p 80:80 --name compost-bin-server --network mongo --rm compost-bin-server
