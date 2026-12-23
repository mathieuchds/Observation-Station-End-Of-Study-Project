# Pilotage et suivi PWM des servomoteurs

Sur la Raspberry Pi 5, PAN et TILT utilisent deux sorties PWM matérielles du RP1 à 50 Hz. ZOOM utilise le canal 0 du PCA9685 lorsqu’une carte est raccordée. Le MPU6050 ou MPU6500 reste sur I²C pour la mesure de PAN.

| Axe | Signal PWM | Broche physique de la Pi |
| --- | --- | ---: |
| PAN | GPIO12 | 32 |
| TILT | GPIO13 | 33 |

Brancher uniquement les fils de signal des servos sur GPIO12 et GPIO13. Alimenter les moteurs avec une alimentation externe adaptée et relier sa masse à celle de la Pi. Vérifier que les entrées de signal des servos acceptent le PWM à 3,3 V. Refaire le référencement PAN après le changement de câblage, en renseignant l’angle mécanique réel à l’arrêt. [Brochage officiel Raspberry Pi](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html)

| Raspberry Pi 5 | Broche physique | PCA9685 | Module MPU6050 |
| --- | ---: | --- | --- |
| 3,3 V | 1 | VCC (logique) | VCC / VIN si le module accepte 3,3 V |
| GPIO2 / SDA | 3 | SDA | SDA |
| GPIO3 / SCL | 5 | SCL | SCL |
| GND | 6 | GND | GND |

