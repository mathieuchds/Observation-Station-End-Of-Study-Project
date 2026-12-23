# Observation-Station-End-Of-Study-Project

## Lancer la webapp depuis le PC

Au premier lancement, créer l’environnement virtuel et installer les dépendances sur la Raspberry Pi :

```bash
./setup_pi.sh
```

Sur Raspberry Pi OS Lite, prévoir les paquets système `rsync`, `python3-venv`, `libgl1` et `libgomp1` sur la Pi.

Cette étape installe notamment OpenCV (`cv2`), Ultralytics, une version CPU de PyTorch et le pilote I²C dans `~/.venvs/observation-station` sur la Pi. PyTorch est pris depuis l’index CPU officiel afin d’éviter les paquets CUDA/NVIDIA de plusieurs gigaoctets, inutiles sur la Pi. Si `../yolo11n.pt` existe sur le PC, le script le copie dans le dossier personnel de la Pi. Sinon, Ultralytics télécharge le modèle officiel si nécessaire. Le script vérifie que le modèle exécute une inférence sur le CPU de la Pi. L’installation n’est à refaire que lorsque les dépendances changent.

Exécuter `./launch_station.sh`, puis ouvrir l’adresse localhost affichée. Le script déploie la webapp sur la Raspberry Pi et ouvre le tunnel SSH. Le [guide de pilotage](station_web/README.md) décrit les commandes du navigateur et le mode simulation.

Les trois scripts utilisent `gumapi@gumapi.local` sur le réseau local. Pour choisir une autre adresse locale ou une adresse Tailscale, définir `STATION_PI_REMOTE` avec le compte et l’adresse SSH de la Pi.

## Déployer sur la Raspberry Pi

Lancer `./deploy_to_pi.sh` depuis le dépôt pour mettre à jour `~/servomotor_monitoring` sur `gumapi5`. Le script utilise SSH et `rsync` sur les deux machines. L’option `--dry-run` affiche les changements prévus.

```bash
./deploy_to_pi.sh --dry-run
./deploy_to_pi.sh
```

Pour ajouter un projet, créer un fichier `.deploy-files` dans son dossier à la racine du dépôt, avec un chemin relatif par ligne pour chaque fichier à copier. Passer ensuite les noms des dossiers au script. Chaque projet est copié dans un dossier du même nom dans le répertoire personnel distant. Le transfert préserve les autres fichiers présents sur la Pi.

Le [guide des servos](servomotor_monitoring/README.md) décrit les commandes et les vérifications I²C.
Le [guide de l’automate](station_controller/README.md) décrit le contrôle batterie et les essais simulés de la station.
Le [mémo des commandes Pi 5](station_controller/COMMANDES_PI5.md) couvre les diagnostics et les essais sur le matériel.
