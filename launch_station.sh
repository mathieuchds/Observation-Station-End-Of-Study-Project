#!/usr/bin/env bash
set -euo pipefail

root_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
port=8000
simulate=false

usage() {
    printf 'Usage : %s [--port PORT] [--simulate]\n' "${0##*/}"
    printf 'Déploie la station, lance la webapp sur la Pi et ouvre un tunnel vers localhost.\n'
    printf 'Le mode --simulate lance la webapp directement sur ce PC.\n'
}

while (( $# > 0 )); do
    case $1 in
        --port)
            if (( $# < 2 )); then
                usage >&2
                exit 2
            fi
            port=$2
            shift
            ;;
        --simulate) simulate=true ;;
        --help|-h) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
    shift
done

if [[ ! $port =~ ^[1-9][0-9]{0,4}$ ]] || (( port > 65535 )); then
    printf 'Indiquer un port entre 1 et 65535.\n' >&2
    exit 2
fi

cd -- "$root_dir"
if $simulate; then
    exec python3 -m station_web --simulate --port "$port"
fi

./deploy_to_pi.sh servomotor_monitoring station_controller station_web
printf 'Ouverture du tunnel. Ouvrir http://localhost:%s lorsque la station confirme son démarrage.\n' "$port"
printf 'Garder ce terminal ouvert. Ctrl+C arrête la webapp et le tunnel.\n'
exec ssh -tt -i ~/.ssh/gumapi5_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=8 \
    -o ExitOnForwardFailure=yes -o ServerAliveInterval=10 -o ServerAliveCountMax=3 \
    -L "127.0.0.1:$port:127.0.0.1:$port" guma@100.109.194.50 \
    "exec python3 -m station_web --port $port"