Lorsque le PCA9685 est utilisé pour ZOOM, connecter son signal au canal 0 et alimenter le servo via `V+` à sa tension nominale. [Câblage et alimentation Adafruit](https://learn.adafruit.com/adafruit-16-channel-servo-driver-with-raspberry-pi/hooking-it-up)

Utiliser des signaux SDA et SCL à 3,3 V sur les deux modules. Sur le MPU6050, mettre `AD0` à GND pour l’adresse `0x68`, ou à 3,3 V pour `0x69` et passer `--gyro-address 0x69` avant la commande. Le programme utilise des lectures I²C périodiques. La broche `INT` peut rester débranchée. [Brochage MPU6050](https://learn.adafruit.com/mpu6050-6-dof-accelerometer-and-gyro/pinouts)

## Lancer sur la Raspberry Pi

Ajouter `dtoverlay=pwm-2chan,pin=12,func=4,pin2=13,func2=4` dans la section `[pi5]` de `/boot/firmware/config.txt`, puis redémarrer. Le compte qui lance la station doit appartenir au groupe `gpio`. [Configuration des overlays Raspberry Pi](https://github.com/raspberrypi/firmware/blob/master/boot/overlays/README)

Activer I²C dans `sudo raspi-config` via **Interface Options → I2C**, puis vérifier que `/dev/i2c-1` est accessible. Le programme utilise Python 3.11 ou supérieur. Depuis le dossier parent de `servomotor_monitoring`, avec `smbus2` déjà installé dans l’environnement Python, lancer les commandes suivantes. [Configuration I²C officielle](https://www.raspberrypi.com/documentation/computers/configuration.html)

```bash
ls -l /dev/i2c-1
i2cdetect -y 1
python3 -m servomotor_monitoring check
python3 -m servomotor_monitoring status
python3 -m servomotor_monitoring status --watch
```

Avec les adresses par défaut, le scan doit afficher `40` pour le PCA9685 et `68` pour le MPU6050. Installer `i2c-tools` si `i2cdetect` manque. Si le bus reste absent après l’activation, redémarrer la Pi et vérifier de nouveau.

Si `smbus2` manque, installer la dépendance dans un environnement virtuel.

```bash
python3 -m venv servomotor_monitoring/.venv
servomotor_monitoring/.venv/bin/python -m pip install -r servomotor_monitoring/requirements.txt
servomotor_monitoring/.venv/bin/python -m servomotor_monitoring check
```

L’adresse par défaut du PCA9685 est `0x40`. Pour lire ses adresses de groupe, utiliser `python3 -m servomotor_monitoring check --addresses`. Les commandes `check` et `status` laissent les sorties intactes. [Fiche technique NXP PCA9685](https://www.nxp.com/docs/en/data-sheet/PCA9685.pdf)

## Commander un servo

Régler `CALIBRATIONS` dans `servo.py` avant le premier mouvement. Les valeurs initiales sont 1000, 1500 et 2000 µs. Pour ZOOM et TILT, elles correspondent à 0°, 90° et 180°. Pour PAN, elles correspondent à la commande maximale dans un sens, au neutre et à la commande maximale dans l’autre sens. `inverted=True` inverse la correspondance entre les sens et les impulsions de l’axe.

- `position` fixe un angle absolu. Pour ZOOM et TILT, la plage est de 0° à 180° et la CLI maintient le PWM pendant une seconde par défaut, puis le coupe. Pour PAN, la plage est de −360° à +360° autour du repère, avec une marge d’arrêt prioritaire sur la cible.
- `move` commande la vitesse de PAN en pourcentage. Sur ZOOM ou TILT, ce pourcentage représente la demi-course depuis 90° dans le sens demandé. Par exemple, 50 % en sens horaire donne une cible de 135°. Le mouvement réel dépend de l’angle de départ. À 0 %, `move` coupe le PWM sur les trois axes.

```bash
python3 -m servomotor_monitoring position ZOOM 75 --duration 2
python3 -m servomotor_monitoring position TILT 110
python3 -m servomotor_monitoring position PAN 90
python3 -m servomotor_monitoring move PAN 20 HORAIRE --duration 0.3
python3 -m servomotor_monitoring stop PAN
```

Pour ZOOM et TILT, les commandes CLI `move` et `position` coupent le PWM après la durée demandée. Depuis Python, le PWM reste actif jusqu’à `stop`, une commande `move` à 0 % ou la sortie du bloc `with`. Pour PAN, la commande coupe le PWM à la fin de chaque déplacement surveillé. `Ctrl+C` ou `SIGTERM` interrompt les commandes CLI. Une coupure brutale du processus ou du bus peut laisser le dernier PWM actif sur la carte.

## Mouvements simultanés

Utiliser **un seul** contrôleur dans un même bloc `with`. Régler d’abord ZOOM ou TILT, puis lancer PAN. Les sorties PWM matérielles continuent à produire leurs impulsions pendant la surveillance de PAN. Le verrou du bus sérialise les processus de pilotage.

```python
from servomotor_monitoring.servo import Direction, PanResult, Servo, ServoController

with ServoController(bus=1, address=0x40, gpio_pwm=True) as controller:
    controller.set_angle(Servo.ZOOM, 75)
    result = controller.move(Servo.PAN, 20, Direction.HORAIRE, duration=0.5)
    if result is PanResult.LIMITE_HORAIRE:
        print("Tourner uniquement dans le sens antihoraire.")
```

## Limite PAN

Fixer le MPU6050 sur la partie qui tourne avec PAN. L’axe `Z` du capteur doit être parallèle à l’axe mécanique. La convention actuelle utilise `MPU6050.CLOCKWISE_SIGN = -1` dans `pan.py` et mappe le sens horaire vers les impulsions sous le neutre selon le montage observé. Après un changement d’axe ou de signe, relancer `pan-reference` avec l’angle réel. Vérifier le signe à partir d’un mouvement court, loin des limites. Le capteur doit rester immobile avant chaque commande pendant l’estimation de son biais.

Le zéro correspond au repère où le câblage est détendu. Avec PAN immobile, utiliser `pan-reference` au repère ou `pan-reference -25` si l’angle actuel connu est de 25° dans le sens antihoraire depuis ce même repère. La commande mémorise la position indiquée et ne commande aucun déplacement. `pan-position` affiche la dernière position validée. Le programme ajoute la rotation horaire et soustrait la rotation antihoraire. Il borne la position estimée à ±360° par rapport au repère, avec une marge d’arrêt qui augmente avec la vitesse mesurée. Le suivi laisse jusqu’à 1,5 s pour confirmer le démarrage d’un mouvement, dans la durée demandée, tout en surveillant la rotation.

```bash
python3 -m servomotor_monitoring pan-reference
python3 -m servomotor_monitoring pan-position
```

`move(Servo.PAN, ...)` renvoie `PanResult.TERMINE`, `PanResult.LIMITE_HORAIRE` ou `PanResult.LIMITE_ANTIHORAIRE`. À la limite, le PWM est coupé et le sens indiqué reste bloqué jusqu’à un recul mesuré. Le résultat est aussi affiché par la CLI. La position est enregistrée dans `~/.local/state/servomotor_monitoring/pan-1-40.json` avec le bus et l’adresse par défaut. Une interruption pendant le déplacement invalide la position et impose de retrouver le repère physique.

`set_angle(servo, angle)` est commun aux trois axes. `Servo.angle` contient le dernier angle commandé de ZOOM/TILT ou l’angle estimé et enregistré de PAN. `None` indique une position inconnue. Pour PAN, `set_angle` renvoie aussi `CIBLE_NON_ATTEINTE` si la tolérance de ±3° n’est pas atteinte après au plus trois tentatives. Si PAN s’arrête avant sa cible sans erreur, l’angle enregistré reste l’estimation mesurée.

Le gyroscope estime le déplacement par intégration et accumule de la dérive. Un déplacement manuel ou hors tension exige un nouveau référencement. Valider la marge et l’arrêt sur le montage réel. Pour une limite matérielle stricte, prévoir une mesure absolue multi-tour ou des fins de course capables de couper le moteur indépendamment du programme.

Une lecture I²C manquée est retentée. Pendant un mouvement, le programme estime le déplacement entre les deux mesures valides qui encadrent la coupure, dans la limite de 100 ms entre mesures. Si le gyroscope reste indisponible au-delà de cette fenêtre, le PWM est coupé et le repère doit être renseigné à nouveau.

Pour terminer un déplacement surveillé, le programme applique le neutre `CALIBRATIONS[Servo.PAN].neutral_us` et vérifie l’immobilité au gyroscope avant de désactiver le PWM. Si PAN reste en mouvement au neutre, le programme coupe le PWM et invalide la position. Les cibles proches de ±360° peuvent entraîner un arrêt anticipé par la marge de sécurité.

Pour le servo INJORA INJS035-360, la fiche indique un neutre de 1 500 µs, une bande morte de 4 µs et une fréquence de référence de 330 Hz. Les mesures 1 380, 1 208 et 1 292 µs avec le préscaler `0x79` ont donné une horloge proche de 28,99 MHz. Les commandes temporisées et par angle utilisent la même conversion des impulsions PAN et le même préscaler. Le réglage `--pan-neutral-us` permet d’utiliser le neutre mesuré sur le montage. Le gyroscope vérifie l’arrêt au neutre avant le départ. Chaque déplacement vers une cible démarre à 20 %. Avec `pan_speed_dps`, la consigne peut augmenter de cinq points au maximum toutes les 100 ms. Si le moteur reste immobile, cette augmentation peut commencer après 250 ms. Les impulsions restent dans la plage calibrée de 1 000 à 2 000 µs. Le gyroscope mesure le déplacement et la vitesse pour anticiper le retour au neutre. [Fiche INJORA](https://www.injora.com/products/injora-injs035-360-35kg-waterproof-digital-servo-360-steering-winch-wheel-for-rc)

Le contrôle avant le départ se fonde sur plusieurs mesures au neutre et sur la dérive intégrée. Son message indique la médiane, le pic et l’angle estimé. Chaque commande PWM de PAN est relue dans le PCA9685. Si l’axe est déjà à moins de 3° de la cible, une commande de position peut terminer sans envoyer de PWM.

`reset_positions()` ramène PAN au zéro enregistré, puis commande TILT à 90° et ZOOM à 0°. Le retour de PAN doit être confirmé avant de déplacer TILT et ZOOM. Le zéro de référence est conservé. Pour utiliser la fonction avec la surveillance batterie, lancer `python3 -m station_controller --initial-positions`.

## Tester uniquement ZOOM

Ce test direct fait passer ZOOM par 90°, 75°, 105° et 90°, puis coupe le PWM. Vérifier que cette course est libre. Pour tester les axes avec la surveillance batterie, utiliser `python3 -m station_controller.motor_test --speed 30`.

```bash
cd ~
python3 -m servomotor_monitoring.zoom_test
```

