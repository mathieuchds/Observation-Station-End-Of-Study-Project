# Webapp de la station

Depuis la racine du dépôt sur le PC, lancer la station.

```bash
./setup_pi.sh  # seulement lors de la première installation
./launch_station.sh
```

Le script copie les trois dossiers sur la Pi, lance le serveur sur sa boucle locale et ouvre le tunnel SSH. Arrêter l’automate ou le test terminal sur la Pi avant le lancement. La Pi doit déjà disposer de Python et des dépendances indiquées dans `station_controller/requirements.txt`.

Ouvrir l’adresse affichée par le terminal quand celui-ci confirme le démarrage. Sous Linux natif, il s’agit de `http://127.0.0.1:8000`. Sous WSL, le script affiche l’adresse IPv4 WSL accessible depuis le navigateur Windows. Pour changer de port, utiliser `./launch_station.sh --port 8080`. Garder le terminal ouvert. Ctrl+C arrête le serveur et le tunnel.

Pour un essai sans Raspberry Pi, utiliser `./launch_station.sh --simulate`. Depuis le bureau de la Pi, le lancement direct reste possible avec `python3 -m station_web`. Ce module accepte `--port`, `--pan-speed`, `--pan-neutral-us`, `--gyro-address` et `--pca-address`.

## Vision et mode automatique

La page intègre le flux annoté YOLO et permet de choisir entre le pilotage manuel et le mode automatique. En automatique, l'écart en pixels est converti en degrés à partir du FOV horizontal configuré. Le FOV vertical est déduit du ratio de l'image recadrée. La correction PAN est divisée par `max(abs(cos(tilt)), 0,2)`, puis un gain de 0,75 est appliqué aux deux axes. PAN est ramené dans `[-180°, 180°[` et TILT est borné à ±45° seulement après le calcul. Une zone morte de 10 % autour du centre évite les oscillations ; une seule correction est lancée par nouvelle inférence.

Le flux retire par défaut les 8 % inférieurs qui contiennent les informations incrustées par la caméra. YOLO, le repère blanc et les erreurs de centrage utilisent tous l'image recadrée : le centre affiché est donc le centre réel de la photo utile. Le pourcentage reste réglable dans les paramètres automatiques. Les boîtes de la dernière inférence sont conservées jusqu'à l'inférence suivante afin d'éviter leur clignotement.

En pilotage automatique, la station donne la priorité à la photo dès que le centre de la détection entre dans le cercle extérieur. Le suivi suspend ses corrections le temps d’envoyer la commande au Sony. YOLO reprend après le déclenchement, puis le suivi cherche le prochain cercle plus serré que la distance mesurée lors de la photo précédente. Si le sujet se trouve déjà dans plusieurs cercles au moment du déclenchement, la série passe directement au cercle suivant qui exige un meilleur centrage. Deux détections consécutives sans cible admissible réarment une série.

Les trois curseurs vont de 0 % pour le centre exact à 100 % pour un rayon égal à la moitié de la hauteur de l’image recadrée. Les rayons par défaut sont de 10 % (bleu), 6 % (orange) et 3 % (vert). Le réglage **Maximum de photos par série** limite la série à trois prises. **Intervalle minimal entre deux photos** impose une attente après la dernière impulsion, d’une seconde par défaut. **Intervalle minimal entre deux séries** impose un délai depuis la dernière photo, de 15 secondes par défaut. Passé ce délai sans autre photo, le sujet peut déclencher une nouvelle série dans le cercle extérieur, même s’il est resté dans le cadre.

**Mode performance** coupe le retour vidéo immédiatement. La station continue à acquérir les images et à les traiter avec YOLO. Le rendu des annotations, l’encodage JPEG et le flux MJPEG sont suspendus. Le réglage est mémorisé, comme le rayon de déclenchement.

Dans **Cadre et prises de vue**, les cases d’affichage des cercles et des rectangles des personnes changent uniquement le rendu vidéo. Elles sont enregistrées avec **Appliquer les paramètres**.

## Télécommande Sony

Un clic sur **Faire le focus** ferme le contact de mise au point pendant une seconde. Une commande photo ferme le contact de mise au point, attend 50 ms par défaut, puis ferme le contact de déclenchement en gardant le focus actif. Le délai est enregistré dans **Télécommande Sony → Réglages de déclenchement**. L’impulsion de déclenchement dure une seconde pour un clic manuel et 300 ms en suivi automatique. Un appui maintenu prolonge le signal jusqu’au relâchement. En cas de perte de connexion, la commande se relâche au bout de trois secondes sans renouvellement. La station envoie une commande photo au lancement pour réveiller le Sony, même sans flux vidéo. Le mode simulation reproduit les commandes sans accéder aux GPIO.

| Fonction | GPIO | Broche physique |
| --- | ---: | ---: |
| Mise au point | 17 | 11 |
| Déclenchement | 27 | 13 |

