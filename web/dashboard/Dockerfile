FROM nginx:1.27-alpine
ENV NGINX_ENVSUBST_FILTER=PROXY_SOURCE_IP
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY index.html style.css favicon.svg api.js app.js sheet.js settings.js weight.js /usr/share/nginx/html/
