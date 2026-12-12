# teslalinux: /api proxying (lighttpd.conf:120-123); COEP/COOP come from the server level
proxy_http_version 1.1;
proxy_set_header Connection "";
proxy_set_header Host $host;
# teslalinux: the client's own address (GET /api/phoneLink gives the hotspot's Wi-Fi code only to a
# device on the hotspot); set here, so a client cannot send its own
proxy_set_header X-Real-IP $remote_addr;
proxy_connect_timeout 5s;
proxy_read_timeout 30s;
expires 1s;
