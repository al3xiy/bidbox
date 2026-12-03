# Traefik

Traefik is configured entirely from `docker-compose.yml` labels and command flags.

- `chat.${DOMAIN}` routes to LibreChat without basic auth (LibreChat has its own login).
- `agent.${DOMAIN}` routes to the Agent API behind basic auth. Set `BASIC_AUTH_USERS` in
  `deployment/.env`; regenerate the value with `htpasswd -nbB admin 'your-password'`.
- Certificates are obtained with the Let's Encrypt HTTP-01 challenge. Ports 80 and 443
  must be open in both the cloud security list and the VM firewall.
- An `sslip.io` hostname such as `bidbox.203.0.113.10.sslip.io` works without owning a
  domain. Replace the address with the VM's public IP.
