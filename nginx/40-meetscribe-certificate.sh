#!/bin/sh
# Runs before nginx starts (official image entrypoint hook).
# 1. If no certificate is present in /etc/nginx/certs, create a self-signed one for
#    PUBLIC_HOSTNAME, so HTTPS (and therefore the microphone) works out of the box.
#    Put your own fullchain.pem + privkey.pem there to use a real certificate.
# 2. Write the HTTP -> HTTPS redirect, including the port when it is not 443.
set -eu

CERT_DIR=${CERT_DIR:-/etc/nginx/certs}
HOST=${PUBLIC_HOSTNAME:-localhost}
DAYS=${SELF_SIGNED_DAYS:-825}

mkdir -p "$CERT_DIR"
if [ ! -s "$CERT_DIR/fullchain.pem" ] || [ ! -s "$CERT_DIR/privkey.pem" ]; then
  echo "meetscribe: no certificate found, creating a self-signed one for '$HOST'"
  case "$HOST" in
    *[!0-9.]*) SAN="DNS:$HOST" ;;   # a name
    *)         SAN="IP:$HOST" ;;    # an IPv4 address
  esac
  SAN="$SAN,DNS:localhost,IP:127.0.0.1"
  openssl req -x509 -nodes -newkey rsa:2048 -sha256 -days "$DAYS" \
    -keyout "$CERT_DIR/privkey.pem" -out "$CERT_DIR/fullchain.pem" \
    -subj "/CN=$HOST/O=MeetScribe self-signed" \
    -addext "subjectAltName=$SAN" \
    -addext "basicConstraints=critical,CA:FALSE" \
    -addext "extendedKeyUsage=serverAuth" 2>/dev/null
  chmod 600 "$CERT_DIR/privkey.pem"
fi

PORT=${HTTPS_PORT:-443}
if [ "$PORT" = "443" ]; then TARGET='https://$host$request_uri'; else TARGET="https://\$host:$PORT\$request_uri"; fi
mkdir -p /etc/nginx/snippets
printf 'return 301 %s;\n' "$TARGET" > /etc/nginx/snippets/https-redirect.conf
