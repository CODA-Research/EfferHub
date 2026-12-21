#!/bin/sh
set -eu

mkdir -p /srv/efferhub/data
chown -R efferhub:efferhub /srv/efferhub/data
exec setpriv --reuid=efferhub --regid=efferhub --init-groups --inh-caps=-all efferhub serve
