# HTTPS entry point: terminates TLS and forwards to the frontend container,
# which serves the app and proxies /api and /ws to Django.
FROM nginx:1.27-alpine
RUN apk add --no-cache openssl
COPY templates/ /etc/nginx/templates/
COPY 40-meetscribe-certificate.sh /docker-entrypoint.d/
RUN chmod +x /docker-entrypoint.d/40-meetscribe-certificate.sh \
    && rm -f /etc/nginx/conf.d/default.conf
EXPOSE 80 443
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD wget -qO- http://127.0.0.1/healthz || exit 1