Le niveau actif par défaut est 3,3 V, pour un PC817 dont l’anode est reliée au GPIO via une résistance série et la cathode à la masse de la Pi. Le côté phototransistor ferme séparément les contacts du Sony. Pour un étage d’entrée inverseur, lancer `./launch_station.sh --remote-active-low`. Le statut **Ordre photo envoyé** indique que la Pi a envoyé l’impulsion. La télécommande filaire ne fournit aucun retour sur l’enregistrement de la photo.

Le FOV horizontal est réglable dans **Cadre et prises de vue** ; la valeur initiale de 60° doit être remplacée par celle correspondant à l'objectif et à sa focale. Par défaut, une erreur horizontale positive commande PAN dans le sens positif et une cible située sous le centre diminue TILT. Selon le montage de la caméra, utiliser `--invert-pan` ou `--invert-tilt`. L'option `--tracking-gain` permet exceptionnellement d'ajuster le gain entre 0 et 1.

```bash
./launch_station.sh --invert-pan
./launch_station.sh --tracking-deadband 0.15 --tracking-gain 0.65
```

Par défaut, la station sélectionne automatiquement le premier périphérique V4L2 qui fournit une image. Le modèle par défaut est `yolo11n.pt` et doit déjà être présent sur la Pi. Pour sélectionner une autre source, passer `--camera` au script ou au module Python.

```bash
python3 -m station_web --camera /dev/video2 --vision-model /chemin/yolo11n_ncnn_model
python3 -m station_web --no-vision
```

Si le panneau affiche « Aucun flux caméra accessible », vérifier sur la Pi que la caméra USB apparaît dans `lsusb` et `v4l2-ctl --list-devices`. Pour une caméra CSI, vérifier la détection du capteur avec `rpicam-hello --list-cameras`. Un capteur CSI géré uniquement par libcamera nécessite une source vidéo compatible OpenCV distincte.

## Commandes et batterie

Dans **Orientation → Vitesses des moteurs**, règle les vitesses PAN et TILT en °/s. Les vitesses, les réglages YOLO et les paramètres de prise de vue sont sauvegardés par la station dans `~/.local/state/station_web/settings.json`. Le centre TILT est conservé dans `tilt-center`. Le mode simulation utilise son propre fichier de réglages. La station démarre en pilotage manuel.

La **Console de diagnostic PAN** affiche l’état de communication avec le gyroscope, les vitesses mesurées pendant les mouvements, les lectures récupérées et le motif d’une éventuelle perte du repère. Le journal de la session garde les 150 derniers messages. Après un redémarrage, la console peut afficher le motif enregistré avec le repère invalidé.

Pour dépanner la station avec une mesure ADS1115 basse, incohérente ou indisponible, lancer `./launch_station.sh --no-battery-protection`. Sur la Pi, l’option est aussi disponible avec `python3 -m station_web --no-battery-protection`. L’interface continue d’afficher l’état de la mesure. Les défauts batterie ne verrouillent plus les déplacements et le seuil bas ne déclenche plus de retour à l’origine ni de coupure des PWM. L’arrêt d’urgence et les limites PAN/TILT restent actifs. Un lancement sans cette option réactive la protection batterie.

- **Arrêt d’urgence** interrompt le suivi et les mouvements, coupe les PWM de ZOOM, PAN et TILT, puis verrouille toutes les commandes. Le réarmement exige un redémarrage de l’application. Si l’interface ne confirme pas l’arrêt, couper physiquement l’alimentation des moteurs.
- Gauche et droite commandent PAN par rapport à son zéro mécanique. La consigne et l’angle estimé au gyroscope sont affichés. La plage de référence est de −360° à +360° avec la marge d’arrêt du pilote. Quand un sens est bloqué, la flèche correspondante est désactivée et l’autre sens reste disponible.
- Haut et bas commandent TILT entre −45° et +45° autour du centre. **Régler le centre de TILT** accepte une consigne servo réelle entre 45° et 135°, recentre TILT et mémorise ce réglage sur la Pi. Au démarrage, TILT est affiché à son origine théorique.
- Les flèches à l’écran et au clavier avancent de 10° pour PAN et de 5° pour TILT. Des appuis rapprochés peuvent être regroupés. Un appui maintenu se répète jusqu’au relâchement ou à la limite. Au relâchement, les répétitions en attente sont annulées et le groupe déjà envoyé peut se terminer.
- Les champs **Consigne PAN** et **Consigne TILT** commandent directement un angle signé par rapport au zéro de chaque axe. **Renseigner l’angle actuel de PAN** déclare la position réelle de PAN immobile. **Orientation de base** utilise le centre configuré de TILT et ramène PAN à son zéro référencé. Si PAN est inconnu, seul TILT est recentré.
- Le pourcentage moteur est une estimation linéaire entre 7,0 V et 8,4 V. L’ADS1115 fournit la tension affichée. Au seuil en service, l’application bloque la commande, tente une fois le retour à l’origine et coupe le PWM. Une mesure indisponible bloque également les commandes. Le redémarrage est nécessaire après résolution du défaut.
