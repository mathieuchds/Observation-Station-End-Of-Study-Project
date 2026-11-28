# Webapp de la station

Depuis la racine du dépôt sur le PC, lancer la station.

```bash
./launch_station.sh
```

Le script copie les trois dossiers sur la Pi, lance le serveur sur sa boucle locale et ouvre le tunnel SSH. Arrêter l’automate ou le test terminal sur la Pi avant le lancement. La Pi doit déjà disposer de Python et des dépendances indiquées dans `station_controller/requirements.txt`.

Ouvrir [localhost:8000](http://localhost:8000) quand le terminal confirme le démarrage. Pour changer de port, utiliser `./launch_station.sh --port 8080`. Garder le terminal ouvert. Ctrl+C arrête le serveur et le tunnel.

Pour un essai sans Raspberry Pi, utiliser `./launch_station.sh --simulate`. Depuis le bureau de la Pi, le lancement direct reste possible avec `python3 -m station_web`. Ce module accepte `--port`, `--pan-speed`, `--pan-neutral-us`, `--gyro-address` et `--pca-address`.

## Commandes et batterie

- Gauche et droite commandent PAN par rapport à son zéro mécanique. La consigne et l’angle estimé au gyroscope sont affichés. La plage de référence est de −360° à +360° avec la marge d’arrêt du pilote. Quand un sens est bloqué, la flèche correspondante est désactivée et l’autre sens reste disponible.
- Haut et bas commandent TILT entre −45° et +45° autour du centre. **Régler le centre de TILT** accepte une consigne servo réelle entre 45° et 135°, recentre TILT et mémorise ce réglage sur la Pi. Au démarrage, TILT est affiché à son origine théorique.
- Les flèches à l’écran et au clavier avancent de 10° pour PAN et de 5° pour TILT. Des appuis rapprochés peuvent être regroupés. Un appui maintenu se répète jusqu’au relâchement ou à la limite. Au relâchement, les répétitions en attente sont annulées et le groupe déjà envoyé peut se terminer.
- Les champs **Consigne PAN** et **Consigne TILT** commandent directement un angle signé par rapport au zéro de chaque axe. **Renseigner l’angle actuel de PAN** déclare la position réelle de PAN immobile. **Orientation de base** utilise le centre configuré de TILT et ramène PAN à son zéro référencé. Si PAN est inconnu, seul TILT est recentré.
- Le pourcentage moteur est une estimation linéaire entre 7,0 V et 8,4 V. L’ADS1115 fournit la tension affichée. Au seuil en service, l’application bloque la commande, tente une fois le retour à l’origine et coupe le PWM. Une mesure indisponible bloque également les commandes. Le redémarrage est nécessaire après résolution du défaut.
