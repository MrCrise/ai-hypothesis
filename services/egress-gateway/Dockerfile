FROM ubuntu/squid:latest
COPY whitelist.txt /etc/squid/whitelist.txt
COPY squid.conf /etc/squid/squid.conf
RUN squid -k parse
EXPOSE 3128
