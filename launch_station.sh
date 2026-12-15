#!/usr/bin/env bash
set -euo pipefail

root_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
port=8000
simulate=false
vision_model=yolo11n.pt
camera=auto
remote_python=.venvs/observation-station/bin/python
tracking_deadband=0.1
pan_gain=12
tilt_gain=8
invert_pan=false
invert_tilt=false
station_flags=()
browser_host=127.0.0.1

usage() {
    printf 'Usage : %s [--port PORT] [--camera SOURCE] [--vision-model CHEMIN] [--tracking-deadband VALEUR] [--pan-gain VALEUR] [--tilt-gain VALEUR] [--invert-pan] [--invert-tilt] [--no-battery-protection] [--simulate]\n' "${0##*/}"
    printf 'Déploie la station, lance la webapp sur la Pi et ouvre un tunnel vers localhost.\n'
    printf 'Le mode --simulate lance la webapp directement sur ce PC.\n'
    printf 'Exécuter ./setup_pi.sh une fois avant le premier lancement sur la Pi.\n'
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
        --invert-pan) invert_pan=true ;;
        --invert-tilt) invert_tilt=true ;;
        --no-battery-protection) station_flags+=(--no-battery-protection) ;;
        --tracking-deadband|--pan-gain|--tilt-gain)
            if (( $# < 2 )); then
                usage >&2
                exit 2
            fi
            case $1 in
                --tracking-deadband) tracking_deadband=$2 ;;
                --pan-gain) pan_gain=$2 ;;
                --tilt-gain) tilt_gain=$2 ;;
            esac
            shift
            ;;
        --camera|--vision-model)
            if (( $# < 2 )); then
                usage >&2
                exit 2
            fi
            if [[ $1 == --camera ]]; then camera=$2; else vision_model=$2; fi
            shift
            ;;
        --help|-h) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
    shift
done

if [[ ! $port =~ ^[1-9][0-9]{0,4}$ ]] || (( port > 65535 )); then
    printf 'Indiquer un port entre 1 et 65535.\n' >&2
    exit 2
fi
if [[ -n ${WSL_DISTRO_NAME:-} ]]; then
    wsl_addresses=$(hostname -I 2>/dev/null || true)
    browser_host=${wsl_addresses%% *}
fi
if [[ ! $camera =~ ^[[:alnum:]_./:-]+$ || ! $vision_model =~ ^[[:alnum:]_./:-]+$ ]]; then
    printf 'La caméra et le chemin du modèle contiennent des caractères non autorisés.\n' >&2
    exit 2
fi
if [[ ! $browser_host =~ ^[0-9]+([.][0-9]+){3}$ ]]; then
    printf 'Impossible de déterminer l’adresse IPv4 de WSL.\n' >&2
    exit 2
fi
if [[ ! $tracking_deadband =~ ^0(\.[0-9]+)?$ || ! $pan_gain =~ ^[0-9]+([.][0-9]+)?$ || ! $tilt_gain =~ ^[0-9]+([.][0-9]+)?$ ]]; then
    printf 'La zone morte et les gains doivent être des nombres positifs (zone morte inférieure à 1).\n' >&2
    exit 2
fi

tracking_args=(--tracking-deadband "$tracking_deadband" --pan-gain "$pan_gain" --tilt-gain "$tilt_gain")
$invert_pan && tracking_args+=(--invert-pan)
$invert_tilt && tracking_args+=(--invert-tilt)

cd -- "$root_dir"
if $simulate; then
    exec python3 -m station_web --simulate --port "$port" --camera "$camera" --vision-model "$vision_model" "${tracking_args[@]}" "${station_flags[@]}"
fi

./deploy_to_pi.sh servomotor_monitoring station_controller station_web
if ! ssh -i ~/.ssh/gumapi5_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=8 \
    guma@100.109.194.50 "test -x '$remote_python' && '$remote_python' -c 'import cv2, smbus2, ultralytics'"; then
    printf 'Environnement Python absent ou incomplet sur la Pi. Exécuter d’abord ./setup_pi.sh.\n' >&2
    exit 1
fi
printf 'Ouverture du tunnel. Ouvrir http://%s:%s lorsque la station confirme son démarrage.\n' "$browser_host" "$port"
printf 'Garder ce terminal ouvert. Ctrl+C arrête la webapp et le tunnel.\n'
exec ssh -tt -i ~/.ssh/gumapi5_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=8 \
    -o ExitOnForwardFailure=yes -o ServerAliveInterval=10 -o ServerAliveCountMax=3 \
    -L "$browser_host:$port:127.0.0.1:$port" guma@100.109.194.50 \
    "exec '$remote_python' -m station_web --port '$port' --allowed-host '$browser_host' --camera '$camera' --vision-model '$vision_model' --tracking-deadband '$tracking_deadband' --pan-gain '$pan_gain' --tilt-gain '$tilt_gain' $($invert_pan && printf %s --invert-pan) $($invert_tilt && printf %s --invert-tilt) ${station_flags[*]}"
