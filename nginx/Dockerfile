FROM nginx:alpine

# Copy the NGINX configuration file into the container
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY certs /etc/ssl/certs
COPY /etc/ssl/private/server.key /etc/ssl/certs/key.pem

CMD ["nginx", "-g", "daemon off;"]
