#!/usr/bin/env bash
set -euo pipefail

root_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
remote=guma@100.109.194.50
ssh_options=(-i ~/.ssh/gumapi5_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=8)
venv_path=.venvs/observation-station

cd -- "$root_dir"
./deploy_to_pi.sh servomotor_monitoring station_controller station_web

model_file=$root_dir/../yolo11n.pt
if [[ -f $model_file ]]; then
    printf 'Copie du modèle yolo11n.pt sur la Raspberry Pi…\n'
    scp "${ssh_options[@]}" -- "$model_file" "$remote:yolo11n.pt"
else
    printf 'Modèle %s absent : il devra être copié manuellement sur la Pi.\n' "$model_file"
fi

printf 'Création de l’environnement Python sur la Raspberry Pi…\n'
if ! ssh "${ssh_options[@]}" "$remote" \
    "python3 -m venv '$venv_path' && \
     '$venv_path/bin/python' -m pip install --upgrade pip && \
     '$venv_path/bin/python' -m pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision && \
     '$venv_path/bin/python' -m pip install -r station_web/requirements.txt && \
     '$venv_path/bin/python' -c 'import cv2, smbus2, torch, ultralytics; print(\"Dépendances validées : OpenCV\", cv2.__version__, \"· Torch CPU\", torch.__version__, \"· Ultralytics\", ultralytics.__version__)'"; then
    printf '\nInstallation interrompue. Si le module venv manque sur la Pi, exécuter une fois :\n' >&2
    printf '  sudo apt update && sudo apt install python3-venv\n' >&2
    printf 'Puis relancer %s depuis le PC.\n' "${0##*/}" >&2
    exit 1
fi

printf '\nInstallation terminée. Lancer maintenant :\n'
printf '  ./launch_station.sh\n'
printf 'Le modèle YOLO doit être présent dans ~/yolo11n.pt sur la Pi, ou indiqué avec --vision-model.\n'
